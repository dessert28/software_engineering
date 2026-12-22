"""Pydantic v2 请求/响应模型。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.core.constants import (
    CompetitionState,
    EnrollmentStatus,
    ReviewTaskStatus,
    Role,
    SchoolReviewStatus,
    SubmissionStatus,
    TeamMemberRole,
)
from app.core.security import validate_password_strength


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ───────────────────────── 认证 ─────────────────────────
class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=6, max_length=128)


class RegisterRequest(BaseModel):
    """学生自助注册：只允许 CAPTAIN / MEMBER，特权角色由管理员创建。"""

    email: str = Field(min_length=5, max_length=255)
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=2, max_length=120)
    school: str | None = Field(default=None, max_length=200)
    role: Literal["CAPTAIN", "MEMBER"] = "CAPTAIN"

    @field_validator("email")
    @classmethod
    def _email_shape(cls, v: str) -> str:
        email = v.strip().lower()
        local, sep, domain = email.partition("@")
        if not sep or not local or "." not in domain or domain.startswith(".") or domain.endswith("."):
            raise ValueError("邮箱格式不正确")
        return email

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return v.strip()

    @field_validator("password")
    @classmethod
    def _password_strength(cls, v: str) -> str:
        validate_password_strength(v)
        return v


class UserOut(ORMModel):
    id: str
    email: str
    name: str
    role: Role
    school: str | None = None
    can_review: bool = True
    is_active: bool = True
    expertise: str | None = None


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    user: UserOut


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=16, max_length=200)


class LogoutRequest(BaseModel):
    refresh_token: str | None = Field(default=None, max_length=200)


# ───────────────────────── 赛事 ─────────────────────────
COMPETITION_TIME_FIELDS: tuple[str, ...] = (
    "registration_opens_at",
    "registration_closes_at",
    "submission_opens_at",
    "submission_closes_at",
    "review_closes_at",
    "result_publishes_at",
    "appeal_opens_at",
    "appeal_closes_at",
)

_TIME_LABELS: dict[str, str] = {
    "registration_opens_at": "报名开始时间",
    "registration_closes_at": "报名截止时间",
    "submission_opens_at": "提交开始时间",
    "submission_closes_at": "提交截止时间",
    "review_closes_at": "评审截止时间",
    "result_publishes_at": "结果发布时间",
    "appeal_opens_at": "申诉开始时间",
    "appeal_closes_at": "申诉截止时间",
}


def _norm_time(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(UTC).replace(tzinfo=None)


def validate_competition_times(values: dict[str, object]) -> None:
    """阶段内与相邻阶段时间校验：报名/提交/申诉窗口自身有序，评审与结果发布不倒挂。"""
    raw = {k: values.get(k) for k in COMPETITION_TIME_FIELDS}
    ts: dict[str, datetime] = {
        k: _norm_time(v) for k, v in raw.items() if isinstance(v, datetime)
    }

    def require_before(earlier: str, later: str) -> None:
        if earlier in ts and later in ts and ts[later] < ts[earlier]:
            raise ValueError(
                f"{_TIME_LABELS[later]}不能早于{_TIME_LABELS[earlier]}"
            )

    # 各窗口内部顺序（相等也视为冲突）
    for a, b in (
        ("registration_opens_at", "registration_closes_at"),
        ("submission_opens_at", "submission_closes_at"),
        ("appeal_opens_at", "appeal_closes_at"),
    ):
        if a in ts and b in ts and ts[b] <= ts[a]:
            raise ValueError(f"{_TIME_LABELS[b]}必须晚于{_TIME_LABELS[a]}")

    # 相邻阶段顺序：提交截止 → 评审截止 → 结果发布 → 申诉开始
    require_before("submission_closes_at", "review_closes_at")
    require_before("review_closes_at", "result_publishes_at")
    require_before("result_publishes_at", "appeal_opens_at")


def validate_team_size_range(min_size: int, max_size: int) -> None:
    if max_size < min_size:
        raise ValueError("max_team_size 不能小于 min_team_size")


class CompetitionCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    edition: str | None = Field(default=None, max_length=50)
    organizer: str | None = Field(default=None, max_length=200)
    description: str | None = None
    min_team_size: int = Field(default=1, ge=1, le=10)
    max_team_size: int = Field(default=3, ge=1, le=10)
    require_school_review: bool = False
    rule_profile_id: str | None = None
    registration_opens_at: datetime | None = None
    registration_closes_at: datetime | None = None
    submission_opens_at: datetime | None = None
    submission_closes_at: datetime | None = None
    review_closes_at: datetime | None = None
    result_publishes_at: datetime | None = None
    appeal_opens_at: datetime | None = None
    appeal_closes_at: datetime | None = None

    @model_validator(mode="after")
    def _time_order(self):
        validate_competition_times(self.model_dump())
        return self

    @field_validator("max_team_size")
    @classmethod
    def _size_order(cls, v: int, info) -> int:
        low = info.data.get("min_team_size", 1)
        if v < low:
            raise ValueError("max_team_size 不能小于 min_team_size")
        return v

    @field_validator("registration_closes_at")
    @classmethod
    def _reg_order(cls, v: datetime | None, info):
        opens = info.data.get("registration_opens_at")
        if v and opens and v <= opens:
            raise ValueError("报名截止时间必须晚于报名开始时间")
        return v

    @field_validator("submission_closes_at")
    @classmethod
    def _sub_order(cls, v: datetime | None, info):
        opens = info.data.get("submission_opens_at")
        if v and opens and v <= opens:
            raise ValueError("提交截止时间必须晚于提交开始时间")
        return v


class CompetitionUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    edition: str | None = None
    organizer: str | None = None
    description: str | None = None
    min_team_size: int | None = Field(default=None, ge=1, le=10)
    max_team_size: int | None = Field(default=None, ge=1, le=10)
    require_school_review: bool | None = None
    rule_profile_id: str | None = None
    registration_opens_at: datetime | None = None
    registration_closes_at: datetime | None = None
    submission_opens_at: datetime | None = None
    submission_closes_at: datetime | None = None
    review_closes_at: datetime | None = None
    result_publishes_at: datetime | None = None
    appeal_opens_at: datetime | None = None
    appeal_closes_at: datetime | None = None


class CompetitionOut(ORMModel):
    id: str
    title: str
    edition: str | None
    organizer: str | None
    description: str | None
    state: CompetitionState
    min_team_size: int
    max_team_size: int
    require_school_review: bool = False
    rule_profile_id: str | None = None
    registration_opens_at: datetime | None
    registration_closes_at: datetime | None
    submission_opens_at: datetime | None
    submission_closes_at: datetime | None
    review_closes_at: datetime | None
    result_publishes_at: datetime | None
    appeal_opens_at: datetime | None
    appeal_closes_at: datetime | None
    is_paused: bool = False
    paused_at: datetime | None = None
    pause_reason: str | None = None
    created_at: datetime


class TransitionRequest(BaseModel):
    target: CompetitionState
    reason: str | None = Field(default=None, max_length=500)


class TransitionOut(BaseModel):
    competition: CompetitionOut
    previous_state: CompetitionState
    allowed_next: list[CompetitionState]


# ───────────────────────── 公告 / 题目 ─────────────────────────
class AnnouncementCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=1)
    visible_to: str = "ALL"

    @field_validator("visible_to")
    @classmethod
    def _visibility(cls, v: str) -> str:
        raw = (v or "ALL").strip().upper()
        tokens = {t.strip() for t in raw.replace(";", ",").split(",") if t.strip()}
        allowed = {"ALL", "ADMIN", "JUDGE", "TEACHER", "CAPTAIN", "MEMBER", "STUDENT", "PARTICIPANTS"}
        unknown = tokens - allowed
        if not tokens or unknown:
            raise ValueError(
                "visible_to 只能是 ALL、角色代码或 STUDENT/PARTICIPANTS 的逗号组合"
            )
        return ",".join(sorted(tokens))


class AnnouncementOut(ORMModel):
    id: str
    competition_id: str
    title: str
    body: str
    visible_to: str
    is_withdrawn: bool
    created_at: datetime


class ProblemAttachmentOut(ORMModel):
    id: str
    problem_id: str
    display_name: str
    file_size: int
    mime_type: str | None = None
    created_at: datetime


class ProblemCreate(BaseModel):
    code: str = Field(min_length=1, max_length=20)
    title: str = Field(min_length=2, max_length=200)
    statement: str = ""
    is_published: bool = False


class ProblemUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    statement: str | None = None
    is_published: bool | None = None


class ProblemOut(ORMModel):
    id: str
    competition_id: str
    code: str
    title: str
    statement: str
    is_published: bool
    attachments: list[ProblemAttachmentOut] = []


# ───────────────────────── 队伍 / 报名 ─────────────────────────
class TeamCreate(BaseModel):
    competition_id: str
    name: str = Field(min_length=2, max_length=120)
    school: str | None = Field(default=None, max_length=200)


class TeamMemberAdd(BaseModel):
    user_id: str | None = None
    email: str | None = None
    name: str | None = None
    role_in_team: TeamMemberRole = TeamMemberRole.MEMBER
    contact: str | None = None


class TeamMemberOut(ORMModel):
    id: str
    user_id: str
    role_in_team: TeamMemberRole
    contact: str | None
    name: str | None = None
    email: str | None = None
    confirmed_at: datetime | None = None


class TeamOut(ORMModel):
    id: str
    name: str
    school: str | None
    competition_id: str
    invite_code: str
    members: list[TeamMemberOut] = []


class EnrollmentCreate(BaseModel):
    competition_id: str
    team_id: str


class EnrollmentReview(BaseModel):
    status: EnrollmentStatus
    comment: str | None = Field(default=None, max_length=1000)


class EnrollmentOut(ORMModel):
    id: str
    competition_id: str
    team_id: str
    status: EnrollmentStatus
    review_comment: str | None
    created_at: datetime
    team_name: str | None = None
    team_school: str | None = None


# ───────────────────────── 提交 ─────────────────────────
class VersionCreate(BaseModel):
    note: str | None = Field(default=None, max_length=500)
    # 可选：直接登记已上传 blob 的 md5（秒传场景）
    md5: str | None = Field(default=None, min_length=32, max_length=32)
    size_bytes: int | None = Field(default=None, ge=0)


class VersionOut(ORMModel):
    id: str
    submission_id: str
    version_no: int
    blob_id: str
    note: str | None
    created_at: datetime
    file_name: str | None = None
    file_size: int | None = None
    md5: str | None = None
    parse_status: str = "NOT_PARSED"
    parse_method: str | None = None
    parsed_chars: int = 0


class SubmissionOut(ORMModel):
    id: str
    enrollment_id: str
    status: SubmissionStatus
    current_version_id: str | None
    submitted_at: datetime | None
    school_review_status: SchoolReviewStatus = SchoolReviewStatus.NOT_SUBMITTED
    school_reviewed_version_id: str | None = None
    school_review_comment: str | None = None
    school_reviewed_by: str | None = None
    school_reviewed_at: datetime | None = None
    school_review_requested_at: datetime | None = None
    versions: list[VersionOut] = []


class AdminSubmissionItem(BaseModel):
    id: str
    enrollment_id: str
    team_id: str
    team_name: str
    team_school: str | None = None
    status: SubmissionStatus
    school_review_status: SchoolReviewStatus = SchoolReviewStatus.NOT_SUBMITTED
    school_review_comment: str | None = None
    version_count: int
    submitted_at: datetime | None = None


class SubmittedPaperOut(BaseModel):
    """教师/管理员/评审专家看到的「已正式提交论文」列表项。

    教师与管理员可见队伍/学校与文件名；评审专家仅见匿名编号，不含队伍身份信息。
    """

    submission_id: str
    paper_code: str
    version_id: str | None = None
    version_no: int | None = None
    file_name: str | None = None
    file_size: int | None = None
    parse_status: str | None = None
    submitted_at: datetime | None = None
    status: SubmissionStatus
    school_review_status: SchoolReviewStatus
    team_name: str | None = None
    team_school: str | None = None
    content_preview: str | None = None
    my_task_id: str | None = None
    my_task_status: str | None = None
    material_ref: str | None = None
    can_review: bool = False
    block_reason: str | None = None


class ReviewTaskClaim(BaseModel):
    competition_id: str
    submission_id: str


class SchoolReviewDecision(BaseModel):
    status: Literal["APPROVED", "REJECTED"]
    comment: str | None = Field(default=None, max_length=1000)


class SchoolReviewQueueItem(BaseModel):
    submission_id: str
    enrollment_id: str
    competition_id: str
    competition_title: str
    competition_state: str
    require_school_review: bool
    submission_closes_at: datetime | None = None
    team_id: str
    team_name: str
    team_school: str | None = None
    status: SubmissionStatus
    school_review_status: SchoolReviewStatus
    school_review_comment: str | None = None
    school_review_requested_at: datetime | None = None
    school_reviewed_at: datetime | None = None
    school_reviewed_by_name: str | None = None
    current_version_id: str | None = None
    current_version_no: int | None = None
    current_file_name: str | None = None
    current_file_size: int | None = None
    current_md5: str | None = None
    version_count: int = 0


# ───────────────────────── 评审 ─────────────────────────
class JudgeCreate(BaseModel):
    email: str
    name: str
    password: str = Field(min_length=6, max_length=128)
    school: str | None = None
    expertise: str | None = None


class ReviewTaskCreate(BaseModel):
    competition_id: str
    submission_id: str
    reviewer_id: str
    due_at: datetime | None = None


class ReviewTaskOut(ORMModel):
    id: str
    competition_id: str
    submission_id: str
    reviewer_id: str
    status: ReviewTaskStatus
    due_at: datetime | None
    material_ref: str
    reviewer_name: str | None = None
    reviewer_email: str | None = None


class AnonymousMaterial(BaseModel):
    """匿名材料视图：不含队伍、学校、指导教师、队员姓名。"""

    task_id: str
    competition_title: str
    problem_code: str
    version_no: int
    file_name: str | None
    file_size: int | None
    note: str | None
    rubric: list[dict[str, Any]]


class ScoreSubmit(BaseModel):
    dimension: dict[str, float]
    comment: str | None = Field(default=None, max_length=4000)

    @field_validator("dimension")
    @classmethod
    def _non_empty(cls, v: dict[str, float]) -> dict[str, float]:
        if not v:
            raise ValueError("维度分不能为空")
        for k, val in v.items():
            if not (0 <= val <= 100):
                raise ValueError(f"维度 {k} 的分数必须在 0～100 之间")
        return v


class ScoreOut(ORMModel):
    id: str
    task_id: str
    reviewer_id: str
    dimension_json: str
    total_score: float
    comment: str | None
    authority: str


class ReviewProgress(BaseModel):
    competition_id: str
    total_tasks: int
    submitted: int
    in_progress: int
    assigned: int
    overdue: int
    completion_rate: float


# ───────────────────────── 结果 ─────────────────────────
class ResultOut(ORMModel):
    id: str
    competition_id: str
    team_id: str
    team_name: str
    final_score: float
    rank: int | None
    award: str | None
    status: str
    review_count: int
    # 已发布结果向授权用户展示的专家评语（不暴露专家身份）
    comments: list[str] = []


class CalculateResponse(BaseModel):
    competition_id: str
    computed: int
    skipped: list[str] = []
    results: list[ResultOut] = []
    revision_no: int | None = None


# ───────────────────────── 审计 ─────────────────────────
class AuditOut(ORMModel):
    id: str
    action: str
    object_type: str
    object_id: str | None
    actor_email: str | None
    reason: str | None
    created_at: datetime
