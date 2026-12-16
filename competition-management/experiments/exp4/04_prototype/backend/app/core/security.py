"""安全：密码哈希与 JWT 令牌。"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto", bcrypt__rounds=10)


def hash_password(raw: str) -> str:
    # bcrypt 只取前 72 字节，超长密码先截断避免后端报错
    return pwd_context.hash(raw[:72])


def verify_password(raw: str, hashed: str) -> bool:
    try:
        return pwd_context.verify(raw[:72], hashed)
    except ValueError:
        return False


def create_access_token(subject: str, extra: dict[str, Any] | None = None) -> str:
    now = datetime.now(UTC)
    expires = now + timedelta(minutes=settings.access_token_expire_minutes)
    payload: dict[str, Any] = {
        "sub": subject,
        "exp": expires,
        "iat": now,
        "jti": uuid.uuid4().hex,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


def hash_token(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def create_refresh_token() -> tuple[str, str, datetime]:
    """返回 (明文令牌, 哈希, 过期时间)；库中只存哈希。"""
    raw = secrets.token_urlsafe(48)
    expires = datetime.now(UTC) + timedelta(days=settings.refresh_token_expire_days)
    return raw, hash_token(raw), expires


def validate_password_strength(raw: str) -> None:
    """密码至少 8 位，且至少包含大写/小写/数字/符号中的三类。"""
    if len(raw) < 8:
        raise ValueError("密码长度至少 8 位")
    classes = sum(
        [
            any(c.isupper() for c in raw),
            any(c.islower() for c in raw),
            any(c.isdigit() for c in raw),
            any(not c.isalnum() for c in raw),
        ]
    )
    if classes < 3:
        raise ValueError("密码需至少包含大写字母、小写字母、数字、符号中的三类")


def decode_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(token, settings.secret_key, algorithms=[settings.algorithm])
    except JWTError:
        return None
