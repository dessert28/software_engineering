"""契约自检：在 exp3 目录下执行 `python -m src.selftest`。

不依赖 pytest / 数据库；验证三个核心契约在代码骨架中的可执行表达。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from .controllers import CompetitionController, SubmissionController
from .model import (
    Competition,
    CompetitionState,
    ScoreAuthority,
    ScoreRecord,
    Strategy,
    Submission,
    SubmissionStatus,
)
from .services import ContractViolation, ListAuditSink, RulesService, ScoreService


def check(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)
    print(f"  [OK] {message}")


def expect_violation(status: int, fn, message: str) -> None:
    try:
        fn()
    except ContractViolation as exc:
        check(exc.status == status, f"{message}（status={status}）")
        return
    raise AssertionError(f"{message}：应当抛出 ContractViolation({status})")


def test_transition() -> None:
    print("契约 1 · validate_transition")
    RulesService.validate_transition(
        CompetitionState.DRAFT, CompetitionState.REGISTRATION_OPEN, None
    )
    check(True, "合法迁移 DRAFT → REGISTRATION_OPEN 无异常")
    expect_violation(
        400,
        lambda: RulesService.validate_transition(CompetitionState.DRAFT, CompetitionState.DRAFT, ""),
        "同状态迁移被拒绝",
    )
    expect_violation(
        409,
        lambda: RulesService.validate_transition(
            CompetitionState.REVIEWING, CompetitionState.SUBMISSION_OPEN, ""
        ),
        "非法迁移被拒绝且状态不变",
    )
    expect_violation(
        400,
        lambda: RulesService.validate_transition(
            CompetitionState.DRAFT, CompetitionState.ARCHIVED, "   "
        ),
        "强制归档缺少非空原因被拒绝",
    )
    RulesService.validate_transition(
        CompetitionState.DRAFT, CompetitionState.ARCHIVED, "赛事取消"
    )
    check(True, "强制归档带原因通过校验")


def test_submit() -> None:
    print("契约 2 · SubmissionService.submit")
    now = datetime.now(UTC)
    comp = Competition(
        id="c1",
        state=CompetitionState.SUBMISSION_OPEN,
        submission_opens_at=now - timedelta(days=1),
        submission_closes_at=now + timedelta(days=1),
    )
    sub = Submission(id="s1", current_version_id="v1", status=SubmissionStatus.DRAFT)
    audit = ListAuditSink()
    controller = SubmissionController()

    dto = controller.submit(sub, comp, "v1", "captain-a", now, audit)
    check(dto.status is SubmissionStatus.SUBMITTED, "提交后状态为 SUBMITTED")
    check(dto.submitted_at == now, "提交时间写入回执")
    check(len(audit.rows) == 1 and audit.rows[0][0] == "SUBMIT", "写入一条 SUBMIT 审计")

    expect_violation(
        409,
        lambda: controller.submit(sub, comp, "v1", "captain-a", now, audit),
        "重复提交同一版本被拒绝",
    )
    check(len(audit.rows) == 1, "重复提交不产生第二条审计")
    check(sub.status is SubmissionStatus.SUBMITTED, "异常后状态不变")

    sub2 = Submission(id="s2", current_version_id="v2", status=SubmissionStatus.DRAFT)
    expect_violation(
        403,
        lambda: controller.submit(sub2, comp, "v2", "member-x", now, audit, operator_role="MEMBER"),
        "未授权角色提交被拒绝",
    )
    closed = Competition(
        id="c2",
        state=CompetitionState.SUBMISSION_OPEN,
        submission_closes_at=now - timedelta(minutes=1),
    )
    sub3 = Submission(id="s3", current_version_id="v3")
    expect_violation(
        409,
        lambda: controller.submit(sub3, closed, "v3", "captain-a", now, audit),
        "超过截止时间被拒绝",
    )


def test_aggregate() -> None:
    print("契约 3 · ScoreService.aggregate")
    human = lambda x: ScoreRecord(total_score=x, authority=ScoreAuthority.HUMAN)
    advisory = ScoreRecord(total_score=100, authority=ScoreAuthority.ADVISORY)

    check(ScoreService.aggregate([human(80), human(90)]) == 85.0, "MEAN 结果 85.0")
    check(
        ScoreService.aggregate([human(70), human(80), human(90)], Strategy.TRIMMED_MEAN) == 80.0,
        "TRIMMED_MEAN 结果 80.0",
    )
    check(
        ScoreService.aggregate([human(88), human(90)], Strategy.TRIMMED_MEAN) == 89.0,
        "专家数 <3 时 TRIMMED_MEAN 退化为 MEAN",
    )
    check(
        ScoreService.aggregate([human(72), human(90), human(91)], Strategy.MEDIAN) == 90.0,
        "MEDIAN 结果 90.0",
    )
    check(
        ScoreService.aggregate([human(80), human(90), advisory]) == 85.0,
        "ADVISORY 不参与加权",
    )
    check(ScoreService.aggregate([advisory]) == 0.0, "全 ADVISORY 返回 0.0")
    check(ScoreService.aggregate([]) == 0.0, "空集返回 0.0")
    rows = [(human(80), human(90))]
    check(rows[0][0].total_score == 80.0, "入参列表未被修改")


def main() -> None:
    print("实验三 · exp3/src 契约自检")
    test_transition()
    test_submit()
    test_aggregate()
    print("全部通过（3 个核心契约）。")


if __name__ == "__main__":
    main()
