"""路由：审计日志（FR-024）。只读，无删除接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import Role
from app.core.deps import require_roles
from app.db.session import get_session
from app.models import AuditLog, User
from app.schemas import AuditOut

router = APIRouter(prefix="/audit", tags=["审计"])

_admin = require_roles(Role.ADMIN)


@router.get("", response_model=list[AuditOut], summary="审计日志（FR-024）")
async def list_logs(
    object_type: str | None = Query(default=None),
    object_id: str | None = Query(default=None),
    action: str | None = Query(default=None),
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[AuditOut]:
    stmt = select(AuditLog).order_by(AuditLog.created_at.desc())
    if object_type:
        stmt = stmt.where(AuditLog.object_type == object_type)
    if object_id:
        stmt = stmt.where(AuditLog.object_id == object_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            AuditLog.reason.like(like)
            | AuditLog.actor_email.like(like)
            | AuditLog.object_type.like(like)
            | AuditLog.action.like(like)
            | AuditLog.before_json.like(like)
            | AuditLog.after_json.like(like)
        )
    stmt = stmt.offset(offset).limit(limit)
    rows = (await session.execute(stmt)).scalars().all()
    return [AuditOut.model_validate(r) for r in rows]
