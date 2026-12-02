"""领域枚举与最小数据形态（由设计类图人工修正后的骨架）。

只保留契约校验必需字段；完整实体与持久化模型见 app/backend/app/models.py。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum


class CompetitionState(str, Enum):
    DRAFT = "DRAFT"
    REGISTRATION_OPEN = "REGISTRATION_OPEN"
    REGISTRATION_CLOSED = "REGISTRATION_CLOSED"
    QUALIFICATION_REVIEW = "QUALIFICATION_REVIEW"
    RUNNING = "RUNNING"
    SUBMISSION_OPEN = "SUBMISSION_OPEN"
    SUBMISSION_CLOSED = "SUBMISSION_CLOSED"
    REVIEWING = "REVIEWING"
    RESULT_PENDING = "RESULT_PENDING"
    RESULT_PUBLISHED = "RESULT_PUBLISHED"
    APPEAL = "APPEAL"
    ARCHIVED = "ARCHIVED"


class SubmissionStatus(str, Enum):
    DRAFT = "DRAFT"
    SUBMITTED = "SUBMITTED"
    WITHDRAWN = "WITHDRAWN"
    LOCKED = "LOCKED"


class ReviewTaskStatus(str, Enum):
    ASSIGNED = "ASSIGNED"
    IN_PROGRESS = "IN_PROGRESS"
    SUBMITTED = "SUBMITTED"
    OVERDUE = "OVERDUE"
    REPLACED = "REPLACED"


class ScoreAuthority(str, Enum):
    HUMAN = "HUMAN"
    REVIEW = "REVIEW"
    ADVISORY = "ADVISORY"


class Strategy(str, Enum):
    MEAN = "MEAN"
    TRIMMED_MEAN = "TRIMMED_MEAN"
    MEDIAN = "MEDIAN"


STATE_TRANSITIONS: dict[CompetitionState, set[CompetitionState]] = {
    CompetitionState.DRAFT: {CompetitionState.REGISTRATION_OPEN},
    CompetitionState.REGISTRATION_OPEN: {CompetitionState.REGISTRATION_CLOSED},
    CompetitionState.REGISTRATION_CLOSED: {CompetitionState.QUALIFICATION_REVIEW},
    CompetitionState.QUALIFICATION_REVIEW: {CompetitionState.RUNNING},
    CompetitionState.RUNNING: {CompetitionState.SUBMISSION_OPEN},
    CompetitionState.SUBMISSION_OPEN: {CompetitionState.SUBMISSION_CLOSED},
    CompetitionState.SUBMISSION_CLOSED: {CompetitionState.REVIEWING},
    CompetitionState.REVIEWING: {CompetitionState.RESULT_PENDING},
    CompetitionState.RESULT_PENDING: {CompetitionState.RESULT_PUBLISHED},
    CompetitionState.RESULT_PUBLISHED: {CompetitionState.APPEAL},
    CompetitionState.APPEAL: {CompetitionState.ARCHIVED},
    CompetitionState.ARCHIVED: set(),
}

FORCE_ARCHIVE_SOURCES = {
    CompetitionState.DRAFT,
    CompetitionState.REGISTRATION_OPEN,
    CompetitionState.REGISTRATION_CLOSED,
}

TIE_TOLERANCE = 0.005


@dataclass
class Competition:
    """赛事（仅契约相关字段）。"""

    id: str
    state: CompetitionState = CompetitionState.DRAFT
    submission_opens_at: datetime | None = None
    submission_closes_at: datetime | None = None


@dataclass
class Submission:
    """提交记录；current_version_id 为 None 表示尚未上传版本。"""

    id: str
    current_version_id: str | None = None
    status: SubmissionStatus = SubmissionStatus.DRAFT
    submitted_at: datetime | None = None
    team_school: str | None = None


@dataclass(frozen=True)
class ReviewTask:
    task_id: str
    submission_id: str
    reviewer_id: str
    material_ref: str
    status: ReviewTaskStatus = ReviewTaskStatus.ASSIGNED
    due_at: datetime | None = None


@dataclass(frozen=True)
class ScoreRecord:
    """评分记录；authority=ADVISORY 的 AI 结果永不进入加权。"""

    total_score: float
    authority: ScoreAuthority = ScoreAuthority.HUMAN
    score_id: str = ""


@dataclass(frozen=True)
class SubmissionDTO:
    submission_id: str
    version_id: str
    status: SubmissionStatus
    submitted_at: datetime | None


@dataclass(frozen=True)
class ReviewTaskDTO:
    task_id: str
    material_ref: str
    due_at: datetime | None


@dataclass(frozen=True)
class ScoreRecordDTO:
    task_id: str
    total_score: float
    authority: ScoreAuthority
