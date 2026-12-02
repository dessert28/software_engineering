"""服务层骨架：三个核心契约的可执行表达（AI 生成 + 人工逐行修正）。

与 method_contracts.md 的对应关系：
  RulesService.validate_transition  → 契约 1
  SubmissionService.submit          → 契约 2
  ScoreService.aggregate            → 契约 3
"""

from __future__ import annotations

import statistics
from datetime import UTC, datetime
from typing import Protocol

from .model import (
    FORCE_ARCHIVE_SOURCES,
    STATE_TRANSITIONS,
    TIE_TOLERANCE,
    Competition,
    CompetitionState,
    ScoreAuthority,
    ScoreRecord,
    Strategy,
    Submission,
    SubmissionDTO,
    SubmissionStatus,
)


class ContractViolation(Exception):
    """契约前置条件不满足；status 对应 HTTP 语义（400/403/409）。"""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


class AuditSink(Protocol):
    def record(self, action: str, object_id: str, after: dict, reason: str = "") -> str: ...


class ListAuditSink:
    """演示用审计留痕：记录 (action, object_id, after, reason)。"""

    def __init__(self) -> None:
        self.rows: list[tuple[str, str, dict, str]] = []

    def record(self, action: str, object_id: str, after: dict, reason: str = "") -> str:
        self.rows.append((action, object_id, dict(after), reason))
        return str(len(self.rows))


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


class RulesService:
    """业务规则：状态机与提交时间窗。"""

    @staticmethod
    def allowed_next_states(current: CompetitionState) -> list[CompetitionState]:
        return sorted(STATE_TRANSITIONS.get(current, set()), key=lambda s: s.value)

    @staticmethod
    def validate_transition(
        current: CompetitionState, target: CompetitionState, reason: str | None
    ) -> None:
        if current == target:
            raise ContractViolation(400, f"赛事已处于 {target.value} 状态")
        if target in STATE_TRANSITIONS.get(current, set()):
            return
        if target is CompetitionState.ARCHIVED and current in FORCE_ARCHIVE_SOURCES:
            if reason is None or not reason.strip():
                raise ContractViolation(400, "强制归档必须在 reason 中说明原因")
            return  # 原因由调用方写入审计；本方法不修改入参、不修改状态
        raise ContractViolation(
            409,
            f"非法状态迁移：{current.value} → {target.value}；"
            + "允许：" + (", ".join(s.value for s in RulesService.allowed_next_states(current)) or "无"),
        )

    @staticmethod
    def is_submission_open(comp: Competition, now: datetime | None = None) -> bool:
        now = now or datetime.now(UTC)
        if comp.state is not CompetitionState.SUBMISSION_OPEN:
            return False
        if comp.submission_opens_at and now < _aware(comp.submission_opens_at):
            return False
        if comp.submission_closes_at and now > _aware(comp.submission_closes_at):
            return False
        return True

    @staticmethod
    def ensure_submittable(comp: Competition, submission: Submission, now: datetime | None) -> None:
        if submission.status in (SubmissionStatus.SUBMITTED, SubmissionStatus.LOCKED):
            raise ContractViolation(409, "作品已提交，如需修改请先撤回")
        if not RulesService.is_submission_open(comp, now):
            raise ContractViolation(409, "当前不在提交时间窗内")


class SubmissionService:
    """作品提交：状态变更 + 审计 + 回执。"""

    def submit(
        self,
        submission: Submission,
        competition: Competition,
        version_id: str,
        operator: str,
        now: datetime,
        audit: AuditSink,
        *,
        allowed_operators: tuple[str, ...] = ("CAPTAIN", "ADMIN"),
        operator_role: str = "CAPTAIN",
    ) -> SubmissionDTO:
        # pre: 授权队长或管理员
        if operator_role not in allowed_operators or not operator:
            raise ContractViolation(403, "只有授权队长或管理员可以提交")
        # pre: 存在当前版本（版本 ID 必须与请求的版本一致）
        if not submission.current_version_id or submission.current_version_id != version_id:
            raise ContractViolation(409, "尚未上传该版本，无法提交")
        # pre: 时间窗 + 状态
        RulesService.ensure_submittable(competition, submission, now)

        # post: 状态变更、时间戳、审计
        submission.status = SubmissionStatus.SUBMITTED
        submission.submitted_at = now
        audit.record(
            "SUBMIT",
            submission.id,
            {"version_id": version_id, "status": submission.status.value},
        )
        return SubmissionDTO(
            submission_id=submission.id,
            version_id=version_id,
            status=submission.status,
            submitted_at=submission.submitted_at,
        )


class ScoreService:
    """成绩汇总：排除 ADVISORY，按策略给出两位小数结果。"""

    @staticmethod
    def compute_total(dimension: dict[str, float], rubric: list[dict]) -> float:
        if not dimension:
            return 0.0
        weight_sum = 0.0
        acc = 0.0
        for item in rubric:
            key = str(item["key"])
            weight = float(item["weight"])
            if key in dimension:
                acc += float(dimension[key]) * weight
                weight_sum += weight
        return round(acc / weight_sum, 2) if weight_sum > 0 else 0.0

    @staticmethod
    def aggregate(scores: list[ScoreRecord], strategy: Strategy | str = Strategy.MEAN) -> float:
        # 注意：前置条件要求 HUMAN 记录 total_score ∈ [0,100]，本方法沿用现有实现，
        # 依赖评分提交端校验；二次防御性范围断言安排在实验四补齐（见 code_vs_contract.md）。
        values = [float(s.total_score) for s in scores if s.authority is not ScoreAuthority.ADVISORY]
        if not values:
            return 0.0
        strategy = Strategy(strategy)
        if strategy is Strategy.MEDIAN:
            return round(statistics.median(values), 2)
        if strategy is Strategy.TRIMMED_MEAN and len(values) >= 3:
            ordered = sorted(values)
            return round(sum(ordered[1:-1]) / len(ordered[1:-1]), 2)
        return round(sum(values) / len(values), 2)

    @staticmethod
    def assign_ranks(rows: list[tuple[str, float]]) -> dict[str, int]:
        """并列容差 0.005：分数相同共享名次，后续名次跳号。"""
        ordered = sorted(rows, key=lambda r: (-r[1], r[0]))
        ranks: dict[str, int] = {}
        last_score: float | None = None
        last_rank = 0
        for idx, (key, score) in enumerate(ordered, start=1):
            if last_score is not None and abs(score - last_score) < TIE_TOLERANCE:
                ranks[key] = last_rank
            else:
                ranks[key] = idx
                last_rank = idx
                last_score = score
        return ranks
