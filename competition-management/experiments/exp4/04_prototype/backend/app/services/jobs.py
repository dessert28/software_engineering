"""持久化后台任务队列（DB 队列，支持多 worker 原子抢占、重试退避与失败记录）。

不依赖 Redis/Celery：任务存在 background_jobs 表，worker 用条件 UPDATE 原子抢占，
适合单机/多进程部署；后续要切 Celery 只需替换 enqueue/run_one 实现。
"""

from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import JobStatus
from app.models import BackgroundJob

logger = logging.getLogger("mmcm.jobs")

JobHandler = Callable[[AsyncSession, dict[str, Any], BackgroundJob], Awaitable[dict[str, Any] | None]]
FailureHandler = Callable[[AsyncSession, dict[str, Any], str], Awaitable[None]]

_HANDLERS: dict[str, JobHandler] = {}
_FAILURE_HANDLERS: dict[str, FailureHandler] = {}


def register_handler(kind: str, fn: JobHandler) -> None:
    _HANDLERS[kind] = fn


def register_failure_handler(kind: str, fn: FailureHandler) -> None:
    _FAILURE_HANDLERS[kind] = fn


def parse_payload(job: BackgroundJob) -> dict[str, Any]:
    try:
        data = json.loads(job.payload_json or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


async def enqueue(
    session: AsyncSession,
    kind: str,
    payload: dict[str, Any] | None = None,
    *,
    priority: int = 0,
    max_attempts: int = 3,
    run_after: datetime | None = None,
) -> BackgroundJob:
    job = BackgroundJob(
        id=str(uuid.uuid4()),
        kind=kind,
        payload_json=json.dumps(payload or {}, ensure_ascii=False),
        status=JobStatus.PENDING.value,
        priority=priority,
        max_attempts=max_attempts,
        run_after=run_after or datetime.now(UTC),
    )
    session.add(job)
    return job


async def claim_next(session: AsyncSession, worker_id: str) -> BackgroundJob | None:
    """原子抢占一条待执行任务；条件更新保证多 worker 不会重复领取。"""
    now = datetime.now(UTC)
    for _ in range(5):
        row = (
            await session.execute(
                select(BackgroundJob)
                .where(
                    BackgroundJob.status == JobStatus.PENDING.value,
                    BackgroundJob.run_after <= now,
                )
                .order_by(BackgroundJob.priority.desc(), BackgroundJob.created_at)
                .limit(1)
            )
        ).scalar_one_or_none()
        if row is None:
            return None
        res = await session.execute(
            update(BackgroundJob)
            .where(
                BackgroundJob.id == row.id,
                BackgroundJob.status == JobStatus.PENDING.value,
            )
            .values(
                status=JobStatus.RUNNING.value,
                attempts=BackgroundJob.attempts + 1,
                locked_by=worker_id,
                locked_at=now,
                updated_at=now,
            )
        )
        if res.rowcount == 1:
            await session.commit()
            return await session.get(BackgroundJob, row.id)
        await session.rollback()
    return None


async def run_one(session: AsyncSession, worker_id: str | None = None) -> BackgroundJob | None:
    """领取并执行一条任务；返回执行后的任务记录（无任务返回 None）。"""
    worker_id = worker_id or f"worker-{uuid.uuid4().hex[:8]}"
    job = await claim_next(session, worker_id)
    if job is None:
        return None
    job_id = job.id
    kind = job.kind
    payload = parse_payload(job)
    handler = _HANDLERS.get(kind)
    try:
        if handler is None:
            raise RuntimeError(f"未注册的任务类型：{kind}")
        result = await handler(session, payload, job)
        job.status = JobStatus.SUCCEEDED.value
        job.result_json = json.dumps(result or {}, ensure_ascii=False, default=str)
        job.last_error = None
        job.locked_by = None
        job.locked_at = None
        await session.commit()
        return job
    except Exception as exc:  # 任务失败：回滚业务修改并记录重试/失败
        await session.rollback()
        job = await session.get(BackgroundJob, job_id)
        if job is None:
            return None
        error_text = str(exc)[:1000]
        job.last_error = error_text
        job.locked_by = None
        job.locked_at = None
        if job.attempts < job.max_attempts:
            delay = settings.job_retry_base_seconds * (2 ** max(0, job.attempts - 1))
            job.status = JobStatus.PENDING.value
            job.run_after = datetime.now(UTC) + timedelta(seconds=delay)
        else:
            job.status = JobStatus.FAILED.value
            failure_handler = _FAILURE_HANDLERS.get(kind)
            if failure_handler is not None:
                try:
                    await failure_handler(session, payload, error_text)
                except Exception:
                    logger.exception("任务最终失败回调异常 job=%s kind=%s", job_id, kind)
        await session.commit()
        logger.warning("任务失败 job=%s kind=%s status=%s err=%s", job_id, kind, job.status, error_text)
        return job


async def retry_job(session: AsyncSession, job: BackgroundJob) -> BackgroundJob:
    if job.status not in (JobStatus.FAILED.value, JobStatus.PENDING.value):
        raise ValueError("只有失败或待执行任务可以重试")
    job.status = JobStatus.PENDING.value
    job.attempts = 0
    job.run_after = datetime.now(UTC)
    job.last_error = None
    job.locked_by = None
    job.locked_at = None
    return job
