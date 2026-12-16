"""时间驱动的赛事自动推进（手动触发或由外部调度器定时调用）。

只自动执行有明确时间节点的线性迁移：
- REGISTRATION_OPEN → REGISTRATION_CLOSED（报名截止）
- QUALIFICATION_REVIEW → RUNNING（提交开始时间到达）
- RUNNING → SUBMISSION_OPEN → SUBMISSION_CLOSED（提交开始/截止）
- REVIEWING → RESULT_PENDING（评审截止）
- RESULT_PUBLISHED → APPEAL（申诉开始时间到达）

不自动发布成绩、不自动归档，这些需要管理员人工确认。
暂停中的赛事不自动推进。
"""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.constants import AuditAction, CompetitionState, STATE_TRANSITIONS
from app.models import Competition
from app.services import audit


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _next_due_target(comp: Competition, now: datetime) -> CompetitionState | None:
    state = CompetitionState(comp.state)

    def passed(value: datetime | None) -> bool:
        return value is not None and _aware(value) <= now

    if state is CompetitionState.REGISTRATION_OPEN and passed(comp.registration_closes_at):
        return CompetitionState.REGISTRATION_CLOSED
    if state is CompetitionState.QUALIFICATION_REVIEW and passed(comp.submission_opens_at):
        return CompetitionState.RUNNING
    if state is CompetitionState.RUNNING and passed(comp.submission_opens_at):
        return CompetitionState.SUBMISSION_OPEN
    if state is CompetitionState.SUBMISSION_OPEN and passed(comp.submission_closes_at):
        return CompetitionState.SUBMISSION_CLOSED
    if state is CompetitionState.REVIEWING and passed(comp.review_closes_at):
        return CompetitionState.RESULT_PENDING
    if state is CompetitionState.RESULT_PUBLISHED and passed(comp.appeal_opens_at):
        return CompetitionState.APPEAL
    return None


async def auto_advance_due(
    session: AsyncSession, now: datetime | None = None
) -> list[dict[str, str]]:
    """推进所有到期赛事，返回本次迁移列表。"""
    now = now or datetime.now(UTC)
    comps = (
        await session.execute(
            select(Competition).where(
                Competition.state != CompetitionState.ARCHIVED.value,
                Competition.is_paused.is_(False),
            )
        )
    ).scalars().all()

    changes: list[dict[str, str]] = []
    for comp in comps:
        # 允许一条调用内连续推进多个时间节点（例如 RUNNING 一路到 SUBMISSION_CLOSED）
        for _ in range(4):
            current = CompetitionState(comp.state)
            target = _next_due_target(comp, now)
            if target is None or target not in STATE_TRANSITIONS.get(current, set()):
                break
            comp.state = target.value
            changes.append(
                {
                    "competition_id": comp.id,
                    "title": comp.title,
                    "from": current.value,
                    "to": target.value,
                }
            )
            await audit.record(
                session,
                action=AuditAction.TRANSITION,
                object_type="Competition",
                object_id=comp.id,
                before={"state": current.value},
                after={"state": target.value},
                reason="定时自动推进",
            )
    if changes:
        await session.flush()
    return changes
