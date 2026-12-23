"""路由：评审（FR-012～FR-016）。

匿名评审的实现要点：
- 每张任务有独立的 material_ref，专家端只能看到这个串；
- 材料接口不返回队伍名、学校、指导教师、队员姓名；
- 映射关系只在管理员视角可读。
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.constants import (
    RUBRIC_ITEMS,
    AuditAction,
    CompetitionState,
    ReviewTaskStatus,
    Role,
    ScoreAuthority,
    SubmissionStatus,
)
from app.core.deps import PRIVILEGED_REVIEW_ROLES, get_current_user, require_roles
from app.core.security import hash_password
from app.db.session import get_session
from app.models import (
    BlobObject,
    Competition,
    Enrollment,
    ReviewTask,
    ScoreRecord,
    Submission,
    SubmissionVersion,
    Team,
    TeamMember,
    User,
)
from app.schemas import (
    AnonymousMaterial,
    JudgeCreate,
    ReviewProgress,
    ReviewTaskClaim,
    ReviewTaskCreate,
    ReviewTaskOut,
    ScoreOut,
    ScoreSubmit,
    UserOut,
)
from app.services import audit
from app.services.notify import notify_users
from app.services.rules import (
    compute_total,
    ensure_not_paused,
    expert_visibility_block,
    mark_overdue,
    parse_rubric,
)
from app.services.storage import get_storage

router = APIRouter(tags=["评审"])

_admin = require_roles(Role.ADMIN)
_judge = require_roles(*PRIVILEGED_REVIEW_ROLES)


# ───────────────────── 专家管理（FR-012）─────────────────────
@router.post("/judges", response_model=UserOut, status_code=201, summary="新增评审专家")
async def create_judge(
    payload: JudgeCreate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> UserOut:
    dup = (
        await session.execute(select(User).where(User.email == payload.email))
    ).scalar_one_or_none()
    if dup:
        raise HTTPException(status.HTTP_409_CONFLICT, "该邮箱已存在")

    judge = User(
        email=payload.email,
        name=payload.name,
        role=Role.JUDGE.value,
        school=payload.school,
        expertise=payload.expertise,
        password_hash=hash_password(payload.password),
        can_review=True,
    )
    session.add(judge)
    await session.flush()
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="User",
        object_id=judge.id,
        actor=admin,
        after={"email": judge.email, "role": judge.role},
    )
    return UserOut.model_validate(judge)


@router.get("/judges", response_model=list[UserOut], summary="专家列表")
async def list_judges(
    session: AsyncSession = Depends(get_session),
    _user: User = Depends(_admin),
) -> list[UserOut]:
    rows = (
        await session.execute(select(User).where(User.role == Role.JUDGE.value).order_by(User.name))
    ).scalars().all()
    return [UserOut.model_validate(u) for u in rows]


@router.patch("/judges/{judge_id}/availability", response_model=UserOut, summary="启用/停用专家")
async def set_judge_availability(
    judge_id: str,
    can_review: bool,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> UserOut:
    judge = await session.get(User, judge_id)
    if judge is None or judge.role != Role.JUDGE.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "专家不存在")
    before = {"can_review": judge.can_review}
    judge.can_review = can_review
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="User",
        object_id=judge.id,
        actor=admin,
        before=before,
        after={"can_review": can_review},
    )
    return UserOut.model_validate(judge)


# ───────────────────── 任务分配（FR-013）─────────────────────
@router.post("/review-tasks", response_model=ReviewTaskOut, status_code=201, summary="分配评审任务")
async def create_review_task(
    payload: ReviewTaskCreate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> ReviewTaskOut:
    comp = await session.get(Competition, payload.competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    ensure_not_paused(comp)
    if comp.state not in (
        CompetitionState.SUBMISSION_CLOSED.value,
        CompetitionState.REVIEWING.value,
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "只有提交截止后才能分配评审任务")

    sub = await session.get(Submission, payload.submission_id)
    if sub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "提交记录不存在")
    enr = await session.get(Enrollment, sub.enrollment_id)
    if enr is None or enr.competition_id != payload.competition_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该提交不属于此赛事")
    if comp.require_school_review:
        block = expert_visibility_block(comp, sub)
        if block:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"{block}，暂不可分配评审任务"
            )

    reviewer = await session.get(User, payload.reviewer_id)
    if reviewer is None or reviewer.role != Role.JUDGE.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "评审专家不存在")
    if not reviewer.can_review:
        raise HTTPException(status.HTTP_409_CONFLICT, "该专家已停用，不能接收新任务")

    # 回避关系：专家不能评审本校队伍（初版规则，可在 RuleProfile 中扩展）
    team = await session.get(Team, enr.team_id)
    if team and reviewer.school and team.school and reviewer.school == team.school:
        raise HTTPException(status.HTTP_409_CONFLICT, "回避冲突：专家不能评审本校队伍")

    task = ReviewTask(
        competition_id=payload.competition_id,
        submission_id=payload.submission_id,
        reviewer_id=payload.reviewer_id,
        rubric_id=None,
        status=ReviewTaskStatus.ASSIGNED.value,
        due_at=payload.due_at,
        material_ref=uuid.uuid4().hex[:12].upper(),
    )
    session.add(task)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "该专家已被分配此提交，不能重复分配") from None

    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="ReviewTask",
        object_id=task.id,
        actor=admin,
        after={"submission_id": payload.submission_id, "reviewer_id": payload.reviewer_id},
    )
    due_tip = (
        f"请于 {payload.due_at.strftime('%Y-%m-%d %H:%M')} 前完成打分。"
        if payload.due_at
        else "请及时前往「评审任务」页面阅卷打分。"
    )
    await notify_users(
        session,
        recipient_ids=[payload.reviewer_id],
        competition_id=payload.competition_id,
        title=f"新评审任务：{comp.title}",
        body=f"系统已为您分配匿名评审任务（作品编号 {task.material_ref}）。{due_tip}",
    )
    return ReviewTaskOut.model_validate(task)


@router.get("/review-tasks/mine", response_model=list[ReviewTaskOut], summary="我的评审任务")
async def my_tasks(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(_judge),
) -> list[ReviewTaskOut]:
    rows = (
        await session.execute(
            select(ReviewTask)
            .where(ReviewTask.reviewer_id == user.id)
            .order_by(ReviewTask.created_at)
        )
    ).scalars().all()
    mark_overdue(rows)
    await session.flush()
    return [ReviewTaskOut.model_validate(t) for t in rows]


@router.post(
    "/review-tasks/claim",
    response_model=ReviewTaskOut,
    summary="评审专家领取已提交论文的评审任务（可重复调用返回已有任务）",
)
async def claim_review_task(
    payload: ReviewTaskClaim,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(_judge),
) -> ReviewTaskOut:
    """评审专家在「本赛事已提交论文」列表中自行领取论文并进入匿名评阅。

    与管理员分配任务同样执行：作品必须已正式提交、赛事未暂停、同校回避、
    同一专家对同一作品只能有一条任务（唯一约束）。已提交评分的作品返回 409。
    """
    comp = await session.get(Competition, payload.competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    ensure_not_paused(comp)
    if comp.state not in (
        CompetitionState.SUBMISSION_OPEN.value,
        CompetitionState.SUBMISSION_CLOSED.value,
        CompetitionState.REVIEWING.value,
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前赛事阶段不可领取评审任务")

    sub = await session.get(Submission, payload.submission_id)
    if sub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "提交记录不存在")
    if sub.status not in (SubmissionStatus.SUBMITTED.value, SubmissionStatus.LOCKED.value):
        raise HTTPException(status.HTTP_409_CONFLICT, "该论文尚未正式提交，暂不可评阅")
    enr = await session.get(Enrollment, sub.enrollment_id)
    if enr is None or enr.competition_id != payload.competition_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "该提交不属于此赛事")
    block = expert_visibility_block(comp, sub)
    if block:
        raise HTTPException(status.HTTP_409_CONFLICT, f"{block}，暂不可评阅")

    if user.role == Role.JUDGE.value and not user.can_review:
        raise HTTPException(status.HTTP_409_CONFLICT, "该专家账号已停用，不能接收评审任务")

    team = await session.get(Team, enr.team_id)
    if (
        user.role == Role.JUDGE.value
        and team is not None
        and user.school
        and team.school
        and user.school == team.school
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "回避冲突：专家不能评审本校队伍")

    existing = (
        await session.execute(
            select(ReviewTask).where(
                ReviewTask.submission_id == payload.submission_id,
                ReviewTask.reviewer_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.status == ReviewTaskStatus.SUBMITTED.value:
            raise HTTPException(status.HTTP_409_CONFLICT, "您已提交该论文评分，不可重复领取")
        if existing.status == ReviewTaskStatus.REPLACED.value:
            raise HTTPException(status.HTTP_409_CONFLICT, "该评审任务已被替换")
        return ReviewTaskOut.model_validate(existing)

    task = ReviewTask(
        competition_id=payload.competition_id,
        submission_id=payload.submission_id,
        reviewer_id=user.id,
        rubric_id=None,
        status=ReviewTaskStatus.ASSIGNED.value,
        material_ref=uuid.uuid4().hex[:12].upper(),
    )
    session.add(task)
    await session.flush()
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="ReviewTask",
        object_id=task.id,
        actor=user,
        after={
            "submission_id": payload.submission_id,
            "reviewer_id": user.id,
            "via": "self_claim",
        },
    )
    await session.flush()
    return ReviewTaskOut.model_validate(task)


def _anonymous_filename(
    task: ReviewTask, version: SubmissionVersion | None, blob: BlobObject | None
) -> str | None:
    """生成匿名文件名，剥离原始文件名以防队伍/学校信息泄漏。"""
    if version is None or blob is None:
        return None
    ext = Path(blob.original_name).suffix.lower() if blob.original_name else ""
    return f"{task.material_ref}_v{version.version_no}{ext}"


@router.get(
    "/review-tasks/{task_id}/material",
    response_model=AnonymousMaterial,
    summary="读取匿名材料（FR-014）",
)
async def read_material(
    task_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(_judge),
) -> AnonymousMaterial:
    task = await session.get(ReviewTask, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "任务不存在")
    if task.reviewer_id != user.id and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "不是你的评审任务")

    sub = await session.get(Submission, task.submission_id)
    assert sub is not None
    comp = await session.get(Competition, task.competition_id)
    assert comp is not None
    if comp.require_school_review:
        block = expert_visibility_block(comp, sub)
        if block:
            raise HTTPException(status.HTTP_409_CONFLICT, block)

    version: SubmissionVersion | None = None
    if sub.current_version_id:
        version = await session.get(SubmissionVersion, sub.current_version_id)

    blob: BlobObject | None = None
    if version:
        blob = await session.get(BlobObject, version.blob_id)

    rubric = parse_rubric(comp.rule_profile, RUBRIC_ITEMS)

    # 只返回匿名化字段：无队伍名、学校、成员、指导教师、原始文件名
    return AnonymousMaterial(
        task_id=task.id,
        competition_title=comp.title,
        problem_code=f"作品编号 {task.material_ref}",
        version_no=version.version_no if version else 0,
        file_name=_anonymous_filename(task, version, blob),
        file_size=blob.size_bytes if blob else None,
        note=version.note if version else None,
        rubric=rubric,
    )


@router.get(
    "/review-tasks/{task_id}/material/download",
    summary="下载匿名评审材料（FR-014）",
)
async def download_material(
    task_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(_judge),
) -> FileResponse:
    task = await session.get(ReviewTask, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "任务不存在")
    if task.reviewer_id != user.id and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "不是你的评审任务")

    sub = await session.get(Submission, task.submission_id)
    if sub is None or not sub.current_version_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "当前提交暂无可下载文件")
    comp = await session.get(Competition, task.competition_id)
    if comp is not None and comp.require_school_review:
        block = expert_visibility_block(comp, sub)
        if block:
            raise HTTPException(status.HTTP_409_CONFLICT, block)

    version = await session.get(SubmissionVersion, sub.current_version_id)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "提交版本不存在")

    blob = await session.get(BlobObject, version.blob_id)
    if blob is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件对象不存在")

    file_path = get_storage().path_of(blob.storage_key)
    if not file_path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件不存在于存储中")

    anon_name = _anonymous_filename(task, version, blob) or f"{task.material_ref}.bin"
    return FileResponse(
        path=file_path,
        filename=anon_name,
        media_type=blob.mime_type or "application/octet-stream",
    )


# ───────────────────── 评分（FR-015）─────────────────────
@router.post("/review-tasks/{task_id}/score", response_model=ScoreOut, summary="提交评分")
async def submit_score(
    task_id: str,
    payload: ScoreSubmit,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(_judge),
) -> ScoreOut:
    task = await session.get(ReviewTask, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "任务不存在")
    if task.reviewer_id != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "不是你的评审任务")
    if task.status == ReviewTaskStatus.SUBMITTED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "该任务已评分，不能重复提交")
    if task.status == ReviewTaskStatus.REPLACED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "该任务已被替换，无法提交评分")

    comp = await session.get(Competition, task.competition_id)
    assert comp is not None
    ensure_not_paused(comp)
    if comp.require_school_review:
        sub = await session.get(Submission, task.submission_id)
        if sub is not None:
            block = expert_visibility_block(comp, sub)
            if block:
                raise HTTPException(status.HTTP_409_CONFLICT, f"{block}，暂不可提交评分")
    rubric = parse_rubric(comp.rule_profile, RUBRIC_ITEMS)

    # 必填项校验：评语至少 10 字
    if not payload.comment or len(payload.comment.strip()) < 10:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "评语不少于 10 字")

    total = compute_total(payload.dimension, rubric)

    record = ScoreRecord(
        task_id=task.id,
        reviewer_id=user.id,
        dimension_json=json.dumps(payload.dimension, ensure_ascii=False),
        total_score=total,
        comment=payload.comment,
        authority=ScoreAuthority.HUMAN.value,
        is_final=True,
    )
    session.add(record)

    task.status = ReviewTaskStatus.SUBMITTED.value

    await audit.record(
        session,
        action=AuditAction.SCORE,
        object_type="ScoreRecord",
        object_id=record.id,
        actor=user,
        after={"task_id": task.id, "total": total},
    )
    await session.flush()
    return ScoreOut.model_validate(record)


# ───────────────────── 进度（FR-016）─────────────────────
@router.get(
    "/competitions/{competition_id}/review-progress",
    response_model=ReviewProgress,
    summary="评审进度看板",
)
async def review_progress(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> ReviewProgress:
    rows = (
        await session.execute(
            select(ReviewTask).where(ReviewTask.competition_id == competition_id)
        )
    ).scalars().all()

    mark_overdue(rows)
    await session.flush()

    counts = {s.value: 0 for s in ReviewTaskStatus}
    for t in rows:
        counts[t.status] = counts.get(t.status, 0) + 1

    total = len(rows)
    done = counts[ReviewTaskStatus.SUBMITTED.value]
    return ReviewProgress(
        competition_id=competition_id,
        total_tasks=total,
        submitted=done,
        in_progress=counts[ReviewTaskStatus.IN_PROGRESS.value],
        assigned=counts[ReviewTaskStatus.ASSIGNED.value],
        overdue=counts[ReviewTaskStatus.OVERDUE.value],
        completion_rate=round(done / total, 4) if total else 0.0,
    )


class ExpertProgress(BaseModel):
    reviewer_id: str
    reviewer_name: str | None = None
    reviewer_email: str | None = None
    total_tasks: int = 0
    assigned: int = 0
    in_progress: int = 0
    submitted: int = 0
    overdue: int = 0
    replaced: int = 0
    completion_rate: float = 0.0


@router.get(
    "/competitions/{competition_id}/review-progress/by-expert",
    response_model=list[ExpertProgress],
    summary="按专家统计评审进度（FR-016）",
)
async def review_progress_by_expert(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[ExpertProgress]:
    rows = (
        await session.execute(
            select(ReviewTask)
            .where(ReviewTask.competition_id == competition_id)
            .options(selectinload(ReviewTask.reviewer))
        )
    ).scalars().all()
    mark_overdue(rows)
    await session.flush()

    grouped: dict[str, list[ReviewTask]] = {}
    for t in rows:
        grouped.setdefault(t.reviewer_id, []).append(t)

    out: list[ExpertProgress] = []
    for reviewer_id, tasks in grouped.items():
        counts: dict[str, int] = {}
        for t in tasks:
            counts[t.status] = counts.get(t.status, 0) + 1
        total = len(tasks)
        done = counts.get(ReviewTaskStatus.SUBMITTED.value, 0)
        first = tasks[0]
        out.append(
            ExpertProgress(
                reviewer_id=reviewer_id,
                reviewer_name=first.reviewer_name,
                reviewer_email=first.reviewer_email,
                total_tasks=total,
                assigned=counts.get(ReviewTaskStatus.ASSIGNED.value, 0),
                in_progress=counts.get(ReviewTaskStatus.IN_PROGRESS.value, 0),
                submitted=done,
                overdue=counts.get(ReviewTaskStatus.OVERDUE.value, 0),
                replaced=counts.get(ReviewTaskStatus.REPLACED.value, 0),
                completion_rate=round(done / total, 4) if total else 0.0,
            )
        )
    out.sort(key=lambda x: (-x.overdue, -(x.total_tasks - x.submitted), x.reviewer_id))
    return out


@router.post(
    "/competitions/{competition_id}/review-reminders",
    summary="发送评审逾期/待办提醒（管理员）",
)
async def remind_reviewers(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> dict[str, int]:
    comp = await session.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    tasks = (
        await session.execute(
            select(ReviewTask)
            .where(ReviewTask.competition_id == competition_id)
            .options(selectinload(ReviewTask.reviewer))
        )
    ).scalars().all()
    mark_overdue(tasks)
    await session.flush()

    pending = [
        t
        for t in tasks
        if t.status
        in (
            ReviewTaskStatus.ASSIGNED.value,
            ReviewTaskStatus.IN_PROGRESS.value,
            ReviewTaskStatus.OVERDUE.value,
        )
    ]
    grouped: dict[str, list[ReviewTask]] = {}
    for t in pending:
        grouped.setdefault(t.reviewer_id, []).append(t)

    notified = 0
    for reviewer_id, items in grouped.items():
        overdue_count = sum(
            1 for i in items if i.status == ReviewTaskStatus.OVERDUE.value
        )
        created = await notify_users(
            session,
            recipient_ids=[reviewer_id],
            competition_id=competition_id,
            title=f"评审任务提醒：{comp.title}",
            body=(
                f"您还有 {len(items)} 个未完成评审任务，其中 {overdue_count} 个已逾期，"
                "请尽快前往「双盲评审任务」处理。"
            ),
        )
        notified += len(created)
    await session.flush()
    return {
        "tasks": len(pending),
        "reviewers": len(grouped),
        "overdue": sum(1 for t in pending if t.status == ReviewTaskStatus.OVERDUE.value),
        "notified": notified,
    }


@router.get(
    "/competitions/{competition_id}/review-tasks",
    response_model=list[ReviewTaskOut],
    summary="赛事全部评审任务（管理员视角）",
)
async def list_tasks(
    competition_id: str,
    status_filter: ReviewTaskStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=100),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[ReviewTaskOut]:
    stmt = (
        select(ReviewTask)
        .where(ReviewTask.competition_id == competition_id)
        .options(selectinload(ReviewTask.reviewer))
        .order_by(ReviewTask.created_at)
    )
    if status_filter is not None:
        stmt = stmt.where(ReviewTask.status == status_filter.value)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.join(User, User.id == ReviewTask.reviewer_id).where(
            ReviewTask.material_ref.like(like)
            | User.name.like(like)
            | User.email.like(like)
        )
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [ReviewTaskOut.model_validate(t) for t in rows]
