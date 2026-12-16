"""路由：规则档案版本管理（FR-003）。

RuleProfile 是赛事的规则快照：评分细则（items）、汇总策略（aggregation）
与 AI 预评级阈值（ai_thresholds）都随版本固化，修改产生新记录而不是覆盖历史。
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import DEFAULT_AI_THRESHOLDS, AuditAction, Role
from app.core.deps import get_current_user, require_roles
from app.db.session import get_session
from app.models import RuleProfile, User
from app.services import audit

router = APIRouter(prefix="/rule-profiles", tags=["规则档案"])

_admin = require_roles(Role.ADMIN)

Aggregation = Literal["MEAN", "TRIMMED_MEAN", "MEDIAN"]


class RubricItem(BaseModel):
    key: str = Field(min_length=1, max_length=40)
    label: str = Field(default="", max_length=80)
    weight: float = Field(gt=0, le=100)


def _validate_items(items: list[RubricItem]) -> list[dict[str, object]]:
    keys = [i.key for i in items]
    if len(set(keys)) != len(keys):
        raise ValueError("评分维度 key 不能重复")
    total = round(sum(i.weight for i in items), 4)
    if abs(total - 100.0) > 0.01:
        raise ValueError(f"评分维度权重合计必须为 100，当前为 {total}")
    return [{"key": i.key, "label": i.label or i.key, "weight": i.weight} for i in items]


def _validate_thresholds(values: dict[str, float] | None) -> dict[str, float] | None:
    if values is None:
        return None
    unknown = set(values) - set(DEFAULT_AI_THRESHOLDS)
    if unknown:
        raise ValueError(f"未知的 AI 阈值项：{', '.join(sorted(unknown))}")
    cleaned: dict[str, float] = {}
    for k, v in values.items():
        if v < 0:
            raise ValueError(f"阈值 {k} 不能为负数")
        cleaned[k] = float(v)
    return cleaned


def _parse(rubric_json: str) -> dict[str, object]:
    try:
        data = json.loads(rubric_json or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


class RuleProfileCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    version: int = Field(default=1, ge=1)
    items: list[RubricItem] = Field(min_length=1, max_length=10)
    aggregation: Aggregation = "MEAN"
    ai_thresholds: dict[str, float] | None = None
    is_active: bool = True

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        v = v.strip()
        if len(v) < 2:
            raise ValueError("规则档案名称至少 2 个字")
        return v


class RuleProfileUpdate(BaseModel):
    items: list[RubricItem] | None = Field(default=None, min_length=1, max_length=10)
    aggregation: Aggregation | None = None
    ai_thresholds: dict[str, float] | None = None
    is_active: bool | None = None


class RuleProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    version: int
    items: list[dict[str, object]]
    aggregation: str
    ai_thresholds: dict[str, float]
    is_active: bool
    created_at: datetime


def _to_out(profile: RuleProfile) -> RuleProfileOut:
    data = _parse(profile.rubric_json)
    raw_items = data.get("items")
    items = raw_items if isinstance(raw_items, list) else []
    raw_thresholds = data.get("ai_thresholds")
    thresholds = (
        raw_thresholds if isinstance(raw_thresholds, dict) else {}
    )
    return RuleProfileOut(
        id=profile.id,
        name=profile.name,
        version=profile.version,
        items=items,
        aggregation=profile.aggregation,
        ai_thresholds=thresholds,
        is_active=profile.is_active,
        created_at=profile.created_at,
    )


@router.get("", response_model=list[RuleProfileOut], summary="规则档案列表")
async def list_rule_profiles(
    session: AsyncSession = Depends(get_session),
    _user: User = Depends(get_current_user),
) -> list[RuleProfileOut]:
    rows = (
        await session.execute(
            select(RuleProfile).order_by(RuleProfile.name, RuleProfile.version.desc())
        )
    ).scalars().all()
    return [_to_out(r) for r in rows]


@router.get("/{profile_id}", response_model=RuleProfileOut, summary="规则档案详情")
async def get_rule_profile(
    profile_id: str,
    session: AsyncSession = Depends(get_session),
    _user: User = Depends(get_current_user),
) -> RuleProfileOut:
    profile = await session.get(RuleProfile, profile_id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "规则档案不存在")
    return _to_out(profile)


@router.post("", response_model=RuleProfileOut, status_code=201, summary="创建规则档案版本")
async def create_rule_profile(
    payload: RuleProfileCreate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> RuleProfileOut:
    try:
        items = _validate_items(payload.items)
        thresholds = _validate_thresholds(payload.ai_thresholds)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    dup = (
        await session.execute(
            select(RuleProfile).where(
                RuleProfile.name == payload.name,
                RuleProfile.version == payload.version,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "同名同版本的规则档案已存在")

    stored: dict[str, object] = {"items": items}
    if thresholds:
        stored["ai_thresholds"] = thresholds
    profile = RuleProfile(
        name=payload.name,
        version=payload.version,
        rubric_json=json.dumps(stored, ensure_ascii=False),
        aggregation=payload.aggregation,
        is_active=payload.is_active,
    )
    session.add(profile)
    await session.flush()
    await audit.record(
        session,
        action=AuditAction.CREATE,
        object_type="RuleProfile",
        object_id=profile.id,
        actor=admin,
        after={
            "name": profile.name,
            "version": profile.version,
            "aggregation": profile.aggregation,
        },
    )
    return _to_out(profile)


@router.patch("/{profile_id}", response_model=RuleProfileOut, summary="编辑规则档案")
async def update_rule_profile(
    profile_id: str,
    payload: RuleProfileUpdate,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> RuleProfileOut:
    profile = await session.get(RuleProfile, profile_id)
    if profile is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "规则档案不存在")

    changes = payload.model_dump(exclude_unset=True)
    if not changes:
        return _to_out(profile)

    stored = _parse(profile.rubric_json)
    before: dict[str, object] = {
        "aggregation": profile.aggregation,
        "is_active": profile.is_active,
        "items": stored.get("items"),
        "ai_thresholds": stored.get("ai_thresholds"),
    }

    try:
        if payload.items is not None:
            stored["items"] = _validate_items(payload.items)
        if payload.ai_thresholds is not None:
            thresholds = _validate_thresholds(payload.ai_thresholds)
            if thresholds:
                stored["ai_thresholds"] = thresholds
            else:
                stored.pop("ai_thresholds", None)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc)) from exc

    if payload.aggregation is not None:
        profile.aggregation = payload.aggregation
    if payload.is_active is not None:
        profile.is_active = payload.is_active
    if "items" in changes or "ai_thresholds" in changes:
        profile.rubric_json = json.dumps(stored, ensure_ascii=False)

    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="RuleProfile",
        object_id=profile.id,
        actor=admin,
        before=before,
        after={
            "aggregation": profile.aggregation,
            "is_active": profile.is_active,
            "items": stored.get("items"),
            "ai_thresholds": stored.get("ai_thresholds"),
        },
    )
    await session.flush()
    return _to_out(profile)
