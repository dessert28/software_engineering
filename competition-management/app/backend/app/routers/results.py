"""路由：成绩汇总与结果发布（FR-019～FR-021）。"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.constants import (
    AuditAction,
    CompetitionState,
    RecheckStatus,
    ResultStatus,
    ReviewTaskStatus,
    Role,
    ScoreAuthority,
)
from app.core.deps import get_current_user, require_roles
from app.db.session import get_session
from app.models import (
    Competition,
    CompetitionResult,
    Enrollment,
    Recheck,
    ResultRevision,
    ReviewTask,
    ScoreRecord,
    Submission,
    Team,
    TeamMember,
    User,
)
from app.schemas import CalculateResponse, ResultOut
from app.services import audit
from app.services.notify import notify_users
from app.services.rules import aggregate_values, assign_ranks

router = APIRouter(tags=["结果"])

_admin = require_roles(Role.ADMIN)


class ResultRevisionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    competition_id: str
    revision_no: int
    reason: str | None
    created_by: str | None
    created_at: datetime
    results: list[dict[str, object]] = []


async def _comments_by_team(
    session: AsyncSession,
    competition_id: str,
    team_ids: list[str],
) -> dict[str, list[str]]:
    """取已提交评审任务中 HUMAN 评分的评语，按队伍归组；不返回专家身份。"""
    if not team_ids:
        return {}
    rows = (
        await session.execute(
            select(Enrollment.team_id, ScoreRecord.comment)
            .join(Submission, Submission.enrollment_id == Enrollment.id)
            .join(ReviewTask, ReviewTask.submission_id == Submission.id)
            .join(ScoreRecord, ScoreRecord.task_id == ReviewTask.id)
            .where(
                Enrollment.competition_id == competition_id,
                Enrollment.team_id.in_(team_ids),
                ReviewTask.competition_id == competition_id,
                ReviewTask.status == ReviewTaskStatus.SUBMITTED.value,
                ScoreRecord.authority != ScoreAuthority.ADVISORY.value,
                ScoreRecord.comment.is_not(None),
            )
            .order_by(ScoreRecord.created_at)
        )
    ).all()
    comments: dict[str, list[str]] = {}
    for team_id, comment in rows:
        text = (comment or "").strip()
        if text:
            comments.setdefault(team_id, []).append(text)
    return comments


async def _serialize_results(
    session: AsyncSession,
    competition_id: str,
    rows: list[CompetitionResult],
) -> list[ResultOut]:
    """序列化结果；仅对已正式发布的记录附带匿名评语，草稿不暴露。"""
    published_team_ids = [
        r.team_id for r in rows if r.status == ResultStatus.PUBLISHED.value
    ]
    comments_by_team = await _comments_by_team(session, competition_id, published_team_ids)
    out: list[ResultOut] = []
    for row in rows:
        item = ResultOut.model_validate(row)
        if row.status == ResultStatus.PUBLISHED.value:
            item.comments = comments_by_team.get(row.team_id, [])
        out.append(item)
    return out


def _award_for(rank: int | None, total: int) -> str | None:
    """按名次比例划奖项：前 10% 一等奖，10%-25% 二等奖，25%-45% 三等奖。"""
    if rank is None or total == 0:
        return None
    ratio = rank / total
    if ratio <= 0.10:
        return "一等奖"
    if ratio <= 0.25:
        return "二等奖"
    if ratio <= 0.45:
        return "三等奖"
    return "成功参赛奖"


@router.post(
    "/competitions/{competition_id}/results/calculate",
    response_model=CalculateResponse,
    summary="汇总成绩与排名（FR-019）",
)
async def calculate_results(
    competition_id: str,
    reason: str | None = Query(default=None, max_length=500),
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> CalculateResponse:
    comp = await session.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    if comp.state not in (
        CompetitionState.REVIEWING.value,
        CompetitionState.RESULT_PENDING.value,
        CompetitionState.RESULT_PUBLISHED.value,
        CompetitionState.APPEAL.value,
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT, "只有评审中、结果待发布、结果已发布或申诉阶段可以汇总"
        )

    # 收集每个提交的评分
    tasks = (
        await session.execute(
            select(ReviewTask)
            .where(ReviewTask.competition_id == competition_id)
            .options(selectinload(ReviewTask.scores))
        )
    ).scalars().unique().all()

    # 复核结论：完成复核的评分用 revised_total 替代原分（原始 ScoreRecord 不变）
    rechecks = (
        await session.execute(
            select(Recheck).where(
                Recheck.competition_id == competition_id,
                Recheck.status == RecheckStatus.COMPLETED.value,
            )
        )
    ).scalars().all()
    revised_by_score = {
        r.original_score_id: r.revised_total
        for r in rechecks
        if r.revised_total is not None
    }

    by_submission: dict[str, list[float]] = {}
    for t in tasks:
        if t.status != ReviewTaskStatus.SUBMITTED.value:
            continue
        for s in t.scores:
            if s.authority == ScoreAuthority.ADVISORY.value:
                continue
            value = revised_by_score.get(s.id, s.total_score)
            by_submission.setdefault(t.submission_id, []).append(float(value))

    strategy = comp.rule_profile.aggregation if comp.rule_profile else "MEAN"

    # 取所有通过审核的报名，未评分的标记为 skipped
    enrollments = (
        await session.execute(
            select(Enrollment).where(
                Enrollment.competition_id == competition_id,
                Enrollment.status == "APPROVED",
            )
        )
    ).scalars().all()

    enrollment_ids = [enr.id for enr in enrollments]
    submissions_by_enrollment: dict[str, Submission] = {}
    teams_by_id: dict[str, Team] = {}
    if enrollment_ids:
        rows = (
            await session.execute(
                select(Enrollment.id, Submission, Team)
                .outerjoin(Submission, Submission.enrollment_id == Enrollment.id)
                .join(Team, Team.id == Enrollment.team_id)
                .where(Enrollment.id.in_(enrollment_ids))
            )
        ).all()
        for enrollment_id, submission, team in rows:
            if submission is not None:
                submissions_by_enrollment[enrollment_id] = submission
            teams_by_id[team.id] = team

    scored: list[tuple[str, str, float, int]] = []  # team_id, team_name, score, review_count
    skipped: list[str] = []

    for enr in enrollments:
        submission = submissions_by_enrollment.get(enr.id)
        if submission is None:
            skipped.append(f"队伍 {enr.team_id}：未创建提交")
            continue

        score_values = by_submission.get(submission.id, [])
        if not score_values:
            skipped.append(f"队伍 {enr.team_id}：尚无有效评分")
            continue

        team = teams_by_id.get(enr.team_id)
        final = aggregate_values(score_values, strategy)
        scored.append((enr.team_id, team.name if team else enr.team_id, final, len(score_values)))

    # 排名
    rank_map = assign_ranks([(t[0], t[2]) for t in scored])
    total_teams = len(scored)

    scored_team_ids = [t[0] for t in scored]
    existing_by_team: dict[str, CompetitionResult] = {}
    if scored_team_ids:
        existing_rows = (
            await session.execute(
                select(CompetitionResult).where(
                    CompetitionResult.competition_id == competition_id,
                    CompetitionResult.team_id.in_(scored_team_ids),
                )
            )
        ).scalars().all()
        existing_by_team = {r.team_id: r for r in existing_rows}

    results: list[CompetitionResult] = []
    for team_id, team_name, final, count in scored:
        rank = rank_map.get(team_id)
        row = existing_by_team.get(team_id)

        if row is None:
            row = CompetitionResult(competition_id=competition_id, team_id=team_id)
            session.add(row)

        row.team_name = team_name
        row.final_score = final
        row.rank = rank
        row.award = _award_for(rank, total_teams)
        row.review_count = count
        row.status = ResultStatus.DRAFT.value
        results.append(row)

    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "成绩汇总冲突，请重试") from None

    results.sort(key=lambda r: (r.rank or 9999, r.team_id))
    snapshot: list[dict[str, object]] = [
        {
            "id": r.id,
            "team_id": r.team_id,
            "team_name": r.team_name,
            "final_score": r.final_score,
            "rank": r.rank,
            "award": r.award,
            "status": r.status,
            "review_count": r.review_count,
        }
        for r in results
    ]
    max_no = (
        await session.execute(
            select(func.coalesce(func.max(ResultRevision.revision_no), 0)).where(
                ResultRevision.competition_id == competition_id
            )
        )
    ).scalar_one()
    revision = ResultRevision(
        competition_id=competition_id,
        revision_no=int(max_no) + 1,
        snapshot_json=json.dumps(snapshot, ensure_ascii=False),
        reason=reason,
        created_by=admin.id,
    )
    session.add(revision)
    await session.flush()

    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="CompetitionResult",
        object_id=competition_id,
        actor=admin,
        after={
            "computed": len(results),
            "skipped": len(skipped),
            "strategy": strategy,
            "revision_no": revision.revision_no,
            "revised_scores": len(revised_by_score),
        },
        reason=reason,
    )

    return CalculateResponse(
        competition_id=competition_id,
        computed=len(results),
        skipped=skipped,
        results=[ResultOut.model_validate(r) for r in results],
        revision_no=revision.revision_no,
    )


@router.get(
    "/competitions/{competition_id}/result-revisions",
    response_model=list[ResultRevisionOut],
    summary="成绩汇总修订历史（FR-019）",
)
async def list_result_revisions(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[ResultRevisionOut]:
    comp = await session.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    rows = (
        await session.execute(
            select(ResultRevision)
            .where(ResultRevision.competition_id == competition_id)
            .order_by(ResultRevision.revision_no.desc())
        )
    ).scalars().all()
    out: list[ResultRevisionOut] = []
    for row in rows:
        try:
            parsed = json.loads(row.snapshot_json or "[]")
        except json.JSONDecodeError:
            parsed = []
        out.append(
            ResultRevisionOut(
                id=row.id,
                competition_id=row.competition_id,
                revision_no=row.revision_no,
                reason=row.reason,
                created_by=row.created_by,
                created_at=row.created_at,
                results=parsed if isinstance(parsed, list) else [],
            )
        )
    return out


@router.post(
    "/competitions/{competition_id}/results/publish",
    response_model=list[ResultOut],
    summary="发布结果（FR-020）",
)
async def publish_results(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> list[ResultOut]:
    comp = await session.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    if comp.state not in (
        CompetitionState.RESULT_PENDING.value,
        CompetitionState.RESULT_PUBLISHED.value,
        CompetitionState.APPEAL.value,
    ):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "只有结果待发布、结果已发布或申诉阶段可以发布结果，请先完成审查阶段迁移",
        )

    rows = (
        await session.execute(
            select(CompetitionResult)
            .where(CompetitionResult.competition_id == competition_id)
            .order_by(CompetitionResult.rank)
        )
    ).scalars().all()
    if not rows:
        raise HTTPException(status.HTTP_409_CONFLICT, "尚未汇总成绩，不能发布")

    active_rows = [r for r in rows if r.status != ResultStatus.WITHDRAWN.value]
    if not active_rows:
        raise HTTPException(status.HTTP_409_CONFLICT, "没有可发布的成绩记录")
    newly_published = [
        r for r in active_rows if r.status != ResultStatus.PUBLISHED.value
    ]
    if not newly_published:
        raise HTTPException(status.HTTP_409_CONFLICT, "成绩已发布，不能重复发布")

    previous_state = comp.state
    now = datetime.now(UTC)
    for r in newly_published:
        r.status = ResultStatus.PUBLISHED.value
        r.published_at = now

    # 首次发布时同步推进生命周期（RESULT_PENDING → RESULT_PUBLISHED）
    if comp.state == CompetitionState.RESULT_PENDING.value:
        comp.state = CompetitionState.RESULT_PUBLISHED.value

    await audit.record(
        session,
        action=AuditAction.PUBLISH,
        object_type="CompetitionResult",
        object_id=competition_id,
        actor=admin,
        before={"state": previous_state},
        after={
            "published": len(newly_published),
            "state": comp.state,
        },
    )
    for r in newly_published:
        member_ids = (
            await session.execute(
                select(TeamMember.user_id).where(TeamMember.team_id == r.team_id)
            )
        ).scalars().all()
        await notify_users(
            session,
            recipient_ids=member_ids,
            competition_id=competition_id,
            title=f"成绩已发布：{comp.title}",
            body=(
                f"队伍「{r.team_name}」最终得分 {r.final_score:.2f}，"
                f"第 {r.rank or '-'} 名，奖项：{r.award or '无'}。"
            ),
        )
    await session.flush()
    return [ResultOut.model_validate(r) for r in active_rows]


class WithdrawResultBody(BaseModel):
    reason: str = Field(min_length=4, max_length=500)


@router.post(
    "/competitions/{competition_id}/results/{result_id}/withdraw",
    response_model=ResultOut,
    summary="撤下已发布成绩（FR-020）",
)
async def withdraw_result(
    competition_id: str,
    result_id: str,
    payload: WithdrawResultBody,
    session: AsyncSession = Depends(get_session),
    admin: User = Depends(_admin),
) -> ResultOut:
    comp = await session.get(Competition, competition_id)
    if comp is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "赛事不存在")
    result = (
        await session.execute(
            select(CompetitionResult).where(
                CompetitionResult.id == result_id,
                CompetitionResult.competition_id == competition_id,
            )
        )
    ).scalar_one_or_none()
    if result is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "成绩记录不存在")
    if result.status != ResultStatus.PUBLISHED.value:
        raise HTTPException(status.HTTP_409_CONFLICT, "只有已发布成绩可以撤下")

    result.status = ResultStatus.WITHDRAWN.value
    await audit.record(
        session,
        action=AuditAction.UPDATE,
        object_type="CompetitionResult",
        object_id=result.id,
        actor=admin,
        before={"status": ResultStatus.PUBLISHED.value},
        after={"status": result.status},
        reason=payload.reason,
    )
    member_ids = (
        await session.execute(
            select(TeamMember.user_id).where(TeamMember.team_id == result.team_id)
        )
    ).scalars().all()
    await notify_users(
        session,
        recipient_ids=member_ids,
        competition_id=competition_id,
        title=f"成绩已撤下待复核：{comp.title}",
        body=f"队伍「{result.team_name}」的成绩已由管理员撤下，原因：{payload.reason}",
    )
    await session.flush()
    return ResultOut.model_validate(result)


@router.get(
    "/competitions/{competition_id}/results",
    response_model=list[ResultOut],
    summary="查看结果（FR-021）",
)
async def list_results(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> list[ResultOut]:
    # FR-021：结果与评语只对参赛方、指导教师与管理员开放；评审专家不查看
    if user.role not in (
        Role.ADMIN.value,
        Role.CAPTAIN.value,
        Role.MEMBER.value,
        Role.TEACHER.value,
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "当前角色无权查看成绩结果")
    stmt = select(CompetitionResult).where(CompetitionResult.competition_id == competition_id)
    if user.role != Role.ADMIN.value:
        stmt = stmt.where(CompetitionResult.status == ResultStatus.PUBLISHED.value)
    rows = (await session.execute(stmt.order_by(CompetitionResult.rank))).scalars().all()

    if user.role in (Role.CAPTAIN.value, Role.MEMBER.value, Role.TEACHER.value):
        # 参赛方只能看自己队伍的结果
        my_teams = {
            m.team_id
            for m in (
                await session.execute(select(TeamMember).where(TeamMember.user_id == user.id))
            ).scalars().all()
        }
        rows = [r for r in rows if r.team_id in my_teams]

    return await _serialize_results(session, competition_id, list(rows))


@router.get(
    "/competitions/{competition_id}/results/all",
    response_model=list[ResultOut],
    summary="完整榜单（仅管理员）",
)
async def list_all_results(
    competition_id: str,
    session: AsyncSession = Depends(get_session),
    _admin: User = Depends(_admin),
) -> list[ResultOut]:
    rows = (
        await session.execute(
            select(CompetitionResult)
            .where(CompetitionResult.competition_id == competition_id)
            .order_by(CompetitionResult.rank)
        )
    ).scalars().all()
    return await _serialize_results(session, competition_id, list(rows))
