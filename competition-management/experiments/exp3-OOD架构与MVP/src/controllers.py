"""表现层骨架：Controller 只做鉴权/参数校验与转发，不承载业务规则。

方法签名与 design_class_diagram.puml 中的 Controller 类一一对应。
"""

from __future__ import annotations

from datetime import datetime

from .model import (
    Competition,
    CompetitionState,
    ReviewTaskDTO,
    ScoreRecord,
    ScoreRecordDTO,
    Strategy,
    Submission,
    SubmissionDTO,
)
from .services import (
    AuditSink,
    ContractViolation,
    RulesService,
    ScoreService,
    SubmissionService,
)


class CompetitionController:
    def publish(self, competition: Competition, reason: str) -> CompetitionState:
        RulesService.validate_transition(competition.state, CompetitionState.REGISTRATION_OPEN, reason)
        competition.state = CompetitionState.REGISTRATION_OPEN
        return competition.state

    def archive(self, competition: Competition, reason: str) -> CompetitionState:
        RulesService.validate_transition(competition.state, CompetitionState.ARCHIVED, reason)
        competition.state = CompetitionState.ARCHIVED
        return competition.state

    def get(self, competition: Competition) -> Competition:
        return competition


class SubmissionController:
    def __init__(self) -> None:
        self._service = SubmissionService()

    def submit(
        self,
        submission: Submission,
        competition: Competition,
        version_id: str,
        operator: str,
        now: datetime,
        audit: AuditSink,
        operator_role: str = "CAPTAIN",
    ) -> SubmissionDTO:
        return self._service.submit(
            submission,
            competition,
            version_id,
            operator,
            now,
            audit,
            operator_role=operator_role,
        )


class ReviewController:
    @staticmethod
    def assign_task(
        task_id: str, material_ref: str, due_at: datetime | None
    ) -> ReviewTaskDTO:
        """骨架：回避/重复分配校验由 ReviewService.assign 承担（实验四补全）。"""
        return ReviewTaskDTO(task_id=task_id, material_ref=material_ref, due_at=due_at)

    @staticmethod
    def submit_score(
        task_id: str, scores: list[ScoreRecord], strategy: Strategy | str = Strategy.MEAN
    ) -> ScoreRecordDTO:
        total = ScoreService.aggregate(scores, strategy)
        return ScoreRecordDTO(
            task_id=task_id,
            total_score=total,
            authority=ScoreRecord().authority,
        )


class ResultController:
    @staticmethod
    def aggregate(scores: list[ScoreRecord], strategy: Strategy | str = Strategy.MEAN) -> float:
        return ScoreService.aggregate(scores, strategy)

    @staticmethod
    def publish(result_id: str) -> str:
        if not result_id:
            raise ContractViolation(400, "结果编号不能为空")
        return result_id
