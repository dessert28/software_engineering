"""论文库：按赛事分类收集论文，并对同一赛事全部论文批量评级。

赛事分类固定为每年 5 类（名称取自课程要求，自 2027 年起）：
浙江树人学院校预赛6月 / 浙江树人学院校决赛6月 / 数模国赛9月 / 数模国赛决赛10月 / 数模美赛1月。
评级复用 `ai.quick_assess_text` 的 4 个一级指标 / 11 个二级指标标准（含 AI 辅助痕迹与逻辑断层），
结果写入 `paper_library_assessments`，同一论文同一模型同一提示词同一输入哈希幂等复用。
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import (
    AIReviewStatus,
    CompetitionState,
    EvaluationLevel,
    ScoreAuthority,
)
from app.models import (
    Competition,
    PaperLibraryAssessment,
    PaperLibraryEvent,
    PaperLibraryPaper,
    RuleProfile,
    User,
)
from app.services import ai, audit

# (code, 赛事名称, 月份, 展示顺序)：名称按需求原样保留月份后缀
EVENT_TEMPLATES: list[dict[str, Any]] = [
    {"code": "school_prelim_june", "name": "浙江树人学院校预赛6月", "month": 6, "sort_order": 1},
    {"code": "school_final_june", "name": "浙江树人学院校决赛6月", "month": 6, "sort_order": 2},
    {"code": "national_sep", "name": "数模国赛9月", "month": 9, "sort_order": 3},
    {"code": "national_final_oct", "name": "数模国赛决赛10月", "month": 10, "sort_order": 4},
    {"code": "mcm_jan", "name": "数模美赛1月", "month": 1, "sort_order": 5},
]


def event_title(event: PaperLibraryEvent) -> str:
    """赛事展示名：2027年浙江树人学院校预赛6月。"""
    return f"{event.year}年{event.name}"


_ORGANIZERS = {
    "school_prelim_june": "浙江树人学院",
    "school_final_june": "浙江树人学院",
    "national_sep": "全国大学生数学建模竞赛组委会",
    "national_final_oct": "全国大学生数学建模竞赛组委会",
    "mcm_jan": "美国大学生数学建模竞赛组委会",
}


async def seed_paper_library_events(session: AsyncSession) -> int:
    """幂等生成 2027–2031 年（可配置）每年 5 类赛事档案，并补齐对应赛事业务记录。

    返回新增的论文库赛事数（不含赛事业务记录）。
    """
    start = int(settings.paper_library_start_year)
    end = max(start, int(settings.paper_library_end_year))
    existing_rows = (
        await session.execute(select(PaperLibraryEvent.year, PaperLibraryEvent.code))
    ).all()
    existing = {(int(year), str(code)) for year, code in existing_rows}
    created = 0
    for year in range(start, end + 1):
        for template in EVENT_TEMPLATES:
            code = str(template["code"])
            if (year, code) in existing:
                continue
            session.add(
                PaperLibraryEvent(
                    year=year,
                    code=code,
                    name=str(template["name"]),
                    month=int(template["month"]),
                    sort_order=int(template["sort_order"]),
                )
            )
            created += 1
    if created:
        await session.flush()
    await ensure_event_competitions(session)
    return created


def _shift_month(year: int, month: int, delta: int) -> tuple[int, int]:
    total = year * 12 + (month - 1) + delta
    return total // 12, total % 12 + 1


def event_schedule(year: int, month: int) -> dict[str, datetime]:
    """按赛事年月推导真实时间节点（UTC）：

    - 比赛开始：赛事月份的 1 日 08:00，持续 72 小时；
    - 报名开始：比赛开始前 2 个月（同月同日 00:00）；
    - 报名截止：比赛开始前一天 23:59:59；
    - 评审截止：提交截止后 14 天；成绩发布：评审截止后 7 天；申诉窗口 7 天。
    """
    start = datetime(year, month, 1, 8, 0, 0, tzinfo=UTC)
    ry, rm = _shift_month(year, month, -2)
    reg_open = datetime(ry, rm, 1, 0, 0, 0, tzinfo=UTC)
    reg_close = datetime(year, month, 1, 0, 0, 0, tzinfo=UTC) - timedelta(seconds=1)
    sub_close = start + timedelta(hours=72)
    review_close = sub_close + timedelta(days=14)
    result_at = review_close + timedelta(days=7)
    return {
        "registration_opens_at": reg_open,
        "registration_closes_at": reg_close,
        "submission_opens_at": start,
        "submission_closes_at": sub_close,
        "review_closes_at": review_close,
        "result_publishes_at": result_at,
        "appeal_opens_at": result_at,
        "appeal_closes_at": result_at + timedelta(days=7),
    }


async def ensure_event_competitions(session: AsyncSession) -> None:
    """为每个论文库赛事补齐对应的 Competition（报名/提交/校审/评阅都挂在赛事上）。

    幂等：按 title 复用已有赛事或复用已关联的 competition_id。5 类赛事均为
    SUBMISSION_OPEN + require_school_review，学生可建队提交、教师校审、专家评阅。
    """
    events = list(
        (
            await session.execute(
                select(PaperLibraryEvent).order_by(
                    PaperLibraryEvent.year, PaperLibraryEvent.sort_order
                )
            )
        )
        .scalars()
        .all()
    )
    if not events:
        return
    comp_ids = [e.competition_id for e in events if e.competition_id]
    alive_ids: set[str] = set()
    if comp_ids:
        alive_ids = set(
            (
                await session.execute(select(Competition.id).where(Competition.id.in_(comp_ids)))
            )
            .scalars()
            .all()
        )
    rule_id = (
        await session.execute(select(RuleProfile.id).order_by(RuleProfile.created_at))
    ).scalars().first()
    admin_id = (
        await session.execute(select(User.id).where(User.email == "admin@example.edu"))
    ).scalar_one_or_none()
    changed = False
    for event in events:
        title = event_title(event)
        sched = event_schedule(event.year, event.month)
        comp: Competition | None = None
        if event.competition_id in alive_ids:
            comp = await session.get(Competition, event.competition_id)
        if comp is None:
            comp = (
                await session.execute(select(Competition).where(Competition.title == title))
            ).scalars().first()
        if comp is None:
            comp = Competition(
                title=title,
                edition=f"{event.year} 年",
                organizer=_ORGANIZERS.get(event.code, "数学建模竞赛组委会"),
                description=(
                    f"{event.year} 年{event.name}：论文库评级赛事。学生以队伍为单位报名并提交论文，"
                    "教师完成提交前校审，评审专家双盲评阅，管理员可在论文库中统一做 AI 评级。"
                ),
                state=CompetitionState.SUBMISSION_OPEN.value,
                min_team_size=1,
                max_team_size=3,
                require_school_review=True,
                rule_profile_id=rule_id,
                created_by=admin_id,
                **sched,
            )
            session.add(comp)
            await session.flush()
            changed = True
        else:
            # 已存在的赛事按“比赛月开始、报名提前 2 个月、报名截止比赛前一天”的规则校准时间节点
            # SQLite 读回的时间无时区信息，统一去掉 tzinfo 再比较，避免每次读取都触发 UPDATE
            for field, value in sched.items():
                current = getattr(comp, field)
                cur_naive = current.replace(tzinfo=None) if current and current.tzinfo else current
                target_naive = value.replace(tzinfo=None) if value.tzinfo else value
                if cur_naive != target_naive:
                    setattr(comp, field, value)
                    changed = True
        if event.competition_id != comp.id:
            event.competition_id = comp.id
            alive_ids.add(comp.id)
            changed = True
    if changed:
        await session.flush()


async def is_event_competition(session: AsyncSession, competition_id: str) -> bool:
    """该赛事是否属于论文库 5 类评级赛事（自 2027 年每年一场）。"""
    row = (
        await session.execute(
            select(PaperLibraryEvent.id).where(PaperLibraryEvent.competition_id == competition_id)
        )
    ).first()
    return row is not None


async def ensure_events(session: AsyncSession) -> list[PaperLibraryEvent]:
    """读取全部论文库赛事（按年份、需求顺序排序）；若未生成先补齐。"""
    await seed_paper_library_events(session)
    return list(
        (
            await session.execute(
                select(PaperLibraryEvent).order_by(
                    PaperLibraryEvent.year, PaperLibraryEvent.sort_order
                )
            )
        )
        .scalars()
        .all()
    )


def input_hash(
    paper: PaperLibraryPaper, text: str, model_id: str, prompt_version: str
) -> str:
    payload = json.dumps(
        {
            "paper_id": paper.id,
            "md5": paper.md5,
            "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "model_id": model_id,
            "prompt_version": prompt_version,
            "rubric": "ai_rubric_v1",
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


async def latest_assessments(
    session: AsyncSession, paper_ids: list[str]
) -> dict[str, PaperLibraryAssessment]:
    """每篇论文取最新一条评级结果（按评估时间/创建时间倒序）。"""
    if not paper_ids:
        return {}
    rows = (
        await session.execute(
            select(PaperLibraryAssessment)
            .where(PaperLibraryAssessment.paper_id.in_(paper_ids))
            .order_by(
                PaperLibraryAssessment.assessed_at.desc(),
                PaperLibraryAssessment.created_at.desc(),
            )
        )
    ).scalars().all()
    latest: dict[str, PaperLibraryAssessment] = {}
    for row in rows:
        latest.setdefault(row.paper_id, row)
    return latest


async def event_counts(session: AsyncSession) -> tuple[dict[str, int], dict[str, int]]:
    """各赛事论文数与已出评级数（有 SUCCEEDED 结果的论文数）。"""
    paper_rows = (
        await session.execute(
            select(PaperLibraryPaper.event_id, func.count())
            .group_by(PaperLibraryPaper.event_id)
        )
    ).all()
    paper_counts = {str(eid): int(count) for eid, count in paper_rows}

    assessed_rows = (
        await session.execute(
            select(
                PaperLibraryAssessment.event_id,
                func.count(func.distinct(PaperLibraryAssessment.paper_id)),
            )
            .where(PaperLibraryAssessment.status == AIReviewStatus.SUCCEEDED.value)
            .group_by(PaperLibraryAssessment.event_id)
        )
    ).all()
    assessed_counts = {str(eid): int(count) for eid, count in assessed_rows}
    return paper_counts, assessed_counts


async def assess_event_papers(
    session: AsyncSession, event: PaperLibraryEvent, actor: User
) -> dict[str, int]:
    """对同一赛事的全部论文一起评级（逐篇调用当前模型/规则兜底），返回本次统计。"""
    papers = list(
        (
            await session.execute(
                select(PaperLibraryPaper)
                .where(PaperLibraryPaper.event_id == event.id)
                .order_by(PaperLibraryPaper.created_at, PaperLibraryPaper.id)
            )
        )
        .scalars()
        .all()
    )
    model_id = settings.resolved_ai_model_id
    prompt_version = settings.ai_prompt_version
    newly = reused = failed = 0

    for paper in papers:
        text = (paper.parsed_text or "")[:200_000]
        digest = input_hash(paper, text, model_id, prompt_version)
        existing = (
            await session.execute(
                select(PaperLibraryAssessment).where(
                    PaperLibraryAssessment.paper_id == paper.id,
                    PaperLibraryAssessment.model_id == model_id,
                    PaperLibraryAssessment.prompt_version == prompt_version,
                    PaperLibraryAssessment.input_hash == digest,
                )
            )
        ).scalar_one_or_none()

        # 幂等：L2 模型成功，或正文不可提取时已按 L1 规则兜底 → 直接复用
        already_final = existing is not None and existing.status == AIReviewStatus.SUCCEEDED.value and (
            existing.evaluation_level == EvaluationLevel.L2.value or not text.strip()
        )
        if already_final:
            reused += 1
            continue

        row = existing or PaperLibraryAssessment(
            paper_id=paper.id,
            event_id=event.id,
            model_id=model_id,
            prompt_version=prompt_version,
            input_hash=digest,
        )
        row.event_id = event.id
        row.authority = ScoreAuthority.ADVISORY.value
        try:
            result = await ai.quick_assess_text(
                text=text, original_name=paper.original_name, parse_note=paper.parse_reason
            )
        except Exception as exc:  # pragma: no cover - 兜底，不阻断同赛事其他论文
            failed += 1
            row.status = AIReviewStatus.FAILED.value
            row.total_score = None
            row.grade = None
            row.confidence = None
            row.level_reason = "评级过程异常，未生成结果"
            row.error_message = str(exc)[:500]
            row.assessed_at = datetime.now(UTC)
            if existing is None:
                session.add(row)
            await session.flush()
            continue

        row.status = str(result["status"])
        row.evaluation_level = str(result["evaluation_level"])
        row.total_score = float(result["total_score"])  # type: ignore[arg-type]
        row.grade = str(result["grade"])
        row.confidence = float(result["confidence"])  # type: ignore[arg-type]
        row.groups_json = json.dumps(result["groups"], ensure_ascii=False)
        row.indicators_json = json.dumps(result["indicators"], ensure_ascii=False)
        row.ai_trace_json = json.dumps(result["ai_trace"], ensure_ascii=False)
        row.logic_fault_json = json.dumps(result["logic_fault"], ensure_ascii=False)
        row.risk_flags_json = json.dumps(result["risk_flags"], ensure_ascii=False)
        row.features_json = json.dumps(result["features"], ensure_ascii=False)
        row.level_reason = result["level_reason"] if isinstance(result["level_reason"], str) else None
        row.error_message = result["error_message"] if isinstance(result["error_message"], str) else None
        row.assessed_at = datetime.now(UTC)
        if existing is None:
            session.add(row)
        newly += 1
        await session.flush()

    await audit.record(
        session,
        action="AI_ASSESS",
        object_type="PaperLibraryEvent",
        object_id=event.id,
        actor=actor,
        after={
            "event": event_title(event),
            "total": len(papers),
            "newly_assessed": newly,
            "reused": reused,
            "failed": failed,
            "model_id": model_id,
        },
        reason="论文库：同一赛事全部论文批量评级",
    )
    await session.flush()
    return {"total": len(papers), "newly_assessed": newly, "reused": reused, "failed": failed}
