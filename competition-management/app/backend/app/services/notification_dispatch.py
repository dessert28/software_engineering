"""通知投递与到期派发（FR-005）。

后台定时器与管理员 `/notifications/dispatch` 及收件箱惰性读取共用同一套逻辑；
同一条 PENDING 通知只会在状态变为 SENT/FAILED 前被处理一次。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import NotificationStatus
from app.db.session import SessionLocal
from app.models import Notification, User
from app.services import notification_delivery

logger = logging.getLogger("mmcm.notifications")


async def attempt_delivery(session: AsyncSession, note: Notification) -> bool:
    """尝试投递一条通知；外部通道失败时记录 FAILED 与 last_error，可重试。"""
    now = datetime.now(UTC)
    if note.channel == "IN_APP":
        note.status = NotificationStatus.SENT.value
        note.sent_at = note.sent_at or now
        return True
    to_email: str | None = None
    if note.recipient_id:
        user = await session.get(User, note.recipient_id)
        to_email = user.email if user else None
    note.attempts = int(note.attempts or 0) + 1
    try:
        await notification_delivery.send_external(
            note.channel,
            to_email=to_email,
            title=note.title,
            body=note.body,
            meta={"notification_id": note.id, "competition_id": note.competition_id},
        )
        note.status = NotificationStatus.SENT.value
        note.sent_at = now
        note.last_error = None
        return True
    except notification_delivery.DeliveryError as exc:
        note.status = NotificationStatus.FAILED.value
        note.last_error = str(exc)[:500]
        return False
    except Exception as exc:  # 通道实现抛出的未预期异常同样降级为 FAILED
        note.status = NotificationStatus.FAILED.value
        note.last_error = f"投递异常：{exc}"[:500]
        return False


async def release_due_notifications(
    session: AsyncSession, now: datetime | None = None
) -> int:
    """派发所有已到 sending time 的 PENDING 通知，返回本次处理条数。"""
    now = now or datetime.now(UTC)
    rows = (
        await session.execute(
            select(Notification).where(
                Notification.status == NotificationStatus.PENDING.value,
                Notification.scheduled_at.is_not(None),
                Notification.scheduled_at <= now,
            )
        )
    ).scalars().all()
    for note in rows:
        await attempt_delivery(session, note)
    if rows:
        await session.flush()
    return len(rows)


async def notification_dispatch_loop(
    stop_event: asyncio.Event | None = None,
    interval_seconds: float | None = None,
) -> None:
    """常驻定时派发循环：由 FastAPI lifespan 启动，按 scheduled_at 自动发送。"""
    interval = (
        settings.notification_dispatch_interval_seconds
        if interval_seconds is None
        else interval_seconds
    )
    interval = max(0.05, float(interval))
    while True:
        try:
            async with SessionLocal() as session:
                count = await release_due_notifications(session)
                if count:
                    await session.commit()
        except Exception:  # 单次派发失败不终止后台循环
            logger.exception("定时通知派发失败，将在下一轮重试")
        if stop_event is None:
            await asyncio.sleep(interval)
            continue
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except TimeoutError:
            pass
        if stop_event.is_set():
            break
