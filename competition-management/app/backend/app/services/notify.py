"""站内自动通知辅助函数。"""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import NotificationStatus
from app.models import Notification


async def notify_users(
    session: AsyncSession,
    *,
    recipient_ids: Iterable[str],
    title: str,
    body: str = "",
    competition_id: str | None = None,
) -> list[Notification]:
    """为去重保序后的用户列表每人生成一条独立站内通知。"""
    seen: set[str] = set()
    ordered: list[str] = []
    for uid in recipient_ids:
        if uid and uid not in seen:
            seen.add(uid)
            ordered.append(uid)

    created: list[Notification] = []
    for uid in ordered:
        note = Notification(
            competition_id=competition_id,
            recipient_id=uid,
            target_role=None,
            title=title[:200],
            body=body,
            channel="IN_APP",
            status=NotificationStatus.SENT.value,
        )
        session.add(note)
        created.append(note)
    if created:
        await session.flush()
    return created
