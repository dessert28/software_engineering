"""路由：作品提交与版本管理（FR-009～FR-011）。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.constants import (
    AuditAction,
    CompetitionState,
    OcrStatus,
    ParseStatus,
    Role,
    SchoolReviewStatus,
    SubmissionStatus,
    TeamMemberRole,
)
from app.core.deps import get_current_user, require_roles
from app.db.session import get_session
from app.models import (
    BlobObject,
    Competition,
    Enrollment,
    OcrTask,
    Submission,
    SubmissionVersion,
    Team,
    TeamMember,
    User,
)
from app.schemas import SchoolReviewDecision, SchoolReviewQueueItem, SubmissionOut, VersionOut
from app.services import ai as ai_service
from app.services import audit
from app.services.document_parse import parse_blob
from app.services.job_handlers import OCR_EXTRACT
from app.services.jobs import enqueue
from app.services.notify import notify_users
from app.services.upload_policy import validate_content_type
from app.services.rules import (
    ensure_not_paused,
    ensure_submittable,
    ensure_version_before_deadline,
    is_submission_open,
)
from app.services.storage import get_storage

router = APIRouter(prefix="/submissions", tags=["作品提交"])


async def _load_submission(session: AsyncSession, submission_id: str) -> Submission:
    stmt = (
        select(Submission)
        .where(Submission.id == submission_id)
        .options(selectinload(Submission.versions).selectinload(SubmissionVersion.blob))
        .execution_options(populate_existing=True)
    )
    sub = (await session.execute(stmt)).scalar_one_or_none()
    if sub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "提交记录不存在")
    return sub


# 按 FR 角色口径划分提交操作权限：
# - FR-009 上传：队长；FR-010 版本管理：队长/队员；FR-011 提交/撤回：队长。
_READ_TEAM_ROLES = frozenset(
    {
        TeamMemberRole.CAPTAIN.value,
        TeamMemberRole.MEMBER.value,
        TeamMemberRole.ADVISOR.value,
    }
)
_VERSION_ROLES = frozenset({TeamMemberRole.CAPTAIN.value, TeamMemberRole.MEMBER.value})
_CAPTAIN_ONLY = frozenset({TeamMemberRole.CAPTAIN.value})


async def _ensure_allowed(
    session: AsyncSession,
    submission: Submission,
    user: User,
    roles: frozenset[str],
) -> None:
    """只有具备指定队内角色的成员或管理员能操作提交。"""
    if user.role == Role.ADMIN.value:
        return
    enr = await session.get(Enrollment, submission.enrollment_id)
    assert enr is not None
    member = (
        await session.execute(
            select(TeamMember).where(
                TeamMember.team_id == enr.team_id, TeamMember.user_id == user.id
            )
        )
    ).scalar_one_or_none()
    if member is None or member.role_in_team not in roles:
        labels = {
            TeamMemberRole.CAPTAIN.value: "队长",
            TeamMemberRole.MEMBER.value: "队员",
            TeamMemberRole.ADVISOR.value: "指导教师",
        }
        allowed = "、".join(labels.get(r, r) for r in sorted(roles))
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, f"当前操作仅允许：{allowed}（或管理员）"
        )


async def _is_teacher_for_team(session: AsyncSession, user: User, team: Team) -> bool:
    """判断教师是否为该队伍指导教师或同校审核教师。"""
    if user.role != Role.TEACHER.value:
        return False
    if user.school and team.school and user.school == team.school:
        return True
    advisor = (
        await session.execute(
            select(TeamMember.id).where(
                TeamMember.team_id == team.id,
                TeamMember.user_id == user.id,
                TeamMember.role_in_team == TeamMemberRole.ADVISOR.value,
            )
        )
    ).scalar_one_or_none()
    return advisor is not None


# ───────────────────── 学校审核队列（需在 /{submission_id} 之前注册）─────────────────────
@router.get(
    "/school-review/queue",
    response_model=list[SchoolReviewQueueItem],
    summary="学校审核队列（教师/管理员）",
)
async def list_school_review_queue(
    competition_id: str | None = Query(default=None),
    school_review_status: SchoolReviewStatus | None = Query(default=None),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_roles(Role.TEACHER, Role.ADMIN)),
) -> list[SchoolReviewQueueItem]:
    stmt = (
        select(Submission, Enrollment, Team, Competition)
        .join(Enrollment, Submission.enrollment_id == Enrollment.id)
        .join(Team, Enrollment.team_id == Team.id)
        .join(Competition, Enrollment.competition_id == Competition.id)
        .options(selectinload(Submission.versions).selectinload(SubmissionVersion.blob))
    )
    if competition_id:
        stmt = stmt.where(Competition.id == competition_id)
    if school_review_status is not None:
        stmt = stmt.where(Submission.school_review_status == school_review_status.value)

    rows = (await session.execute(stmt)).all()

    advised_team_ids: set[str] = set()
    if user.role == Role.TEACHER.value:
        advised_team_ids = set(
            (
                await session.execute(
                    select(TeamMember.team_id).where(
                        TeamMember.user_id == user.id,
                        TeamMember.role_in_team == TeamMemberRole.ADVISOR.value,
                    )
                )
            )
            .scalars()
            .all()
        )

    reviewer_ids = {
        sub.school_reviewed_by for sub, _, _, _ in rows if sub.school_reviewed_by
    }
    reviewer_names: dict[str, str] = {}
    if reviewer_ids:
        rev_rows = (
            await session.execute(select(User.id, User.name).where(User.id.in_(reviewer_ids)))
        ).all()
        reviewer_names = {uid: uname for uid, uname in rev_rows}

    items: list[SchoolReviewQueueItem] = []
    for sub, enr, team, comp in rows:
        if (
            not comp.require_school_review
            and sub.school_review_status == SchoolReviewStatus.NOT_SUBMITTED.value
        ):
            continue
        if user.role == Role.TEACHER.value:
            same_school = bool(user.school and team.school and user.school == team.school)
            if not same_school and team.id not in advised_team_ids:
                continue

        cur_ver = next((v for v in sub.versions if v.id == sub.current_version_id), None)
        if cur_ver is None and sub.versions:
            cur_ver = sub.versions[-1]

        items.append(
            SchoolReviewQueueItem(
                submission_id=sub.id,
                enrollment_id=enr.id,
                competition_id=comp.id,
                competition_title=comp.title,
                competition_state=comp.state,
                require_school_review=comp.require_school_review,
                submission_closes_at=comp.submission_closes_at,
                team_id=team.id,
                team_name=team.name,
                team_school=team.school,
                status=sub.status,
                school_review_status=sub.school_review_status,
                school_review_comment=sub.school_review_comment,
                school_review_requested_at=sub.school_review_requested_at,
                school_reviewed_at=sub.school_reviewed_at,
                school_reviewed_by_name=(
                    reviewer_names.get(sub.school_reviewed_by)
                    if sub.school_reviewed_by
                    else None
                ),
                current_version_id=cur_ver.id if cur_ver else None,
                current_version_no=cur_ver.version_no if cur_ver else None,
                current_file_name=cur_ver.file_name if cur_ver else None,
                current_file_size=cur_ver.file_size if cur_ver else None,
                current_md5=cur_ver.md5 if cur_ver else None,
                version_count=len(sub.versions),
            )
        )

    def _sort_key(it: SchoolReviewQueueItem) -> tuple[int, float]:
        prio = 0 if it.school_review_status == SchoolReviewStatus.PENDING else 1
        ts = (it.school_review_requested_at or it.school_reviewed_at)
        return (prio, -(ts.timestamp() if ts else 0.0))

    items.sort(key=_sort_key)
    return items


# ───────────────────── 创建 / 读取 ─────────────────────
@router.post("/by-enrollment/{enrollment_id}", response_model=SubmissionOut, status_code=201,
             summary="为报名创建提交记录")
async def create_submission(
    enrollment_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> SubmissionOut:
    enr = await session.get(Enrollment, enrollment_id)
    if enr is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "报名记录不存在")

    same_team = (
        await session.execute(
            select(TeamMember).where(TeamMember.team_id == enr.team_id, TeamMember.user_id == user.id)
        )
    ).scalar_one_or_none()
    if same_team is None and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "你不是该队伍成员")

    if enr.status != "APPROVED" and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "报名尚未通过资格审核")

    exists = (
        await session.execute(select(Submission).where(Submission.enrollment_id == enrollment_id))
    ).scalar_one_or_none()
    if exists:
        return SubmissionOut.model_validate(await _load_submission(session, exists.id))

    if (
        user.role != Role.ADMIN.value
        and (same_team is None or same_team.role_in_team != TeamMemberRole.CAPTAIN.value)
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有队长或管理员可以创建提交记录")

    sub = Submission(enrollment_id=enrollment_id, status=SubmissionStatus.DRAFT.value)
    session.add(sub)
    await session.flush()
    return SubmissionOut.model_validate(await _load_submission(session, sub.id))


@router.get("/{submission_id}", response_model=SubmissionOut, summary="提交详情与版本列表")
async def get_submission(
    submission_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> SubmissionOut:
    sub = await _load_submission(session, submission_id)
    await _ensure_allowed(session, sub, user, _READ_TEAM_ROLES)
    return SubmissionOut.model_validate(sub)


# ───────────────────── 上传新版本 ─────────────────────
@router.post("/{submission_id}/versions", response_model=VersionOut, status_code=201,
             summary="上传新版本（FR-009/FR-010）")
async def upload_version(
    submission_id: str,
    file: UploadFile = File(...),
    note: str | None = Form(default=None),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> VersionOut:
    sub = await _load_submission(session, submission_id)
    await _ensure_allowed(session, sub, user, _CAPTAIN_ONLY)

    enr = await session.get(Enrollment, sub.enrollment_id)
    assert enr is not None
    comp = await session.get(Competition, enr.competition_id)
    assert comp is not None

    ensure_version_before_deadline(comp)

    name = file.filename or "unnamed"
    ext = Path(name).suffix.lower()
    if ext not in settings.allowed_extensions:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"不支持的文件类型 {ext}，允许：{', '.join(sorted(settings.allowed_extensions))}",
        )
    try:
        validate_content_type(ext, file.content_type)
    except ValueError as exc:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, str(exc)) from exc

    storage = get_storage()
    storage_key = f"{uuid.uuid4().hex}{ext}"

    # 流式落盘：边写边算 md5，内存占用恒定为 1MB，超限立即中断并清理半成品。
    await file.seek(0)
    try:
        md5, size = await asyncio.to_thread(
            storage.put_fileobj,
            storage_key,
            file.file,
            max_bytes=settings.max_upload_bytes,
        )
    except ValueError as exc:
        raise HTTPException(
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            f"文件超过上限 {settings.max_upload_bytes // (1024 * 1024)} MB",
        ) from exc

    if size == 0:
        storage.delete(storage_key)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "文件为空")

    # 秒传：同 md5+size 的 blob 已存在则复用，ref_count +1
    blob = (
        await session.execute(
            select(BlobObject).where(BlobObject.md5 == md5, BlobObject.size_bytes == size)
        )
    ).scalar_one_or_none()

    if blob is None:
        blob = BlobObject(
            md5=md5,
            size_bytes=size,
            storage_key=storage_key,
            original_name=name,
            mime_type=file.content_type,
            ref_count=1,
        )
        session.add(blob)
        await session.flush()
    else:
        blob.ref_count += 1
        storage.delete(storage_key)  # 内容重复，刚写的那份丢掉

    next_no = (
        await session.execute(
            select(func.coalesce(func.max(SubmissionVersion.version_no), 0)).where(
                SubmissionVersion.submission_id == submission_id
            )
        )
    ).scalar_one() + 1

    version = SubmissionVersion(
        submission_id=submission_id,
        version_no=next_no,
        blob_id=blob.id,
        note=note,
        uploaded_by=user.id,
    )
    session.add(version)
    await session.flush()
    await session.refresh(version, ["blob"])

    # 文档解析：提取正文供人工核对与 AI 预评级复用；扫描件/失败件进 OCR 队列。
    parse_result = await asyncio.to_thread(parse_blob, blob)
    version.parse_status = parse_result.status
    version.parse_method = parse_result.method
    version.parsed_text = parse_result.text or None
    if parse_result.status in (ParseStatus.OCR_REQUIRED.value, ParseStatus.FAILED.value):
        ocr_task = OcrTask(
            version_id=version.id,
            competition_id=comp.id,
            submission_id=submission_id,
            status=OcrStatus.PENDING.value,
            reason=parse_result.reason,
        )
        session.add(ocr_task)
        await session.flush()
        # 自动入队后台 OCR 任务；worker 消费后回填版本正文
        await enqueue(session, OCR_EXTRACT, {"ocr_task_id": ocr_task.id})

    sub.current_version_id = version.id
    # 防篡改：一旦上传新版本，旧版本的学校审核结论自动失效，必须重新送校审
    if sub.school_review_status != SchoolReviewStatus.NOT_SUBMITTED.value:
        sub.school_review_status = SchoolReviewStatus.NOT_SUBMITTED.value
        sub.school_reviewed_version_id = None
        sub.school_review_requested_at = None

    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="SubmissionVersion",
        object_id=version.id,
        actor=user,
        after={"submission_id": submission_id, "version_no": next_no, "md5": md5, "size": size},
    )
    return VersionOut.model_validate(version)


@router.post(
    "/{submission_id}/versions/{version_id}/activate",
    response_model=SubmissionOut,
    summary="切换当前提交版本（FR-010）",
)
async def activate_version(
    submission_id: str,
    version_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> SubmissionOut:
    sub = await _load_submission(session, submission_id)
    await _ensure_allowed(session, sub, user, _VERSION_ROLES)
    enr = await session.get(Enrollment, sub.enrollment_id)
    assert enr is not None
    comp = await session.get(Competition, enr.competition_id)
    assert comp is not None
    ensure_version_before_deadline(comp)
    if sub.status in (SubmissionStatus.SUBMITTED.value, SubmissionStatus.LOCKED.value):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "作品已提交或锁定，不能切换当前版本"
        )
    version = (
        await session.execute(
            select(SubmissionVersion).where(
                SubmissionVersion.id == version_id,
                SubmissionVersion.submission_id == submission_id,
            )
        )
    ).scalar_one_or_none()
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "提交版本不存在")
    if sub.current_version_id == version.id:
        return SubmissionOut.model_validate(await _load_submission(session, submission_id))

    before = {
        "current_version_id": sub.current_version_id,
        "school_review_status": sub.school_review_status,
    }
    sub.current_version_id = version.id
    # 切换版本视同变更送审版本，旧校审结论失效
    if sub.school_review_status != SchoolReviewStatus.NOT_SUBMITTED.value:
        sub.school_review_status = SchoolReviewStatus.NOT_SUBMITTED.value
        sub.school_reviewed_version_id = None
        sub.school_review_requested_at = None
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="Submission",
        object_id=sub.id,
        actor=user,
        before=before,
        after={
            "current_version_id": sub.current_version_id,
            "version_no": version.version_no,
            "school_review_status": sub.school_review_status,
        },
        reason="切换当前提交版本",
    )
    await session.flush()
    return SubmissionOut.model_validate(await _load_submission(session, submission_id))


@router.get(
    "/{submission_id}/versions/{version_id}/download",
    summary="下载作品版本文件",
)
async def download_version(
    submission_id: str,
    version_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> FileResponse:
    sub = await session.get(Submission, submission_id)
    if sub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "提交记录不存在")

    enr = await session.get(Enrollment, sub.enrollment_id)
    assert enr is not None
    if user.role != Role.ADMIN.value:
        member = (
            await session.execute(
                select(TeamMember).where(
                    TeamMember.team_id == enr.team_id, TeamMember.user_id == user.id
                )
            )
        ).scalar_one_or_none()
        if member is None:
            team = await session.get(Team, enr.team_id)
            if team is None or not await _is_teacher_for_team(session, user, team):
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN, "只有队伍成员、本校审核教师或管理员可以下载该作品"
                )
            # 同校非绑定教师仅在学校审核场景下可核验材料，避免查看普通参赛作品
            if sub.school_review_status == SchoolReviewStatus.NOT_SUBMITTED.value:
                raise HTTPException(
                    status.HTTP_403_FORBIDDEN, "同校教师仅可核验已提交学校审核的作品"
                )

    version = (
        await session.execute(
            select(SubmissionVersion).where(
                SubmissionVersion.id == version_id,
                SubmissionVersion.submission_id == submission_id,
            )
        )
    ).scalar_one_or_none()
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "提交版本不存在")

    blob = await session.get(BlobObject, version.blob_id)
    if blob is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件对象不存在")

    file_path = get_storage().path_of(blob.storage_key)
    if not file_path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件不存在于存储中")

    return FileResponse(
        path=file_path,
        filename=blob.original_name or f"submission_v{version.version_no}.bin",
        media_type=blob.mime_type or "application/octet-stream",
    )


# ───────────────────── 学校审核（提交前脱敏与格式初审）─────────────────────
@router.post(
    "/{submission_id}/request-school-review",
    response_model=SubmissionOut,
    summary="申请学校审核（学生提交前必经校审）",
)
async def request_school_review(
    submission_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> SubmissionOut:
    sub = await _load_submission(session, submission_id)
    await _ensure_allowed(session, sub, user, _CAPTAIN_ONLY)

    enr = await session.get(Enrollment, sub.enrollment_id)
    assert enr is not None
    comp = await session.get(Competition, enr.competition_id)
    assert comp is not None
    team = await session.get(Team, enr.team_id)
    assert team is not None

    if not is_submission_open(comp):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前不在提交时间窗内，无法申请学校审核")
    if not sub.current_version_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "请先上传论文版本后再提交学校审核")
    if sub.status in (SubmissionStatus.SUBMITTED.value, SubmissionStatus.LOCKED.value):
        raise HTTPException(status.HTTP_409_CONFLICT, "作品已正式提交，无需再次学校审核")
    if (
        sub.school_review_status == SchoolReviewStatus.PENDING.value
        and sub.school_reviewed_version_id == sub.current_version_id
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前版本已提交学校审核，请等待审核结果")

    before = {
        "school_review_status": sub.school_review_status,
        "school_reviewed_version_id": sub.school_reviewed_version_id,
    }
    sub.school_review_status = SchoolReviewStatus.PENDING.value
    sub.school_reviewed_version_id = sub.current_version_id
    sub.school_review_requested_at = datetime.now(UTC)
    sub.school_review_comment = None

    await audit.record(
        session,
        action=AuditAction.SCHOOL_REVIEW,
        object_type="Submission",
        object_id=sub.id,
        actor=user,
        before=before,
        after={
            "school_review_status": sub.school_review_status,
            "version_id": sub.current_version_id,
        },
        reason="提交学校审核",
    )

    advisor_ids = (
        await session.execute(
            select(TeamMember.user_id).where(
                TeamMember.team_id == team.id,
                TeamMember.role_in_team == TeamMemberRole.ADVISOR.value,
            )
        )
    ).scalars().all()
    school_teacher_ids: list[str] = []
    if team.school:
        school_teacher_ids = list(
            (
                await session.execute(
                    select(User.id).where(
                        User.role == Role.TEACHER.value,
                        User.school == team.school,
                        User.is_active.is_(True),
                    )
                )
            )
            .scalars()
            .all()
        )
    recipients = list(advisor_ids) + school_teacher_ids
    if not recipients:
        recipients = list(
            (
                await session.execute(
                    select(User.id).where(User.role == Role.ADMIN.value, User.is_active.is_(True))
                )
            )
            .scalars()
            .all()
        )
    await notify_users(
        session,
        recipient_ids=recipients,
        competition_id=comp.id,
        title=f"待学校审核：{team.name}（{comp.title}）",
        body=(
            f"队伍「{team.name}」（{team.school or '未填学校'}）已上传论文并提交学校审核，"
            "请前往「学校审核」工作台核对格式与匿名脱敏情况。"
        ),
    )
    await session.flush()
    return SubmissionOut.model_validate(await _load_submission(session, submission_id))


@router.post(
    "/{submission_id}/school-review",
    response_model=SubmissionOut,
    summary="完成学校审核（本校教师/管理员通过或退回）",
)
async def decide_school_review(
    submission_id: str,
    payload: SchoolReviewDecision,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_roles(Role.TEACHER, Role.ADMIN)),
) -> SubmissionOut:
    sub = await _load_submission(session, submission_id)
    enr = await session.get(Enrollment, sub.enrollment_id)
    assert enr is not None
    comp = await session.get(Competition, enr.competition_id)
    assert comp is not None
    team = await session.get(Team, enr.team_id)
    assert team is not None

    if user.role != Role.ADMIN.value and not await _is_teacher_for_team(session, user, team):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只能审核本校或本人指导队伍的作品")

    # 已正式提交的作品不允许再改校审结论；但仍处于「待学校审核」的例外——
    # 管理员特批提交可能绕过校审，必须允许教师补审通过后专家端才可见。
    if (
        sub.status in (SubmissionStatus.SUBMITTED.value, SubmissionStatus.LOCKED.value)
        and sub.school_review_status != SchoolReviewStatus.PENDING.value
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "作品已正式提交，不能变更学校审核状态")
    if not sub.current_version_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "该作品尚未上传任何版本")
    if sub.school_review_status != SchoolReviewStatus.PENDING.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "该作品当前不处于待学校审核状态")

    comment = (payload.comment or "").strip()
    if payload.status == SchoolReviewStatus.REJECTED.value and len(comment) < 4:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "退回学校审核必须填写至少 4 字的修改意见"
        )

    before = {"school_review_status": sub.school_review_status}
    sub.school_review_status = payload.status
    sub.school_review_comment = comment or None
    sub.school_reviewed_by = user.id
    sub.school_reviewed_at = datetime.now(UTC)
    sub.school_reviewed_version_id = sub.current_version_id

    await audit.record(
        session,
        action=AuditAction.SCHOOL_REVIEW,
        object_type="Submission",
        object_id=sub.id,
        actor=user,
        before=before,
        after={
            "school_review_status": sub.school_review_status,
            "version_id": sub.current_version_id,
        },
        reason=comment or payload.status,
    )

    student_ids = (
        await session.execute(
            select(TeamMember.user_id).where(
                TeamMember.team_id == team.id,
                TeamMember.role_in_team.in_(
                    [TeamMemberRole.CAPTAIN.value, TeamMemberRole.MEMBER.value]
                ),
            )
        )
    ).scalars().all()
    passed = payload.status == SchoolReviewStatus.APPROVED.value
    await notify_users(
        session,
        recipient_ids=student_ids,
        competition_id=comp.id,
        title=f"学校审核{'通过' if passed else '退回'}：{comp.title}",
        body=(
            f"队伍「{team.name}」的学校审核结果：{'已通过，可前往正式提交作品' if passed else '被退回修改'}。"
            + (f" 审核意见：{comment}" if comment else "")
        ),
    )
    await session.flush()
    return SubmissionOut.model_validate(await _load_submission(session, submission_id))


# ───────────────────── 提交 / 撤回 ─────────────────────
@router.post("/{submission_id}/submit", response_model=SubmissionOut, summary="正式提交（FR-011）")
async def submit(
    submission_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> SubmissionOut:
    sub = await _load_submission(session, submission_id)
    await _ensure_allowed(session, sub, user, _CAPTAIN_ONLY)

    enr = await session.get(Enrollment, sub.enrollment_id)
    assert enr is not None
    comp = await session.get(Competition, enr.competition_id)
    assert comp is not None

    if not is_submission_open(comp):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前不在提交时间窗内")
    if not sub.current_version_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "尚未上传任何版本，无法提交")
    ensure_submittable(comp, sub)
    if comp.require_school_review and (
        sub.school_review_status != SchoolReviewStatus.APPROVED.value
        or sub.school_reviewed_version_id != sub.current_version_id
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "该赛事要求正式提交前先通过学校审核，请先提交当前版本校审并等待本校教师/审核员通过",
        )

    sub.status = SubmissionStatus.SUBMITTED.value
    sub.submitted_at = func.now()

    await audit.record(
        session,
        action=AuditAction.SUBMIT,
        object_type="Submission",
        object_id=sub.id,
        actor=user,
        after={"version_id": sub.current_version_id},
    )
    await session.flush()
    # 任意作品正式提交即自动完成 AI 预评级（L2 深评或 L1 规则兜底），保证每篇提交都有参考分
    await ai_service.assess_version(session, sub.current_version_id, comp, user)
    await session.flush()
    return SubmissionOut.model_validate(await _load_submission(session, submission_id))


class AdminOverrideBody(BaseModel):
    reason: str = Field(min_length=4, max_length=500)


@router.post(
    "/{submission_id}/admin-override-submit",
    response_model=SubmissionOut,
    summary="管理员逾期/窗口外特批提交（FR-011）",
)
async def admin_override_submit(
    submission_id: str,
    payload: AdminOverrideBody,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(require_roles(Role.ADMIN)),
) -> SubmissionOut:
    """管理员特批提交：允许在截止后或时间窗外提交当前版本，必须记录授权原因。"""
    sub = await _load_submission(session, submission_id)
    enr = await session.get(Enrollment, sub.enrollment_id)
    assert enr is not None
    comp = await session.get(Competition, enr.competition_id)
    assert comp is not None

    allowed_states = {
        CompetitionState.RUNNING.value,
        CompetitionState.SUBMISSION_OPEN.value,
        CompetitionState.SUBMISSION_CLOSED.value,
    }
    ensure_not_paused(comp)
    if comp.state not in allowed_states:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "只有比赛进行中、提交开放或提交截止阶段允许管理员特批提交",
        )
    if not sub.current_version_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "尚未上传任何版本，无法特批提交")
    if sub.status in (SubmissionStatus.SUBMITTED.value, SubmissionStatus.LOCKED.value):
        raise HTTPException(status.HTTP_409_CONFLICT, "作品已提交，无需特批")

    before = {"status": sub.status}
    sub.status = (
        SubmissionStatus.LOCKED.value
        if comp.state == CompetitionState.SUBMISSION_CLOSED.value
        else SubmissionStatus.SUBMITTED.value
    )
    sub.submitted_at = datetime.now(UTC)

    await audit.record(
        session,
        action=AuditAction.SUBMIT,
        object_type="Submission",
        object_id=sub.id,
        actor=admin,
        before=before,
        after={
            "status": sub.status,
            "version_id": sub.current_version_id,
            "override": True,
            "competition_state": comp.state,
        },
        reason=payload.reason,
    )
    member_ids = (
        await session.execute(
            select(TeamMember.user_id).where(TeamMember.team_id == enr.team_id)
        )
    ).scalars().all()
    await notify_users(
        session,
        recipient_ids=member_ids,
        competition_id=comp.id,
        title=f"作品已由管理员特批提交：{comp.title}",
        body=f"队伍作品已由管理员特批提交。授权原因：{payload.reason}",
    )
    await session.flush()
    # 特批提交同样自动完成 AI 预评级，保证每篇提交都有参考分
    await ai_service.assess_version(session, sub.current_version_id, comp, admin)
    await session.flush()
    return SubmissionOut.model_validate(await _load_submission(session, submission_id))


@router.post("/{submission_id}/withdraw", response_model=SubmissionOut, summary="撤回提交")
async def withdraw(
    submission_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> SubmissionOut:
    sub = await _load_submission(session, submission_id)
    await _ensure_allowed(session, sub, user, _CAPTAIN_ONLY)

    if sub.status != SubmissionStatus.SUBMITTED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "只有已提交状态可以撤回")

    enr = await session.get(Enrollment, sub.enrollment_id)
    assert enr is not None
    comp = await session.get(Competition, enr.competition_id)
    assert comp is not None
    if not is_submission_open(comp):
        raise HTTPException(status.HTTP_409_CONFLICT, "已过截止时间，无法撤回")

    sub.status = SubmissionStatus.WITHDRAWN.value
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="Submission",
        object_id=sub.id,
        actor=user,
        after={"status": sub.status},
        reason="用户撤回",
    )
    await session.flush()
    return SubmissionOut.model_validate(await _load_submission(session, submission_id))
