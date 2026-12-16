"""外部通知通道测试：EMAIL/WEBHOOK 失败记录、定时派发与重试。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.db.session import SessionLocal
from app.models import Notification


async def _captain_id(client, captain_headers) -> str:
    me = await client.get("/api/auth/me", headers=captain_headers)
    return me.json()["id"]


async def test_email_without_smtp_records_failure_and_retry_succeeds(
    client, admin_headers, captain_headers, monkeypatch
):
    captain_id = await _captain_id(client, captain_headers)
    created = await client.post(
        "/api/notifications",
        json={
            "recipient_id": captain_id,
            "title": "外部邮件通知",
            "body": "请查收竞赛通知",
            "channel": "EMAIL",
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    note = created.json()[0]
    assert note["channel"] == "EMAIL"
    assert note["status"] == "FAILED"
    assert note["attempts"] == 1
    assert "SMTP 未配置" in note["last_error"]
    note_id = note["id"]

    # 未成功发送的外部通知不出现在收件人收件箱
    inbox = await client.get("/api/notifications/mine", headers=captain_headers)
    assert all(n["id"] != note_id for n in inbox.json())

    sent_calls: list[dict] = []

    async def fake_send_external(channel, *, to_email, title, body, meta=None):
        sent_calls.append(
            {"channel": channel, "to_email": to_email, "title": title, "body": body}
        )

    monkeypatch.setattr("app.services.notification_delivery.send_external", fake_send_external)

    retried = await client.post(
        f"/api/notifications/{note_id}/retry", headers=admin_headers
    )
    assert retried.status_code == 200, retried.text
    data = retried.json()
    assert data["status"] == "SENT"
    assert data["attempts"] == 2
    assert data["last_error"] is None
    assert data["sent_at"] is not None
    assert sent_calls and sent_calls[0]["to_email"] == "captain@test.edu"
    assert sent_calls[0]["channel"] == "EMAIL"

    inbox_after = await client.get("/api/notifications/mine", headers=captain_headers)
    assert any(n["id"] == note_id and n["status"] == "SENT" for n in inbox_after.json())


async def test_webhook_unconfigured_and_invalid_channel(client, admin_headers, captain_headers):
    captain_id = await _captain_id(client, captain_headers)
    hook = await client.post(
        "/api/notifications",
        json={
            "recipient_id": captain_id,
            "title": "Webhook 通知",
            "body": "测试",
            "channel": "WEBHOOK",
        },
        headers=admin_headers,
    )
    assert hook.status_code == 201, hook.text
    assert hook.json()[0]["status"] == "FAILED"
    assert "Webhook 未配置" in hook.json()[0]["last_error"]

    invalid = await client.post(
        "/api/notifications",
        json={
            "recipient_id": captain_id,
            "title": "非法通道",
            "channel": "SMS",
        },
        headers=admin_headers,
    )
    assert invalid.status_code == 422


async def test_scheduled_external_notification_dispatch(
    client, admin_headers, captain_headers, monkeypatch
):
    captain_id = await _captain_id(client, captain_headers)
    scheduled = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    created = await client.post(
        "/api/notifications",
        json={
            "recipient_id": captain_id,
            "title": "定时外部通知",
            "body": "明天提醒",
            "channel": "WEBHOOK",
            "scheduled_at": scheduled,
        },
        headers=admin_headers,
    )
    assert created.status_code == 201, created.text
    note = created.json()[0]
    assert note["status"] == "PENDING"
    assert note["attempts"] == 0
    note_id = note["id"]

    async def fake_send_external(channel, *, to_email, title, body, meta=None):
        return None

    monkeypatch.setattr("app.services.notification_delivery.send_external", fake_send_external)

    async with SessionLocal() as session:
        row = (
            await session.execute(select(Notification).where(Notification.id == note_id))
        ).scalar_one()
        row.scheduled_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()

    dispatched = await client.post("/api/notifications/dispatch", headers=admin_headers)
    assert dispatched.status_code == 200
    assert dispatched.json()["dispatched"] >= 1

    async with SessionLocal() as session:
        row = (
            await session.execute(select(Notification).where(Notification.id == note_id))
        ).scalar_one()
        assert row.status == "SENT"
        assert row.attempts == 1
        assert row.sent_at is not None
