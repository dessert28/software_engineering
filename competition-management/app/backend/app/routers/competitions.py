"""路由：赛事（FR-001～FR-004）。"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.constants import (
    AuditAction,
    CompetitionState,
    Role,
    SchoolReviewStatus,
    SubmissionStatus,
)
from app.core.deps import get_current_user, require_roles
from app.db.session import get_session
from app.models import (
    Announcement,
    BlobObject,
    Competition,
    Enrollment,
    PaperLibraryEvent,
    ProblemAttachment,
    ProblemSet,
    ReviewTask,
    RuleProfile,
    Submission,
    SubmissionVersion,
    Team,
    User,
)
from app.schemas import (
    COMPETITION_TIME_FIELDS,
    AdminSubmissionItem,
    AnnouncementCreate,
    AnnouncementOut,
    CompetitionCreate,
    CompetitionOut,
    CompetitionUpdate,
    ProblemAttachmentOut,
    ProblemCreate,
    ProblemOut,
    ProblemUpdate,
    SubmittedPaperOut,
    TransitionOut,
    TransitionRequest,
    validate_competition_times,
    validate_team_size_range,
)
from app.services import audit, paper_library
from app.services.notify import notify_users
from app.services.rules import (
    PROBLEM_VISIBLE_STATES,
    allowed_next_states,
    expert_visibility_block,
    validate_transition,
)
from app.services.scheduler import auto_advance_due
from app.services.storage import get_storage

router = APIRouter(prefix="/competitions", tags=["赛事"])

_admin = require_roles(Role.ADMIN)


async def _get_competition(session: AsyncSession, competition_id: str) -> Competition:
    comp = await session.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    return comp


async def _get_problem(
    session: AsyncSession, competition_id: str, problem_id: str
) -> ProblemSet:
    stmt = (
        select(ProblemSet)
        .where(ProblemSet.id == problem_id, ProblemSet.competition_id == competition_id)
        .options(selectinload(ProblemSet.attachments))
    )
    prob = (await session.execute(stmt)).scalar_one_or_none()
    if prob is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "题目不存在")
    return prob


def _ensure_not_archived(comp: Competition) -> None:
    if comp.state == CompetitionState.ARCHIVED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "已归档赛事不可修改")


def _announcement_visible(ann: Announcement, user: User) -> bool:
    """公告可见范围：ALL / 逗号分隔角色代码 / STUDENT(组长+队员) / PARTICIPANTS。"""
    if user.role == Role.ADMIN.value:
        return True
    raw = (ann.visible_to or "ALL").strip().upper()
    tokens = {t.strip() for t in raw.replace(";", ",").split(",") if t.strip()}
    if not tokens or "ALL" in tokens:
        return True
    if "STUDENT" in tokens or "PARTICIPANTS" in tokens:
        tokens |= {Role.CAPTAIN.value, Role.MEMBER.value}
    return user.role in tokens


class PauseBody(BaseModel):
    reason: str = Field(min_length=2, max_length=500)


class ResumeBody(BaseModel):
    reason: str | None = Field(default=None, max_length=500)


async def _release_blob_ref(session: AsyncSession, blob_id: str) -> None:
    blob = await session.get(BlobObject, blob_id)
    if blob is not None and blob.ref_count > 0:
        blob.ref_count -= 1


# ───────────────────── 赛事 CRUD ─────────────────────
@router.get("", response_model=list[CompetitionOut], summary="赛事列表")
async def list_competitions(
    state: CompetitionState | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    event_only: bool = Query(default=False, description="仅返回论文库 5 类评级赛事（2027 起）"),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[CompetitionOut]:
    if event_only:
        # 确保 2027 起每年的 5 类赛事档案及对应赛事记录已生成
        await paper_library.ensure_events(session)
        stmt = (
            select(Competition)
            .join(PaperLibraryEvent, PaperLibraryEvent.competition_id == Competition.id)
            .order_by(PaperLibraryEvent.year.asc(), PaperLibraryEvent.sort_order.asc())
        )
    else:
        stmt = select(Competition).order_by(Competition.created_at.desc())
    if user.role != Role.ADMIN.value:
        stmt = stmt.where(Competition.state != CompetitionState.DRAFT.value)
    if state is not None:
        stmt = stmt.where(Competition.state == state.value)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Competition.title.like(like) | Competition.edition.like(like))
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [CompetitionOut.model_validate(c) for c in rows]


@router.post(
    "/auto-advance",
    response_model=list[dict[str, str]],
    summary="自动推进到期的赛事状态（FR-002）",
)
async def auto_advance_competitions(
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[dict[str, str]]:
    return await auto_advance_due(session)


@router.post("", response_model=CompetitionOut, status_code=201, summary="创建赛事（草稿）")
async def create_competition(
    payload: CompetitionCreate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> CompetitionOut:
    if payload.rule_profile_id is not None:
        profile = await session.get(RuleProfile, payload.rule_profile_id)
        if profile is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "规则档案不存在")

    comp = Competition(
        **payload.model_dump(),
        state=CompetitionState.DRAFT.value,
        created_by=admin.id,
    )
    session.add(comp)
    await session.flush()
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="Competition",
        object_id=comp.id,
        actor=admin,
        after={"title": comp.title, "state": comp.state},
    )
    return CompetitionOut.model_validate(comp)


@router.get("/{competition_id}", response_model=CompetitionOut, summary="赛事详情")
async def get_competition(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> CompetitionOut:
    comp = await _get_competition(session, competition_id)
    if comp.state == CompetitionState.DRAFT.value and user.role != Role.ADMIN.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "草稿赛事仅管理员可见")
    return CompetitionOut.model_validate(comp)


@router.patch("/{competition_id}", response_model=CompetitionOut, summary="编辑赛事")
async def update_competition(
    competition_id: str,
    payload: CompetitionUpdate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> CompetitionOut:
    comp = await _get_competition(session, competition_id)
    if comp.state == CompetitionState.ARCHIVED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "已归档赛事不可编辑")

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return CompetitionOut.model_validate(comp)

    if "rule_profile_id" in changes and changes["rule_profile_id"] is not None:
        profile = await session.get(RuleProfile, changes["rule_profile_id"])
        if profile is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "规则档案不存在")

    # 合并后的整体校验：部分更新也不能把时间顺序或人数范围改坏。
    try:
        min_size = changes.get("min_team_size", comp.min_team_size)
        max_size = changes.get("max_team_size", comp.max_team_size)
        validate_team_size_range(min_size, max_size)
        time_values = {field: getattr(comp, field) for field in COMPETITION_TIME_FIELDS}
        time_values.update(
            {field: changes[field] for field in COMPETITION_TIME_FIELDS if field in changes}
        )
        validate_competition_times(time_values)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    before = {k: getattr(comp, k) for k in changes}
    for k, v in changes.items():
        setattr(comp, k, v)

    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="Competition",
        object_id=comp.id,
        actor=admin,
        before=before,
        after=changes,
    )
    await session.flush()
    return CompetitionOut.model_validate(comp)


@router.delete("/{competition_id}", status_code=204, summary="删除草稿赛事")
async def delete_competition(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> None:
    comp = await _get_competition(session, competition_id)
    enr_count = (
        await session.execute(
            select(func.count()).select_from(Enrollment).where(Enrollment.competition_id == competition_id)
        )
    ).scalar_one()
    if enr_count > 0:
        raise HTTPException(status.HTTP_409_CONFLICT, "该赛事已有报名记录，不可删除")
    if comp.state != CompetitionState.DRAFT.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "只有草稿状态的赛事可以删除")

    await audit.record(
        session,
        action=AuditAction.DELETE,
        object_type="Competition",
        object_id=comp.id,
        actor=admin,
        before={"title": comp.title, "state": comp.state},
    )
    await session.delete(comp)
    await session.flush()


# ───────────────────── 生命周期 ─────────────────────
@router.post("/{competition_id}/transition", response_model=TransitionOut, summary="状态迁移（FR-002）")
async def transition(
    competition_id: str,
    payload: TransitionRequest,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> TransitionOut:
    comp = await _get_competition(session, competition_id)
    current = CompetitionState(comp.state)
    if comp.is_paused and payload.target is not CompetitionState.ARCHIVED:
        raise HTTPException(status.HTTP_409_CONFLICT, "赛事已暂停，请先恢复后再迁移状态")

    validate_transition(current, payload.target, payload.reason)

    comp.state = payload.target.value
    locked_count = 0
    if payload.target is CompetitionState.SUBMISSION_CLOSED:
        # 进入提交截止阶段时，把所有已提交作品锁定，防止后续再改动。
        subs = (
            await session.execute(
                select(Submission)
                .join(Enrollment, Submission.enrollment_id == Enrollment.id)
                .where(
                    Enrollment.competition_id == comp.id,
                    Submission.status == SubmissionStatus.SUBMITTED.value,
                )
            )
        ).scalars().all()
        for sub in subs:
            sub.status = SubmissionStatus.LOCKED.value
            locked_count += 1
    await audit.record(
        session,
        action=AuditAction.TRANSITION,
        object_type="Competition",
        object_id=comp.id,
        actor=admin,
        before={"state": current.value},
        after={"state": payload.target.value, "locked_submissions": locked_count},
        reason=payload.reason,
    )
    await session.flush()
    return TransitionOut(
        competition=CompetitionOut.model_validate(comp),
        previous_state=current,
        allowed_next=allowed_next_states(payload.target),
    )


@router.post("/{competition_id}/pause", response_model=CompetitionOut, summary="暂停赛事（FR-002）")
async def pause_competition(
    competition_id: str,
    payload: PauseBody,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> CompetitionOut:
    comp = await _get_competition(session, competition_id)
    if comp.state == CompetitionState.ARCHIVED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "已归档赛事不可暂停")
    if comp.state == CompetitionState.DRAFT.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "草稿赛事尚未发布，无需暂停")
    if comp.is_paused:
        raise HTTPException(status.HTTP_409_CONFLICT, "赛事已处于暂停状态")
    comp.is_paused = True
    comp.paused_at = datetime.now(UTC)
    comp.pause_reason = payload.reason.strip()
    await audit.record(
        session,
        action=AuditAction.PAUSE,
        object_type="Competition",
        object_id=comp.id,
        actor=admin,
        before={"is_paused": False},
        after={"is_paused": True, "state": comp.state},
        reason=comp.pause_reason,
    )
    await session.flush()
    return CompetitionOut.model_validate(comp)


@router.post("/{competition_id}/resume", response_model=CompetitionOut, summary="恢复已暂停赛事（FR-002）")
async def resume_competition(
    competition_id: str,
    payload: ResumeBody | None = None,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> CompetitionOut:
    comp = await _get_competition(session, competition_id)
    if not comp.is_paused:
        raise HTTPException(status.HTTP_409_CONFLICT, "赛事当前未暂停")
    comp.is_paused = False
    paused_at = comp.paused_at
    comp.paused_at = None
    comp.pause_reason = None
    await audit.record(
        session,
        action=AuditAction.RESUME,
        object_type="Competition",
        object_id=comp.id,
        actor=admin,
        before={"is_paused": True, "paused_at": paused_at},
        after={"is_paused": False, "state": comp.state},
        reason=payload.reason if payload else None,
    )
    await session.flush()
    return CompetitionOut.model_validate(comp)


# ───────────────────── 公告（FR-004）─────────────────────
@router.post(
    "/{competition_id}/announcements",
    response_model=AnnouncementOut,
    status_code=201,
    summary="发布公告",
)
async def create_announcement(
    competition_id: str,
    payload: AnnouncementCreate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> AnnouncementOut:
    comp = await _get_competition(session, competition_id)
    ann = Announcement(competition_id=competition_id, published_by=admin.id, **payload.model_dump())
    session.add(ann)
    await session.flush()
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="Announcement",
        object_id=ann.id,
        actor=admin,
        after={"title": ann.title},
    )
    recipients = (
        await session.execute(
            select(User).where(User.is_active.is_(True), User.role != Role.ADMIN.value)
        )
    ).scalars().all()
    recipient_ids = [u.id for u in recipients if _announcement_visible(ann, u)]
    await notify_users(
        session,
        recipient_ids=recipient_ids,
        competition_id=competition_id,
        title=f"新公告：{ann.title}",
        body=f"赛事：{comp.title}\n\n{ann.body}",
    )
    return AnnouncementOut.model_validate(ann)


@router.get(
    "/{competition_id}/announcements",
    response_model=list[AnnouncementOut],
    summary="公告列表",
)
async def list_announcements(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[AnnouncementOut]:
    await _get_competition(session, competition_id)
    stmt = (
        select(Announcement)
        .where(Announcement.competition_id == competition_id, Announcement.is_withdrawn.is_(False))
        .order_by(Announcement.created_at.desc())
    )
    rows = (await session.execute(stmt)).scalars().all()
    visible = [a for a in rows if _announcement_visible(a, user)]
    return [AnnouncementOut.model_validate(a) for a in visible]


@router.post(
    "/{competition_id}/announcements/{announcement_id}/withdraw",
    response_model=AnnouncementOut,
    summary="撤回公告",
)
async def withdraw_announcement(
    competition_id: str,
    announcement_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> AnnouncementOut:
    await _get_competition(session, competition_id)
    ann = (
        await session.execute(
            select(Announcement).where(
                Announcement.id == announcement_id,
                Announcement.competition_id == competition_id,
            )
        )
    ).scalar_one_or_none()
    if ann is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "公告不存在")

    before = {"is_withdrawn": ann.is_withdrawn}
    ann.is_withdrawn = True
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="Announcement",
        object_id=ann.id,
        actor=admin,
        before=before,
        after={"is_withdrawn": True},
    )
    await session.flush()
    return AnnouncementOut.model_validate(ann)


# ───────────────────── 题目 ─────────────────────
@router.post(
    "/{competition_id}/problems",
    response_model=ProblemOut,
    status_code=201,
    summary="新增题目",
)
async def create_problem(
    competition_id: str,
    payload: ProblemCreate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> ProblemOut:
    await _get_competition(session, competition_id)
    exists = (
        await session.execute(
            select(ProblemSet).where(
                ProblemSet.competition_id == competition_id, ProblemSet.code == payload.code
            )
        )
    ).scalar_one_or_none()
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, f"题目编号 {payload.code} 已存在")

    prob = ProblemSet(competition_id=competition_id, **payload.model_dump())
    session.add(prob)
    await session.flush()
    await session.refresh(prob, ["attachments"])
    return ProblemOut.model_validate(prob)


@router.get("/{competition_id}/problems", response_model=list[ProblemOut], summary="题目列表")
async def list_problems(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[ProblemOut]:
    comp = await _get_competition(session, competition_id)
    if user.role != Role.ADMIN.value and comp.state not in PROBLEM_VISIBLE_STATES:
        return []

    stmt = (
        select(ProblemSet)
        .where(ProblemSet.competition_id == competition_id)
        .options(selectinload(ProblemSet.attachments))
    )
    if user.role != Role.ADMIN.value:
        stmt = stmt.where(ProblemSet.is_published.is_(True))
    rows = (await session.execute(stmt.order_by(ProblemSet.code))).scalars().all()
    return [ProblemOut.model_validate(p) for p in rows]


@router.patch(
    "/{competition_id}/problems/{problem_id}",
    response_model=ProblemOut,
    summary="编辑题目",
)
async def update_problem(
    competition_id: str,
    problem_id: str,
    payload: ProblemUpdate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> ProblemOut:
    comp = await _get_competition(session, competition_id)
    _ensure_not_archived(comp)
    prob = await _get_problem(session, competition_id, problem_id)

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return ProblemOut.model_validate(prob)

    before = {k: getattr(prob, k) for k in changes}
    for k, v in changes.items():
        setattr(prob, k, v)

    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="ProblemSet",
        object_id=prob.id,
        actor=admin,
        before=before,
        after=changes,
    )
    await session.flush()
    return ProblemOut.model_validate(prob)


@router.delete(
    "/{competition_id}/problems/{problem_id}",
    status_code=204,
    summary="删除题目",
)
async def delete_problem(
    competition_id: str,
    problem_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> None:
    comp = await _get_competition(session, competition_id)
    _ensure_not_archived(comp)
    prob = await _get_problem(session, competition_id, problem_id)

    for att in prob.attachments:
        await _release_blob_ref(session, att.blob_id)

    await audit.record(
        session,
        action=AuditAction.DELETE,
        object_type="ProblemSet",
        object_id=prob.id,
        actor=admin,
        before={"competition_id": competition_id, "code": prob.code, "title": prob.title},
    )
    await session.delete(prob)
    await session.flush()


@router.post(
    "/{competition_id}/problems/{problem_id}/attachments",
    response_model=ProblemAttachmentOut,
    status_code=201,
    summary="上传赛题附件",
)
async def upload_problem_attachment(
    competition_id: str,
    problem_id: str,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> ProblemAttachmentOut:
    comp = await _get_competition(session, competition_id)
    _ensure_not_archived(comp)
    prob = await _get_problem(session, competition_id, problem_id)

    name = file.filename or "unnamed"
    ext = Path(name).suffix.lower()
    if ext not in settings.allowed_extensions:
        raise HTTPException(
            status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            f"不支持的文件类型 {ext}，允许：{', '.join(sorted(settings.allowed_extensions))}",
        )

    storage = get_storage()
    storage_key = f"{uuid.uuid4().hex}{ext}"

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
        storage.delete(storage_key)

    att = ProblemAttachment(
        problem_id=prob.id,
        blob_id=blob.id,
        display_name=name,
        file_size=size,
        mime_type=file.content_type,
        uploaded_by=admin.id,
    )
    session.add(att)
    await session.flush()

    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="ProblemAttachment",
        object_id=att.id,
        actor=admin,
        after={"problem_id": prob.id, "display_name": name, "file_size": size, "md5": md5},
    )
    return ProblemAttachmentOut.model_validate(att)


@router.delete(
    "/{competition_id}/problems/{problem_id}/attachments/{attachment_id}",
    status_code=204,
    summary="删除赛题附件",
)
async def delete_problem_attachment(
    competition_id: str,
    problem_id: str,
    attachment_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> None:
    comp = await _get_competition(session, competition_id)
    _ensure_not_archived(comp)
    await _get_problem(session, competition_id, problem_id)

    att = (
        await session.execute(
            select(ProblemAttachment).where(
                ProblemAttachment.id == attachment_id,
                ProblemAttachment.problem_id == problem_id,
            )
        )
    ).scalar_one_or_none()
    if att is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "附件不存在")

    await _release_blob_ref(session, att.blob_id)
    await audit.record(
        session,
        action=AuditAction.DELETE,
        object_type="ProblemAttachment",
        object_id=att.id,
        actor=admin,
        before={"problem_id": problem_id, "display_name": att.display_name},
    )
    await session.delete(att)
    await session.flush()


@router.get(
    "/{competition_id}/problems/{problem_id}/attachments/{attachment_id}/download",
    summary="下载赛题附件",
)
async def download_problem_attachment(
    competition_id: str,
    problem_id: str,
    attachment_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> FileResponse:
    comp = await _get_competition(session, competition_id)
    prob = await _get_problem(session, competition_id, problem_id)

    if user.role != Role.ADMIN.value:
        if comp.state not in PROBLEM_VISIBLE_STATES or not prob.is_published:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "当前无权下载该赛题附件")

    att = (
        await session.execute(
            select(ProblemAttachment).where(
                ProblemAttachment.id == attachment_id,
                ProblemAttachment.problem_id == problem_id,
            )
        )
    ).scalar_one_or_none()
    if att is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "附件不存在")

    blob = await session.get(BlobObject, att.blob_id)
    if blob is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件对象不存在")

    file_path = get_storage().path_of(blob.storage_key)
    if not file_path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件不存在于存储中")

    return FileResponse(
        path=file_path,
        filename=att.display_name,
        media_type=att.mime_type or blob.mime_type or "application/octet-stream",
    )


# ───────────────────── 提交列表（管理员）─────────────────────
@router.get(
    "/{competition_id}/submissions",
    response_model=list[AdminSubmissionItem],
    summary="赛事全部作品提交列表（管理员）",
)
async def list_competition_submissions(
    competition_id: str,
    submission_status: SubmissionStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=100),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[AdminSubmissionItem]:
    await _get_competition(session, competition_id)
    stmt = (
        select(Submission, Enrollment, Team)
        .join(Enrollment, Submission.enrollment_id == Enrollment.id)
        .join(Team, Enrollment.team_id == Team.id)
        .where(Enrollment.competition_id == competition_id)
        .options(selectinload(Submission.versions))
        .order_by(Submission.submitted_at.desc(), Submission.created_at.desc())
    )
    if submission_status is not None:
        stmt = stmt.where(Submission.status == submission_status.value)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Team.name.like(like) | Team.school.like(like))
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).all()
    return [
        AdminSubmissionItem(
            id=sub.id,
            enrollment_id=enr.id,
            team_id=team.id,
            team_name=team.name,
            team_school=team.school,
            status=sub.status,
            school_review_status=sub.school_review_status,
            school_review_comment=sub.school_review_comment,
            version_count=len(sub.versions),
            submitted_at=sub.submitted_at,
        )
        for sub, enr, team in rows
    ]


# ───────────────────── 已提交论文（教师 / 评审专家 / 管理员查看）─────────────────────
_staff = require_roles(Role.TEACHER, Role.JUDGE, Role.ADMIN)


def _paper_code(submission_id: str) -> str:
    """匿名作品编号：仅由提交 ID 派生，不含队伍、学校或文件名信息。"""
    return f"PAPER-{submission_id[:8].upper()}"


@router.get(
    "/{competition_id}/submitted-papers",
    response_model=list[SubmittedPaperOut],
    summary="本赛事已提交论文列表（教师/评审专家/管理员）",
)
async def list_submitted_papers(
    competition_id: str,
    include_pending: bool = Query(
        default=False,
        description="教师端同时显示待学校审核 / 已通过待正式提交的作品（学生已送审）",
    ),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(_staff),
) -> list[SubmittedPaperOut]:
    """列出该赛事下学生队伍提交的论文。

    - 教师：返回队伍名、学校、文件名与正文预览，可下载核验；传 include_pending=true
      时同时返回「已送学校审核 / 校审通过待正式提交」的作品，方便教师先看到并审核；
    - 管理员：返回已正式提交论文（队伍、学校、文件名与正文预览）；
    - 评审专家：只返回**已正式提交且通过教师端学校审核**的匿名论文（双盲，不含
      队伍身份与原始文件名）；未通过校审的作品不会出现在专家端。
    """
    comp = await _get_competition(session, competition_id)
    is_judge = user.role == Role.JUDGE.value
    is_teacher = user.role == Role.TEACHER.value
    conditions = [Enrollment.competition_id == competition_id]
    if is_teacher and include_pending:
        conditions.append(
            or_(
                Submission.status.in_(
                    (SubmissionStatus.SUBMITTED.value, SubmissionStatus.LOCKED.value)
                ),
                and_(
                    Submission.status == SubmissionStatus.DRAFT.value,
                    Submission.school_review_status.in_(
                        (
                            SchoolReviewStatus.PENDING.value,
                            SchoolReviewStatus.APPROVED.value,
                            SchoolReviewStatus.REJECTED.value,
                        )
                    ),
                ),
            )
        )
    else:
        conditions.append(
            Submission.status.in_(
                (SubmissionStatus.SUBMITTED.value, SubmissionStatus.LOCKED.value)
            )
        )
    stmt = (
        select(Submission, Enrollment, Team, SubmissionVersion, BlobObject)
        .join(Enrollment, Submission.enrollment_id == Enrollment.id)
        .join(Team, Enrollment.team_id == Team.id)
        .outerjoin(SubmissionVersion, Submission.current_version_id == SubmissionVersion.id)
        .outerjoin(BlobObject, SubmissionVersion.blob_id == BlobObject.id)
        .where(*conditions)
        .order_by(Submission.submitted_at.desc(), Submission.created_at.desc())
    )
    rows = (await session.execute(stmt)).all()
    if is_judge:
        # 必须先过教师端学校审核：未通过校审（或校审通过的不是当前版本）不向专家端展示
        rows = [row for row in rows if expert_visibility_block(comp, row[0]) is None]

    task_map: dict[str, ReviewTask] = {}
    if is_judge and rows:
        submission_ids = [sub.id for sub, _, _, _, _ in rows]
        tasks = (
            await session.execute(
                select(ReviewTask).where(
                    ReviewTask.reviewer_id == user.id,
                    ReviewTask.submission_id.in_(submission_ids),
                )
            )
        ).scalars().all()
        task_map = {t.submission_id: t for t in tasks}

    items: list[SubmittedPaperOut] = []
    for sub, _enr, team, version, blob in rows:
        if is_judge:
            task = task_map.get(sub.id)
            can_review = False
            block_reason: str | None = None
            if task is not None:
                if task.status == "SUBMITTED":
                    block_reason = "您已提交该论文评分"
                elif task.status == "REPLACED":
                    block_reason = "该评审任务已被替换"
                else:
                    can_review = True
            else:
                if not user.can_review:
                    block_reason = "账号已停用，不能接收评审任务"
                elif user.school and team.school and user.school == team.school:
                    block_reason = "回避冲突：不能评审本校队伍"
                else:
                    can_review = True
            items.append(
                SubmittedPaperOut(
                    submission_id=sub.id,
                    paper_code=_paper_code(sub.id),
                    version_id=version.id if version else None,
                    version_no=version.version_no if version else None,
                    file_name=None,
                    file_size=blob.size_bytes if blob else None,
                    parse_status=version.parse_status if version else None,
                    submitted_at=sub.submitted_at,
                    status=SubmissionStatus(sub.status),
                    school_review_status=SchoolReviewStatus(sub.school_review_status),
                    team_name=None,
                    team_school=None,
                    content_preview=None,
                    my_task_id=task.id if task else None,
                    my_task_status=task.status if task else None,
                    material_ref=task.material_ref if task else None,
                    can_review=can_review,
                    block_reason=block_reason,
                )
            )
        else:
            preview = None
            if version and version.parsed_text:
                preview = version.parsed_text[:1500]
            items.append(
                SubmittedPaperOut(
                    submission_id=sub.id,
                    paper_code=_paper_code(sub.id),
                    version_id=version.id if version else None,
                    version_no=version.version_no if version else None,
                    file_name=blob.original_name if blob else None,
                    file_size=blob.size_bytes if blob else None,
                    parse_status=version.parse_status if version else None,
                    submitted_at=sub.submitted_at,
                    status=SubmissionStatus(sub.status),
                    school_review_status=SchoolReviewStatus(sub.school_review_status),
                    team_name=team.name,
                    team_school=team.school,
                    content_preview=preview,
                    can_review=False,
                    block_reason=None,
                )
            )
    return items


@router.get(
    "/{competition_id}/submitted-papers/{submission_id}/download",
    summary="下载本赛事已提交论文（教师/管理员）",
)
async def download_submitted_paper(
    competition_id: str,
    submission_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_roles(Role.TEACHER, Role.ADMIN)),
) -> FileResponse:
    await _get_competition(session, competition_id)
    sub = await session.get(Submission, submission_id)
    if sub is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "提交记录不存在")
    in_school_review = (
        sub.status == SubmissionStatus.DRAFT.value
        and sub.school_review_status
        in (
            SchoolReviewStatus.PENDING.value,
            SchoolReviewStatus.APPROVED.value,
            SchoolReviewStatus.REJECTED.value,
        )
    )
    if sub.status not in (
        SubmissionStatus.SUBMITTED.value,
        SubmissionStatus.LOCKED.value,
    ) and not in_school_review:
        raise HTTPException(status.HTTP_409_CONFLICT, "该论文尚未提交或送学校审核")
    enr = await session.get(Enrollment, sub.enrollment_id)
    if enr is None or enr.competition_id != competition_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "该作品不属于当前赛事")
    if not sub.current_version_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "当前提交暂无文件")
    version = await session.get(SubmissionVersion, sub.current_version_id)
    blob = await session.get(BlobObject, version.blob_id) if version else None
    if version is None or blob is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "提交文件不存在")
    file_path = get_storage().path_of(blob.storage_key)
    if not file_path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "文件不存在于存储中")
    return FileResponse(
        path=file_path,
        filename=blob.original_name or f"{_paper_code(sub.id)}.bin",
        media_type=blob.mime_type or "application/octet-stream",
    )
