"""路由：账号管理与个人资料（管理员创建教师/管理员，用户自助改密）。"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import AuditAction, Role
from app.core.deps import get_current_user, require_roles
from app.core.security import hash_password, validate_password_strength, verify_password
from app.db.session import get_session
from app.models import User
from app.services import audit

router = APIRouter(prefix="/users", tags=["用户"])

_admin = require_roles(Role.ADMIN)


def _normalize_email(email: str) -> str:
    email = email.strip().lower()
    local, sep, domain = email.partition("@")
    if not sep or not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
        raise ValueError("邮箱格式不正确")
    return email


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    school: str | None = Field(default=None, max_length=200)


class PasswordChange(BaseModel):
    old_password: str = Field(min_length=6, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("new_password")
    @classmethod
    def _strength(cls, v: str) -> str:
        validate_password_strength(v)
        return v


class AdminUserCreate(BaseModel):
    email: str = Field(min_length=5, max_length=255)
    name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    role: Literal["ADMIN", "TEACHER", "JUDGE"]
    school: str | None = Field(default=None, max_length=200)
    expertise: str | None = Field(default=None, max_length=400)

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        return _normalize_email(v)

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("姓名至少 2 个字")
        return v

    @field_validator("password")
    @classmethod
    def _password_strength(cls, v: str) -> str:
        validate_password_strength(v)
        return v


class AdminUserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    school: str | None = Field(default=None, max_length=200)
    expertise: str | None = Field(default=None, max_length=400)
    can_review: bool | None = None
    is_active: bool | None = None


class UserAdminOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    name: str
    role: str
    school: str | None
    is_active: bool
    can_review: bool
    expertise: str | None
    created_at: datetime


@router.patch("/me", response_model=UserAdminOut, summary="更新个人资料")
async def update_me(
    payload: ProfileUpdate,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> UserAdminOut:
    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return UserAdminOut.model_validate(user)

    if "name" in changes and changes["name"] is not None:
        changes["name"] = changes["name"].strip()
        if len(changes["name"]) < 2:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "姓名至少 2 个字")
    if "school" in changes and changes["school"] is not None:
        changes["school"] = changes["school"].strip() or None

    before = {k: getattr(user, k) for k in changes}
    for k, v in changes.items():
        setattr(user, k, v)
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="User",
        object_id=user.id,
        actor=user,
        before=before,
        after=changes,
        reason="更新个人资料",
    )
    await session.flush()
    return UserAdminOut.model_validate(user)


@router.post("/me/password", status_code=204, summary="修改密码")
async def change_password(
    payload: PasswordChange,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> None:
    if not verify_password(payload.old_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "原密码不正确")
    if payload.old_password == payload.new_password:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "新密码不能与原密码相同")
    user.password_hash = hash_password(payload.new_password)
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="User",
        object_id=user.id,
        actor=user,
        reason="修改密码",
    )
    await session.flush()


@router.get("", response_model=list[UserAdminOut], summary="用户列表（管理员）")
async def list_users(
    role: Role | None = Query(default=None),
    keyword: str | None = Query(default=None, max_length=100),
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[UserAdminOut]:
    stmt = select(User).order_by(User.created_at.desc())
    if role is not None:
        stmt = stmt.where(User.role == role.value)
    if keyword:
        like = f"%{keyword.strip()}%"
        stmt = stmt.where(User.name.like(like) | User.email.like(like))
    rows = (await session.execute(stmt)).scalars().all()
    return [UserAdminOut.model_validate(u) for u in rows]


@router.post("", response_model=UserAdminOut, status_code=201, summary="创建管理/教师/评审账号")
async def create_user(
    payload: AdminUserCreate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> UserAdminOut:
    dup = (
        await session.execute(select(User).where(User.email == payload.email))
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "该邮箱已存在")

    user = User(
        email=payload.email,
        name=payload.name,
        role=payload.role,
        school=payload.school.strip() if payload.school else None,
        expertise=payload.expertise,
        password_hash=hash_password(payload.password),
        can_review=payload.role == "JUDGE",
        is_active=True,
    )
    session.add(user)
    await session.flush()
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="User",
        object_id=user.id,
        actor=admin,
        after={"email": user.email, "role": user.role},
    )
    return UserAdminOut.model_validate(user)


@router.patch("/{user_id}", response_model=UserAdminOut, summary="更新用户（管理员）")
async def update_user(
    user_id: str,
    payload: AdminUserUpdate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> UserAdminOut:
    target = await session.get(User, user_id)
    if target is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "用户不存在")

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return UserAdminOut.model_validate(target)

    if "can_review" in changes and changes["can_review"] is not None and target.role != Role.JUDGE.value:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "只有评审专家可以设置评审可用性")

    before = {k: getattr(target, k) for k in changes}
    for k, v in changes.items():
        if k in ("name", "school", "expertise") and isinstance(v, str):
            v = v.strip() or (None if k != "name" else v)
            if k == "name" and len(v) < 2:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "姓名至少 2 个字")
        setattr(target, k, v)

    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="User",
        object_id=target.id,
        actor=admin,
        before=before,
        after=changes,
    )
    await session.flush()
    return UserAdminOut.model_validate(target)
