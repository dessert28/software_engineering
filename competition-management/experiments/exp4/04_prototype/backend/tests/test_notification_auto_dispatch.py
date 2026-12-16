"""FR-005：到期定时通知由后台循环自动派发，不依赖手动 dispatch 或打开收件箱。"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import Notification
from app.services.notification_dispatch import notification_dispatch_loop


async def test_background_loop_dispatches_due_in_app_and_external(
    client, captain_headers, monkeypatch
):
    me = await client.get("/api/auth/me", headers=captain_headers)
    captain_id = me.json()["id"]

    sent: list[dict] = []

    async def fake_send_external(channel, *, to_email, title, body, meta=None):
        sent.append({"channel": channel, "to_email": to_email, "title": title})

    monkeypatch.setattr(
        "app.services.notification_delivery.send_external", fake_send_external
    )

    due = datetime.now(UTC) - timedelta(minutes=1)
    async with SessionLocal() as session:
        in_app = Notification(
            recipient_id=captain_id,
            title="到期站内通知",
            body="应自动派发",
            channel="IN_APP",
            status="PENDING",
            scheduled_at=due,
        )
        webhook = Notification(
            recipient_id=captain_id,
            title="到期外部通知",
            body="应自动投递",
            channel="WEBHOOK",
            status="PENDING",
            scheduled_at=due,
        )
        session.add_all([in_app, webhook])
        await session.commit()
        ids = [in_app.id, webhook.id]

    stop = asyncio.Event()
    task = asyncio.create_task(notification_dispatch_loop(stop, interval_seconds=0.05))
    try:
        for _ in range(40):
            await asyncio.sleep(0.05)
            async with SessionLocal() as session:
                rows = (
                    await session.execute(
                        select(Notification).where(Notification.id.in_(ids))
                    )
                ).scalars().all()
                if len(rows) == 2 and all(r.status != "PENDING" for r in rows):
                    break
        async with SessionLocal() as session:
            rows = (
                await session.execute(select(Notification).where(Notification.id.in_(ids)))
            ).scalars().all()
            by_title = {r.title: r for r in rows}
        assert by_title["到期站内通知"].status == "SENT"
        assert by_title["到期站内通知"].sent_at is not None
        assert by_title["到期外部通知"].status == "SENT"
        assert by_title["到期外部通知"].sent_at is not None
        assert len(sent) == 1
        assert sent[0]["channel"] == "WEBHOOK"
        assert sent[0]["title"] == "到期外部通知"
    finally:
        stop.set()
        await task
