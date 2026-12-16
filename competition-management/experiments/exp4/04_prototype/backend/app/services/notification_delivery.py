"""外部通知投递：EMAIL（SMTP）与 WEBHOOK（可对接短信/IM 网关）。

未配置对应通道时抛出 DeliveryError，由路由层把通知标记为 FAILED 并记录 last_error，
后续可由管理员调用重试接口重新投递。
"""

from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage

import httpx

from app.core.config import settings


class DeliveryError(RuntimeError):
    pass


def _send_email_sync(to_email: str, title: str, body: str) -> None:
    if not settings.smtp_host:
        raise DeliveryError("SMTP 未配置（SMTP_HOST 为空）")
    msg = EmailMessage()
    msg["From"] = settings.smtp_from
    msg["To"] = to_email
    msg["Subject"] = title
    msg.set_content(body)
    try:
        with smtplib.SMTP(
            settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds
        ) as server:
            if settings.smtp_use_tls:
                server.starttls()
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(msg)
    except DeliveryError:
        raise
    except Exception as exc:
        raise DeliveryError(f"邮件发送失败：{exc}") from exc


async def _send_webhook(to_email: str | None, title: str, body: str, meta: dict) -> None:
    url = settings.notification_webhook_url
    if not url:
        raise DeliveryError("Webhook 未配置（NOTIFICATION_WEBHOOK_URL 为空）")
    payload = {
        "to": to_email,
        "title": title,
        "body": body,
        **meta,
    }
    try:
        async with httpx.AsyncClient(timeout=settings.notification_webhook_timeout_seconds) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
    except DeliveryError:
        raise
    except Exception as exc:
        raise DeliveryError(f"Webhook 发送失败：{exc}") from exc


async def send_external(
    channel: str,
    *,
    to_email: str | None,
    title: str,
    body: str,
    meta: dict | None = None,
) -> None:
    """按通道投递外部通知；测试可 monkeypatch 本函数。"""
    meta = meta or {}
    if channel == "EMAIL":
        if not to_email:
            raise DeliveryError("缺少收件人邮箱")
        await asyncio.to_thread(_send_email_sync, to_email, title, body)
        return
    if channel == "WEBHOOK":
        await _send_webhook(to_email, title, body, meta)
        return
    raise DeliveryError(f"不支持的外部通知通道：{channel}")
