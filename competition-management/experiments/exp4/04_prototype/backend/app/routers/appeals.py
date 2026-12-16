"""路由：成绩申诉的提交与处理（FR-022、FR-023）。

参赛方（队长/指导教师）在成绩发布或申诉期提交申诉，管理员指派并处理。
本模块只负责申诉状态与处理意见的留痕，不修改 CompetitionResult（成绩调整属后续版本）。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import (
    AppealStatus,
    AuditAction,
    CompetitionState,
    ResultStatus,
    Role,
    TeamMemberRole,
)
from app.core.deps import get_current_user, require_roles
from app.db.session import get_session
from app.models import (
    Appeal,
    AppealAttachment,
    BlobObject,
    Competition,
    CompetitionResult,
    Team,
    TeamMember,
    User,
)
from app.services import audit
from app.services.notify import notify_users
from app.services.storage import get_storage
from app.services.upload_policy import validate_content_type

router = APIRouter(tags=["申诉"])

_admin = require_roles(Role.ADMIN)
# 学生账号（CAPTAIN/MEMBER）是否为本队队长由 TeamMember 角色判定；教师按 ADVISOR 判定
_submitter = require_roles(Role.CAPTAIN, Role.MEMBER, Role.TEACHER)


# ───────────────────── 本地 schema（不污染 schemas/__init__.py）─────────────────────
class AppealCreate(BaseModel):
    competition_id: str
    team_id: str
    reason: str = Field(min_length=10)


class AssignBody(BaseModel):
    handler_id: str


class DecisionBody(BaseModel):
    decision: Literal["ACCEPTED", "REJECTED", "WITHDRAWN"]
    resolution: str = Field(min_length=5)


class AppealOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    appeal_no: str
    competition_id: str
    team_id: str
    submitted_by: str | None
    reason: str
    status: str
    resolution: str | None
    decision: str | None
    handled_by: str | None
    handled_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AppealAttachmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    appeal_id: str
    blob_id: str
    display_name: str
    file_size: int
    mime_type: str | None
    uploaded_by: str | None
    created_at: datetime


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


async def _ensure_can_read(
    session: AsyncSession, appeal: Appeal, user: User
) -> None:
    """管理员/评审/教师宽松可读；其余仅提交人或本队成员可读。"""
    if user.role in (Role.ADMIN.value, Role.JUDGE.value, Role.TEACHER.value):
        return
    if user.id == appeal.submitted_by:
        return
    membership = (
        await session.execute(
            select(TeamMember).where(
                TeamMember.team_id == appeal.team_id,
                TeamMember.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权查看该申诉")


# ───────────────────── 辅助 ─────────────────────
async def _my_team_ids(session: AsyncSession, user_id: str) -> set[str]:
    """当前用户作为成员（任意队内角色）所在的队伍集合。"""
    rows = (
        await session.execute(select(TeamMember).where(TeamMember.user_id == user_id))
    ).scalars().all()
    return {m.team_id for m in rows}


# ───────────────────── 提交与查询 ─────────────────────
@router.post("/appeals", response_model=AppealOut, summary="提交成绩申诉（FR-022）")
async def submit_appeal(
    payload: AppealCreate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(_submitter),
) -> AppealOut:
    comp = await session.get(Competition, payload.competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    if comp.state not in (CompetitionState.RESULT_PUBLISHED.value, CompetitionState.APPEAL.value):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前不在申诉受理期")
    now = datetime.now(UTC)
    if comp.appeal_opens_at is not None and now < _aware(comp.appeal_opens_at):
        raise HTTPException(status.HTTP_409_CONFLICT, "申诉尚未开放，请等待申诉期开始")
    if comp.appeal_closes_at is not None and now > _aware(comp.appeal_closes_at):
        raise HTTPException(status.HTTP_409_CONFLICT, "已过申诉截止时间，不再受理")

    team = await session.get(Team, payload.team_id)
    if team is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "队伍不存在")
    if team.competition_id != payload.competition_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "队伍不属于该赛事")

    # 队长必须是该队 CAPTAIN（不区分学生账号的 CAPTAIN/MEMBER 全局角色）；教师必须是该队 ADVISOR
    expected_role = (
        TeamMemberRole.ADVISOR if user.role == Role.TEACHER.value else TeamMemberRole.CAPTAIN
    )
    membership = (
        await session.execute(
            select(TeamMember).where(
                TeamMember.team_id == payload.team_id,
                TeamMember.user_id == user.id,
            )
        )
    ).scalar_one_or_none()
    if membership is None or membership.role_in_team != expected_role.value:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "无权为该队伍提交申诉")

    # 同一队伍+赛事已有处理中的申诉则拒绝重复提交
    existing = (
        await session.execute(
            select(Appeal).where(
                Appeal.competition_id == payload.competition_id,
                Appeal.team_id == payload.team_id,
                Appeal.status.in_([AppealStatus.OPEN.value, AppealStatus.ASSIGNED.value]),
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "该队伍已有处理中的申诉")

    appeal = Appeal(
        competition_id=payload.competition_id,
        team_id=payload.team_id,
        submitted_by=user.id,
        reason=payload.reason,
        status=AppealStatus.OPEN.value,
    )
    session.add(appeal)
    await session.flush()

    await audit.record(
        session,
        action=AuditAction.APPEAL,
        object_type="Appeal",
        object_id=appeal.id,
        actor=user,
        after={"status": appeal.status, "team_id": appeal.team_id},
    )
    await session.flush()
    return AppealOut.model_validate(appeal)


@router.get("/appeals/mine", response_model=list[AppealOut], summary="我的申诉（FR-022）")
async def list_my_appeals(
    status_filter: AppealStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=100),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[AppealOut]:
    team_ids = await _my_team_ids(session, user.id)
    stmt = select(Appeal).where(
        or_(Appeal.submitted_by == user.id, Appeal.team_id.in_(team_ids))
    )
    if status_filter is not None:
        stmt = stmt.where(Appeal.status == status_filter.value)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Appeal.appeal_no.like(like) | Appeal.reason.like(like))
    stmt = stmt.order_by(Appeal.created_at.desc())
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [AppealOut.model_validate(a) for a in rows]


@router.get(
    "/competitions/{competition_id}/appeals",
    response_model=list[AppealOut],
    summary="赛事申诉列表（管理员，FR-023）",
)
async def list_competition_appeals(
    competition_id: str,
    status_filter: AppealStatus | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None, max_length=100),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[AppealOut]:
    stmt = (
        select(Appeal)
        .where(Appeal.competition_id == competition_id)
        .order_by(Appeal.created_at.desc())
    )
    if status_filter is not None:
        stmt = stmt.where(Appeal.status == status_filter.value)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(Appeal.appeal_no.like(like) | Appeal.reason.like(like))
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [AppealOut.model_validate(a) for a in rows]


# ───────────────────── 处理 ─────────────────────
@router.post(
    "/appeals/{appeal_id}/assign",
    response_model=AppealOut,
    summary="指派申诉处理人（FR-023）",
)
async def assign_appeal(
    appeal_id: str,
    payload: AssignBody,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> AppealOut:
    appeal = await session.get(Appeal, appeal_id)
    if appeal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "申诉不存在")
    if appeal.status != AppealStatus.OPEN.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "只有 OPEN 状态的申诉可以指派")

    handler = await session.get(User, payload.handler_id)
    if handler is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "处理人不存在")

    before = {"status": appeal.status, "handled_by": appeal.handled_by}
    appeal.status = AppealStatus.ASSIGNED.value
    appeal.handled_by = payload.handler_id

    await audit.record(
        session,
        action=AuditAction.APPEAL,
        object_type="Appeal",
        object_id=appeal.id,
        actor=admin,
        before=before,
        after={"status": appeal.status, "handled_by": appeal.handled_by},
    )
    await notify_users(
        session,
        recipient_ids=[handler.id],
        competition_id=appeal.competition_id,
        title=f"新的申诉处理任务：{appeal.appeal_no}",
        body=f"请前往「申诉复核」工作台处理申诉 {appeal.appeal_no}。",
    )
    await session.flush()
    return AppealOut.model_validate(appeal)


@router.post(
    "/appeals/{appeal_id}/decide",
    response_model=AppealOut,
    summary="裁决申诉（FR-023）",
)
async def decide_appeal(
    appeal_id: str,
    payload: DecisionBody,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> AppealOut:
    appeal = await session.get(Appeal, appeal_id)
    if appeal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "申诉不存在")
    if appeal.status not in (
        AppealStatus.OPEN.value,
        AppealStatus.ASSIGNED.value,
    ):
        raise HTTPException(status.HTTP_409_CONFLICT, "当前申诉状态不可裁决")
    if user.role != Role.ADMIN.value and appeal.handled_by != user.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "只有管理员或指定处理人可以裁决")

    before = {
        "status": appeal.status,
        "decision": appeal.decision,
        "resolution": appeal.resolution,
    }
    appeal.status = payload.decision
    appeal.decision = payload.decision
    appeal.resolution = payload.resolution
    if not appeal.handled_by:
        appeal.handled_by = user.id
    appeal.handled_at = datetime.now(UTC)

    withdrawn_result_id: str | None = None
    if payload.decision == "ACCEPTED":
        published_result = (
            await session.execute(
                select(CompetitionResult).where(
                    CompetitionResult.competition_id == appeal.competition_id,
                    CompetitionResult.team_id == appeal.team_id,
                    CompetitionResult.status == ResultStatus.PUBLISHED.value,
                )
            )
        ).scalar_one_or_none()
        if published_result is not None:
            published_result.status = ResultStatus.WITHDRAWN.value
            withdrawn_result_id = published_result.id

    await audit.record(
        session,
        action=AuditAction.APPEAL,
        object_type="Appeal",
        object_id=appeal.id,
        actor=user,
        before=before,
        after={
            "status": appeal.status,
            "decision": appeal.decision,
            "resolution": appeal.resolution,
            "withdrawn_result_id": withdrawn_result_id,
        },
    )
    member_ids = (
        await session.execute(
            select(TeamMember.user_id).where(TeamMember.team_id == appeal.team_id)
        )
    ).scalars().all()
    await notify_users(
        session,
        recipient_ids=member_ids,
        competition_id=appeal.competition_id,
        title=f"申诉裁决结果：{appeal.appeal_no}",
        body=(
            f"申诉状态：{appeal.status}。处理意见：{appeal.resolution}"
            + ("。原成绩已撤下，管理员将在复核后重新发布成绩。" if withdrawn_result_id else "")
        ),
    )
    await session.flush()
    return AppealOut.model_validate(appeal)


@router.post(
    "/appeals/{appeal_id}/attachments",
    response_model=AppealAttachmentOut,
    status_code=201,
    summary="上传申诉证据附件（FR-022）",
)
async def upload_appeal_attachment(
    appeal_id: str,
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> AppealAttachmentOut:
    appeal = await session.get(Appeal, appeal_id)
    if appeal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "申诉不存在")
    if user.role != Role.ADMIN.value:
        if user.id != appeal.submitted_by:
            membership = (
                await session.execute(
                    select(TeamMember).where(
                        TeamMember.team_id == appeal.team_id,
                        TeamMember.user_id == user.id,
                    )
                )
            ).scalar_one_or_none()
            if membership is None:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "无权为该申诉上传附件")
    if appeal.status in (AppealStatus.CLOSED.value, AppealStatus.WITHDRAWN.value):
        raise HTTPException(status.HTTP_409_CONFLICT, "申诉已关闭或撤回，不能继续上传附件")

    name = file.filename or "attachment"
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

    attachment = AppealAttachment(
        appeal_id=appeal.id,
        blob_id=blob.id,
        display_name=name,
        file_size=size,
        mime_type=file.content_type,
        uploaded_by=user.id,
    )
    session.add(attachment)
    await session.flush()
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="AppealAttachment",
        object_id=attachment.id,
        actor=user,
        after={"appeal_id": appeal.id, "name": name, "size": size, "md5": md5},
    )
    return AppealAttachmentOut.model_validate(attachment)


@router.get(
    "/appeals/{appeal_id}/attachments",
    response_model=list[AppealAttachmentOut],
    summary="申诉附件列表（FR-022）",
)
async def list_appeal_attachments(
    appeal_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[AppealAttachmentOut]:
    appeal = await session.get(Appeal, appeal_id)
    if appeal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "申诉不存在")
    await _ensure_can_read(session, appeal, user)
    rows = (
        await session.execute(
            select(AppealAttachment)
            .where(AppealAttachment.appeal_id == appeal_id)
            .order_by(AppealAttachment.created_at)
        )
    ).scalars().all()
    return [AppealAttachmentOut.model_validate(r) for r in rows]


@router.get(
    "/appeals/{appeal_id}/attachments/{attachment_id}/download",
    summary="下载申诉附件（FR-022）",
)
async def download_appeal_attachment(
    appeal_id: str,
    attachment_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> FileResponse:
    appeal = await session.get(Appeal, appeal_id)
    if appeal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "申诉不存在")
    await _ensure_can_read(session, appeal, user)
    attachment = await session.get(AppealAttachment, attachment_id)
    if attachment is None or attachment.appeal_id != appeal_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "附件不存在")
    blob = await session.get(BlobObject, attachment.blob_id)
    if blob is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "附件文件对象不存在")
    path = get_storage().path_of(blob.storage_key)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "附件文件不存在于存储中")
    return FileResponse(
        path=path,
        filename=attachment.display_name,
        media_type=attachment.mime_type or "application/octet-stream",
    )


# 注意：/appeals/mine 必须在 /appeals/{appeal_id} 之前声明，避免被当作 appeal_id 匹配。
@router.get("/appeals/{appeal_id}", response_model=AppealOut, summary="申诉详情（FR-022）")
async def get_appeal(
    appeal_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> AppealOut:
    appeal = await session.get(Appeal, appeal_id)
    if appeal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "申诉不存在")
    await _ensure_can_read(session, appeal, user)
    return AppealOut.model_validate(appeal)
