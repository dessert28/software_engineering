"""路由：认证（JWT 访问令牌 + 刷新令牌轮换/吊销 + 登录限流）。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import AuditAction
from app.core.deps import bearer, get_current_user
from app.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)
from app.db.session import get_session
from app.models import RefreshToken, RevokedToken, User
from app.schemas import (
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    TokenOut,
    UserOut,
)
from app.services import audit

router = APIRouter(prefix="/auth", tags=["认证"])

# 登录失败计数：{email: [失败时间, ...]}，单进程内存实现；多 worker 部署可替换为 Redis。
_login_failures: dict[str, list[datetime]] = {}


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _check_login_rate_limit(email: str) -> None:
    now = datetime.now(UTC)
    window = timedelta(minutes=settings.login_lock_minutes)
    attempts = [t for t in _login_failures.get(email, []) if now - t < window]
    if attempts:
        _login_failures[email] = attempts
    else:
        _login_failures.pop(email, None)
    if len(attempts) >= settings.login_max_failures:
        retry_after = max(
            1, int((window - (now - attempts[0])).total_seconds())
        )
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"登录失败次数过多，请 {retry_after} 秒后重试",
            headers={"Retry-After": str(retry_after)},
        )


def _record_login_failure(email: str) -> None:
    _login_failures.setdefault(email, []).append(datetime.now(UTC))


def _clear_login_failures(email: str) -> None:
    _login_failures.pop(email, None)


def clear_login_failures(email: str | None = None) -> None:
    """测试/运维辅助：清空登录失败计数。"""
    if email is None:
        _login_failures.clear()
    else:
        _login_failures.pop(email.lower().strip(), None)


async def _issue_tokens(session: AsyncSession, user: User) -> TokenOut:
    access = create_access_token(user.id, extra={"role": user.role})
    raw_refresh, refresh_hash, expires_at = create_refresh_token()
    session.add(
        RefreshToken(
            user_id=user.id,
            token_hash=refresh_hash,
            expires_at=expires_at,
        )
    )
    await session.flush()
    return TokenOut(
        access_token=access,
        refresh_token=raw_refresh,
        user=UserOut.model_validate(user),
    )


@router.post(
    "/register", response_model=TokenOut, status_code=201, summary="学生自助注册（队长/队员）"
)
async def register(payload: RegisterRequest, session: AsyncSession = Depends(get_session)) -> TokenOut:
    """自助注册只开放 CAPTAIN / MEMBER 两种学生角色。

    管理员、评委、指导教师由平台管理员创建，不允许自助注册提权。
    邮箱全局唯一；注册成功即返回令牌，前端可直接进入系统。
    """
    exists = (
        await session.execute(select(User).where(User.email == payload.email))
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "该邮箱已注册")

    user = User(
        email=payload.email,
        name=payload.name,
        role=payload.role,
        school=payload.school.strip() if payload.school else None,
        password_hash=hash_password(payload.password),
        can_review=False,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "该邮箱已注册") from None

    await audit.record(
        session, action=AuditAction.REGISTER, object_type="User", object_id=user.id, actor=user
    )
    return await _issue_tokens(session, user)


@router.post("/login", response_model=TokenOut, summary="登录并获取访问/刷新令牌")
async def login(payload: LoginRequest, session: AsyncSession = Depends(get_session)) -> TokenOut:
    email_key = payload.email.strip().lower()
    _check_login_rate_limit(email_key)
    user = (
        await session.execute(select(User).where(User.email == payload.email))
    ).scalar_one_or_none()
    if user is None or not verify_password(payload.password, user.password_hash):
        _record_login_failure(email_key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "账号或密码错误")
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "账号已停用")

    _clear_login_failures(email_key)
    tokens = await _issue_tokens(session, user)
    await audit.record(
        session, action=AuditAction.LOGIN, object_type="User", object_id=user.id, actor=user
    )
    return tokens


@router.post("/refresh", response_model=TokenOut, summary="刷新访问令牌（刷新令牌轮换）")
async def refresh_tokens(
    payload: RefreshRequest, session: AsyncSession = Depends(get_session)
) -> TokenOut:
    token_hash = hash_token(payload.refresh_token)
    row = (
        await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == token_hash)
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if row is None or row.revoked_at is not None or _aware(row.expires_at) <= now:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "刷新令牌无效或已过期")
    user = await session.get(User, row.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "账号不存在或已停用")

    # 轮换：旧刷新令牌立即作废，返回新的访问 + 刷新令牌
    row.revoked_at = now
    tokens = await _issue_tokens(session, user)
    await audit.record(
        session,
        action=AuditAction.LOGIN,
        object_type="User",
        object_id=user.id,
        actor=user,
        reason="刷新令牌轮换",
    )
    return tokens


@router.post("/logout", summary="登出并吊销当前访问令牌与刷新令牌")
async def logout(
    payload: LogoutRequest | None = None,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict[str, object]:
    now = datetime.now(UTC)
    access_revoked = False
    if creds is not None:
        decoded = decode_token(creds.credentials)
        jti = decoded.get("jti") if decoded else None
        if jti and await session.get(RevokedToken, str(jti)) is None:
            exp = decoded.get("exp") if decoded else None
            expires_at = (
                datetime.fromtimestamp(exp, tz=UTC)
                if isinstance(exp, (int, float))
                else None
            )
            session.add(
                RevokedToken(
                    jti=str(jti),
                    user_id=user.id,
                    expires_at=expires_at,
                    revoked_at=now,
                )
            )
            access_revoked = True

    revoked_refresh = 0
    if payload is not None and payload.refresh_token:
        refresh_hash = hash_token(payload.refresh_token)
        row = (
            await session.execute(
                select(RefreshToken).where(
                    RefreshToken.token_hash == refresh_hash,
                    RefreshToken.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if row is not None and row.revoked_at is None:
            row.revoked_at = now
            revoked_refresh = 1
    else:
        rows = (
            await session.execute(
                select(RefreshToken).where(
                    RefreshToken.user_id == user.id,
                    RefreshToken.revoked_at.is_(None),
                )
            )
        ).scalars().all()
        for row in rows:
            row.revoked_at = now
            revoked_refresh += 1

    await audit.record(
        session,
        action=AuditAction.LOGOUT,
        object_type="User",
        object_id=user.id,
        actor=user,
        after={"refresh_tokens_revoked": revoked_refresh},
    )
    await session.flush()
    return {
        "revoked": True,
        "access_token_revoked": access_revoked,
        "refresh_tokens_revoked": revoked_refresh,
    }


@router.get("/me", response_model=UserOut, summary="读取当前登录用户")
async def me(user: User = Depends(get_current_user)) -> UserOut:
    return UserOut.model_validate(user)
