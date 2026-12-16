"""路由：OCR 任务队列（FR-009）。

上传版本时若解析结果为 OCR_REQUIRED/FAILED，自动入队；管理员可查看队列，
提交外部 OCR 结果回填正文，或标记失败后重试。回填成功后版本 parse_status
变为 PARSED，AI 预评级与人工核对会直接复用该正文。
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import AuditAction, OcrStatus, ParseStatus, Role
from app.core.deps import require_roles
from app.db.session import get_session
from app.models import OcrTask, SubmissionVersion, User
from app.services import audit
from app.services.document_parse import MAX_PARSED_CHARS
from app.services.job_handlers import OCR_EXTRACT
from app.services.jobs import enqueue

router = APIRouter(tags=["OCR 队列"])

_admin = require_roles(Role.ADMIN)
_reader = require_roles(Role.ADMIN, Role.TEACHER)


class OcrTaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    version_id: str
    competition_id: str
    submission_id: str
    status: str
    reason: str | None
    error_message: str | None
    extracted_chars: int = 0
    file_name: str | None = None
    version_no: int | None = None
    engine: str | None = None
    handled_by: str | None
    handled_at: datetime | None
    created_at: datetime
    updated_at: datetime


class OcrCompleteIn(BaseModel):
    text: str = Field(min_length=10, max_length=500_000)


class OcrFailIn(BaseModel):
    error: str = Field(min_length=2, max_length=500)


async def _to_out(session: AsyncSession, task: OcrTask) -> OcrTaskOut:
    version = await session.get(SubmissionVersion, task.version_id)
    blob = None
    if version is not None:
        from app.models import BlobObject

        blob = await session.get(BlobObject, version.blob_id)
    return OcrTaskOut(
        id=task.id,
        version_id=task.version_id,
        competition_id=task.competition_id,
        submission_id=task.submission_id,
        status=task.status,
        reason=task.reason,
        error_message=task.error_message,
        extracted_chars=len(task.extracted_text or ""),
        file_name=blob.original_name if blob is not None else None,
        version_no=version.version_no if version is not None else None,
        engine=task.engine,
        handled_by=task.handled_by,
        handled_at=task.handled_at,
        created_at=task.created_at,
        updated_at=task.updated_at,
    )


@router.get("/ocr-tasks", response_model=list[OcrTaskOut], summary="OCR 任务队列（管理员/教师）")
async def list_ocr_tasks(
    competition_id: str | None = Query(default=None),
    status_filter: OcrStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    _user: User = Depends(_reader),
) -> list[OcrTaskOut]:
    stmt = select(OcrTask).order_by(OcrTask.created_at.desc())
    if competition_id:
        stmt = stmt.where(OcrTask.competition_id == competition_id)
    if status_filter is not None:
        stmt = stmt.where(OcrTask.status == status_filter.value)
    stmt = stmt.offset(offset).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [await _to_out(session, row) for row in rows]


@router.get("/ocr-tasks/{task_id}", response_model=OcrTaskOut, summary="OCR 任务详情")
async def get_ocr_task(
    task_id: str,
    session: AsyncSession = Depends(get_session),
    _user: User = Depends(_reader),
) -> OcrTaskOut:
    task = await session.get(OcrTask, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OCR 任务不存在")
    return await _to_out(session, task)


@router.post(
    "/ocr-tasks/{task_id}/complete",
    response_model=OcrTaskOut,
    summary="回填 OCR 提取文本（管理员）",
)
async def complete_ocr_task(
    task_id: str,
    payload: OcrCompleteIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> OcrTaskOut:
    task = await session.get(OcrTask, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OCR 任务不存在")
    if task.status != OcrStatus.PENDING.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "只有待处理 OCR 任务可以回填结果")
    version = await session.get(SubmissionVersion, task.version_id)
    if version is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "关联版本不存在")

    text = payload.text.strip()
    if len(text) < 10:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "OCR 文本至少 10 个字")

    task.status = OcrStatus.COMPLETED.value
    task.extracted_text = text[:MAX_PARSED_CHARS]
    task.error_message = None
    task.handled_by = admin.id
    task.handled_at = datetime.now(UTC)
    version.parsed_text = text[:MAX_PARSED_CHARS]
    version.parse_status = ParseStatus.PARSED.value
    version.parse_method = "ocr"
    task.engine = "manual"

    await audit.record(
        session,
        action=AuditAction.OCR,
        object_type="OcrTask",
        object_id=task.id,
        actor=admin,
        before={"status": OcrStatus.PENDING.value},
        after={"status": task.status, "chars": len(version.parsed_text)},
        reason="回填 OCR 提取文本",
    )
    await session.flush()
    return await _to_out(session, task)


@router.post(
    "/ocr-tasks/{task_id}/fail",
    response_model=OcrTaskOut,
    summary="标记 OCR 失败（管理员）",
)
async def fail_ocr_task(
    task_id: str,
    payload: OcrFailIn,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> OcrTaskOut:
    task = await session.get(OcrTask, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OCR 任务不存在")
    if task.status != OcrStatus.PENDING.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "只有待处理 OCR 任务可以标记失败")

    task.status = OcrStatus.FAILED.value
    task.error_message = payload.error.strip()
    task.handled_by = admin.id
    task.handled_at = datetime.now(UTC)

    await audit.record(
        session,
        action=AuditAction.OCR,
        object_type="OcrTask",
        object_id=task.id,
        actor=admin,
        before={"status": OcrStatus.PENDING.value},
        after={"status": task.status, "error": task.error_message},
        reason="标记 OCR 失败",
    )
    await session.flush()
    return await _to_out(session, task)


@router.post(
    "/ocr-tasks/{task_id}/retry",
    response_model=OcrTaskOut,
    summary="OCR 失败任务重试入队（管理员）",
)
async def retry_ocr_task(
    task_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> OcrTaskOut:
    task = await session.get(OcrTask, task_id)
    if task is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OCR 任务不存在")
    if task.status != OcrStatus.FAILED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "只有失败的 OCR 任务可以重试")

    task.status = OcrStatus.PENDING.value
    task.error_message = None
    task.handled_by = None
    task.handled_at = None
    version = await session.get(SubmissionVersion, task.version_id)
    if version is not None:
        version.parse_status = ParseStatus.OCR_REQUIRED.value

    await audit.record(
        session,
        action=AuditAction.OCR,
        object_type="OcrTask",
        object_id=task.id,
        actor=admin,
        before={"status": OcrStatus.FAILED.value},
        after={"status": task.status},
        reason="OCR 任务重新入队",
    )
    await session.flush()
    await enqueue(session, OCR_EXTRACT, {"ocr_task_id": task.id})
    await session.flush()
    return await _to_out(session, task)
