"""路由：持久化后台任务队列管理与手动执行（运维/管理员）。"""

from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import AuditAction, JobStatus, Role
from app.core.deps import require_roles
from app.db.session import get_session
from app.models import BackgroundJob, User
from app.services import audit, jobs
from app.services.job_handlers import register_builtin_handlers

router = APIRouter(tags=["后台任务"])

_admin = require_roles(Role.ADMIN)

register_builtin_handlers()


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str
    status: str
    priority: int
    attempts: int
    max_attempts: int
    run_after: datetime
    locked_by: str | None
    locked_at: datetime | None
    last_error: str | None
    payload: dict[str, object] = {}
    result: dict[str, object] = {}
    created_at: datetime
    updated_at: datetime


class JobRetryIn(BaseModel):
    note: str | None = Field(default=None, max_length=500)


def _to_out(job: BackgroundJob) -> JobOut:
    def _parse(raw: str | None) -> dict[str, object]:
        try:
            data = json.loads(raw or "{}")
        except json.JSONDecodeError:
            return {}
        return data if isinstance(data, dict) else {}

    return JobOut(
        id=job.id,
        kind=job.kind,
        status=job.status,
        priority=job.priority,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        run_after=job.run_after,
        locked_by=job.locked_by,
        locked_at=job.locked_at,
        last_error=job.last_error,
        payload=_parse(job.payload_json),
        result=_parse(job.result_json),
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


@router.get("/jobs", response_model=list[JobOut], summary="后台任务列表（管理员）")
async def list_jobs(
    status_filter: JobStatus | None = Query(default=None, alias="status"),
    kind: str | None = Query(default=None, max_length=60),
    limit: int | None = Query(default=None, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[JobOut]:
    stmt = select(BackgroundJob).order_by(BackgroundJob.created_at.desc())
    if status_filter is not None:
        stmt = stmt.where(BackgroundJob.status == status_filter.value)
    if kind:
        stmt = stmt.where(BackgroundJob.kind == kind)
    if offset:
        stmt = stmt.offset(offset)
    if limit is not None:
        stmt = stmt.limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_out(r) for r in rows]


@router.post("/jobs/run-once", summary="立即执行待处理任务（管理员/开发运维）")
async def run_jobs_now(
    max_jobs: int = Query(default=1, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> dict[str, object]:
    processed: list[dict[str, object]] = []
    worker_id = f"api-{admin.id[:8]}"
    for _ in range(max_jobs):
        job = await jobs.run_one(session, worker_id=worker_id)
        if job is None:
            break
        processed.append(
            {
                "id": job.id,
                "kind": job.kind,
                "status": job.status,
                "attempts": job.attempts,
                "last_error": job.last_error,
            }
        )
    return {"processed": len(processed), "jobs": processed}


@router.post("/jobs/{job_id}/retry", response_model=JobOut, summary="重试失败的后台任务（管理员）")
async def retry_background_job(
    job_id: str,
    payload: JobRetryIn | None = None,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> JobOut:
    job = await session.get(BackgroundJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "后台任务不存在")
    try:
        await jobs.retry_job(session, job)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="BackgroundJob",
        object_id=job.id,
        actor=admin,
        before={"status": JobStatus.FAILED.value},
        after={"status": job.status, "attempts": job.attempts},
        reason=payload.note if payload and payload.note else "手动重试后台任务",
    )
    await session.flush()
    return _to_out(job)
