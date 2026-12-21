"""FR-029~031 AI 预评级 / 确定性分流路由测试。

造数直接用 SessionLocal（参考 test_statistics.py），避免完整走赛事状态机；
文本版本通过 storage.put_bytes 落盘后建 BlobObject + SubmissionVersion，
保证 L1 能提取正文、命中风险标记并进入 L2 成功路径。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from httpx import AsyncClient
from sqlalchemy import select

from app.core.constants import (
    EnrollmentStatus,
    ReviewTaskStatus,
    ScoreAuthority,
    SubmissionStatus,
    TeamMemberRole,
)
from app.db.session import SessionLocal
from app.models import (
    AIReviewRecord,
    BlobObject,
    Competition,
    Enrollment,
    ReviewTask,
    ScoreRecord,
    Submission,
    SubmissionVersion,
    Team,
    TeamMember,
    User,
)
from app.services.storage import get_storage


def _paper_text() -> str:
    """300+ 字符可提取正文；无图表编号、无公式，必然命中 FEW_FIGURES 进入 L2。"""
    return (
        "摘要：本文针对城市交通流量预测问题，提出一种基于时间序列分析的组合预测模型，"
        "首先对原始采集数据进行清洗、缺失值填补与归一化处理，然后利用滑动窗口方法构造训练样本集。"
        "模型部分结合线性回归与残差修正策略，在保证计算效率的同时显著提升了预测精度。"
        "求解阶段采用梯度下降算法对参数进行迭代优化，并通过交叉验证确定最优超参数组合。"
        "结果分析表明，本方法在多个独立测试集上的平均绝对误差明显低于基线模型，"
        "具有良好的泛化能力与鲁棒性，能够适应不同城市道路网络的复杂场景。"
        "结论部分总结了本文的主要贡献，并指出后续可以从数据维度扩展与模型结构改进两个方向继续深入研究。"
    )


async def _make_blob(session, text: str, suffix: str) -> BlobObject:
    storage_key = f"ai-test-{uuid.uuid4().hex}-{suffix}.md"
    md5, size = get_storage().put_bytes(storage_key, text.encode("utf-8"))
    blob = BlobObject(
        md5=md5,
        size_bytes=size,
        storage_key=storage_key,
        original_name="paper.md",
        mime_type="text/markdown",
        ref_count=1,
    )
    session.add(blob)
    await session.flush()
    return blob


@pytest_asyncio.fixture
async def ai_data(client: AsyncClient) -> dict[str, str]:
    """1 赛事 / 1 队伍 / 1 已提交作品（带文本版本）/ 2 名评审任务与相差 20 分的终稿评分。"""
    async with SessionLocal() as session:
        comp = Competition(title="AI 预评级测试赛事", state="DRAFT")
        session.add(comp)
        await session.flush()

        team = Team(name="AI 测试一队", competition_id=comp.id)
        session.add(team)
        await session.flush()

        enr = Enrollment(
            competition_id=comp.id,
            team_id=team.id,
            status=EnrollmentStatus.APPROVED.value,
        )
        session.add(enr)
        await session.flush()

        # 引擎若补齐了 Submission.competition_id 冗余列，造数也一并写入以兼容两种实现
        sub_kwargs: dict[str, object] = {
            "enrollment_id": enr.id,
            "status": SubmissionStatus.SUBMITTED.value,
        }
        if hasattr(Submission, "competition_id"):
            sub_kwargs["competition_id"] = comp.id
        sub = Submission(**sub_kwargs)
        session.add(sub)
        await session.flush()

        blob = await _make_blob(session, _paper_text(), "v1")
        version = SubmissionVersion(
            submission_id=sub.id, version_no=1, blob_id=blob.id, note="初稿"
        )
        session.add(version)
        await session.flush()
        sub.current_version_id = version.id
        await session.flush()

        judge = (
            await session.execute(select(User).where(User.email == "judge@test.edu"))
        ).scalar_one()
        judge2 = (
            await session.execute(select(User).where(User.email == "judge2@test.edu"))
        ).scalar_one()

        task = ReviewTask(
            competition_id=comp.id,
            submission_id=sub.id,
            reviewer_id=judge.id,
            material_ref="ai-task-judge",
            status=ReviewTaskStatus.SUBMITTED.value,
        )
        other_task = ReviewTask(
            competition_id=comp.id,
            submission_id=sub.id,
            reviewer_id=judge2.id,
            material_ref="ai-task-judge2",
            status=ReviewTaskStatus.SUBMITTED.value,
        )
        session.add_all([task, other_task])
        await session.flush()

        session.add_all(
            [
                ScoreRecord(
                    task_id=task.id,
                    reviewer_id=judge.id,
                    dimension_json='{"modeling":90,"solving":90,"writing":90}',
                    total_score=90.0,
                    comment="模型完整，求解过程清晰，予以高分",
                    authority=ScoreAuthority.HUMAN.value,
                    is_final=True,
                ),
                ScoreRecord(
                    task_id=other_task.id,
                    reviewer_id=judge2.id,
                    dimension_json='{"modeling":70,"solving":70,"writing":70}',
                    total_score=70.0,
                    comment="结构尚可，细节仍需补充完善",
                    authority=ScoreAuthority.HUMAN.value,
                    is_final=True,
                ),
            ]
        )
        await session.commit()
        return {
            "competition_id": comp.id,
            "submission_id": sub.id,
            "version_id": version.id,
            "task_id": task.id,
            "other_task_id": other_task.id,
        }


# ───────────────────── 1. 批量评估 ─────────────────────
async def test_batch_assess_and_idempotent(
    client: AsyncClient,
    admin_headers: dict[str, str],
    ai_data: dict[str, str],
) -> None:
    url = f"/api/competitions/{ai_data['competition_id']}/ai/assess"

    first = await client.post(url, headers=admin_headers)
    assert first.status_code == 200, first.text
    summary = first.json()
    assert summary["total"] >= 1
    assert summary["succeeded"] >= 1
    assert summary["succeeded"] + summary["skipped"] + summary["failed"] == summary["total"]
    assert summary["records"], "应返回本次涉及的 AI 留档"
    assert all(r["authority"] == "ADVISORY" for r in summary["records"])
    assert all(r["version_id"] == ai_data["version_id"] for r in summary["records"])

    listed = await client.get(
        f"/api/competitions/{ai_data['competition_id']}/ai/assessments",
        headers=admin_headers,
    )
    assert listed.status_code == 200, listed.text
    count = len(listed.json())
    assert count >= 1

    # 重复评估：幂等复用，记录数不增加
    again = await client.post(url, headers=admin_headers)
    assert again.status_code == 200, again.text
    listed_again = await client.get(
        f"/api/competitions/{ai_data['competition_id']}/ai/assessments",
        headers=admin_headers,
    )
    assert len(listed_again.json()) == count


async def test_batch_assess_empty_competition(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    async with SessionLocal() as session:
        comp = Competition(title="空赛事", state="DRAFT")
        session.add(comp)
        await session.commit()
        cid = comp.id

    resp = await client.post(f"/api/competitions/{cid}/ai/assess", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert d["total"] == 0 and d["records"] == []


async def test_batch_assess_forbidden_for_captain(
    client: AsyncClient,
    captain_headers: dict[str, str],
    ai_data: dict[str, str],
) -> None:
    resp = await client.post(
        f"/api/competitions/{ai_data['competition_id']}/ai/assess",
        headers=captain_headers,
    )
    assert resp.status_code == 403


# ───────────────────── 2. 单作品评估 ─────────────────────
async def test_single_assessment_returns_score(
    client: AsyncClient,
    admin_headers: dict[str, str],
    ai_data: dict[str, str],
) -> None:
    resp = await client.post(
        f"/api/submissions/{ai_data['submission_id']}/ai-assessment",
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    d = resp.json()
    assert d["version_id"] == ai_data["version_id"]
    assert d["suggested_score"] is not None
    assert d["evaluation_level"] == "L2"
    assert d["status"] == "SUCCEEDED"
    assert d["authority"] == "ADVISORY"
    assert d["confidence"] is not None
    assert d["risk_flags"], "L1 应至少标记一个风险信号"


async def test_single_assessment_rejects_foreign_version(
    client: AsyncClient,
    admin_headers: dict[str, str],
    ai_data: dict[str, str],
) -> None:
    async with SessionLocal() as session:
        sub = Competition(title="另一赛事", state="DRAFT")
        session.add(sub)
        await session.flush()
        team = Team(name="另一队伍", competition_id=sub.id)
        session.add(team)
        await session.flush()
        enr = Enrollment(competition_id=sub.id, team_id=team.id)
        session.add(enr)
        await session.flush()
        kwargs: dict[str, object] = {"enrollment_id": enr.id}
        if hasattr(Submission, "competition_id"):
            kwargs["competition_id"] = sub.id
        other = Submission(**kwargs)
        session.add(other)
        await session.flush()
        blob = await _make_blob(session, _paper_text() + "\n补充说明：此为另一作品的独立正文。", "foreign")
        version = SubmissionVersion(
            submission_id=other.id, version_no=1, blob_id=blob.id
        )
        session.add(version)
        await session.commit()
        vid = version.id

    resp = await client.post(
        f"/api/submissions/{ai_data['submission_id']}/ai-assessment",
        params={"version_id": vid},
        headers=admin_headers,
    )
    assert resp.status_code == 400


# ───────────────────── 3. 专家端防锚定 ─────────────────────
async def test_judge_risk_flags_never_expose_score(
    client: AsyncClient,
    judge_headers: dict[str, str],
    admin_headers: dict[str, str],
    ai_data: dict[str, str],
) -> None:
    url = f"/api/review-tasks/{ai_data['task_id']}/ai-risk-flags"

    # 无 AI 记录时按纯人工流程提示
    before = await client.get(url, headers=judge_headers)
    assert before.status_code == 200, before.text
    assert before.json()["status"] == "NONE"
    assert before.json()["risk_flags"] == []
    assert before.json()["notice"] == "无 AI 参考，按人工评审流程进行"

    assess = await client.post(
        f"/api/submissions/{ai_data['submission_id']}/ai-assessment",
        headers=admin_headers,
    )
    assert assess.status_code == 200, assess.text

    after = await client.get(url, headers=judge_headers)
    assert after.status_code == 200, after.text
    body = after.json()
    # 防锚定纪律：以下三个字段及其字样绝对不能出现在专家端响应里
    text = after.text
    for banned in ("suggested_score", "confidence", "dimension_json"):
        assert banned not in body
        assert banned not in text
    assert body["task_id"] == ai_data["task_id"]
    assert body["status"] == "SUCCEEDED"
    assert len(body["risk_flags"]) >= 1
    assert all(set(flag) == {"code", "detail"} for flag in body["risk_flags"])


async def test_risk_flags_forbidden_for_other_judge_and_captain(
    client: AsyncClient,
    judge_headers: dict[str, str],
    captain_headers: dict[str, str],
    ai_data: dict[str, str],
) -> None:
    # 非本人任务
    other = await client.get(
        f"/api/review-tasks/{ai_data['other_task_id']}/ai-risk-flags",
        headers=judge_headers,
    )
    assert other.status_code == 403
    # 非评审角色
    captain = await client.get(
        f"/api/review-tasks/{ai_data['task_id']}/ai-risk-flags",
        headers=captain_headers,
    )
    assert captain.status_code == 403


# ───────────────────── 4. 确定性分流 ─────────────────────
async def test_escalation_score_gap_and_idempotent(
    client: AsyncClient,
    admin_headers: dict[str, str],
    ai_data: dict[str, str],
) -> None:
    url = f"/api/competitions/{ai_data['competition_id']}/ai/escalations/evaluate"

    first = await client.post(url, headers=admin_headers)
    assert first.status_code == 200, first.text
    codes = [row["rule_code"] for row in first.json()]
    assert "SCORE_GAP" in codes
    gap_row = next(row for row in first.json() if row["rule_code"] == "SCORE_GAP")
    assert gap_row["status"] == "OPEN"
    assert gap_row["submission_id"] == ai_data["submission_id"]
    assert gap_row["observed"]["gap"] == 20.0
    assert gap_row["thresholds"]["score_gap"] == 15.0

    # 同一作品同一规则只触发一次
    second = await client.post(url, headers=admin_headers)
    assert second.status_code == 200, second.text
    assert second.json() == []

    listed = await client.get(
        f"/api/competitions/{ai_data['competition_id']}/ai/escalations",
        headers=admin_headers,
    )
    assert listed.status_code == 200, listed.text
    assert any(row["rule_code"] == "SCORE_GAP" for row in listed.json())


async def test_handle_escalation_then_conflict(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
    ai_data: dict[str, str],
) -> None:
    evaluated = await client.post(
        f"/api/competitions/{ai_data['competition_id']}/ai/escalations/evaluate",
        headers=admin_headers,
    )
    assert evaluated.status_code == 200, evaluated.text
    row = next(r for r in evaluated.json() if r["rule_code"] == "SCORE_GAP")
    eid = row["id"]

    forbidden = await client.patch(
        f"/api/ai/escalations/{eid}",
        json={"status": "RESOLVED", "note": "由队长误操作"},
        headers=captain_headers,
    )
    assert forbidden.status_code == 403

    bad = await client.patch(
        f"/api/ai/escalations/{eid}",
        json={"status": "RESOLVED", "note": "短"},
        headers=admin_headers,
    )
    assert bad.status_code == 422

    ok = await client.patch(
        f"/api/ai/escalations/{eid}",
        json={"status": "RESOLVED", "note": "已追加第三位专家盲评"},
        headers=admin_headers,
    )
    assert ok.status_code == 200, ok.text
    d = ok.json()
    assert d["status"] == "RESOLVED"
    assert d["note"] == "已追加第三位专家盲评"
    assert d["handled_at"]

    conflict = await client.patch(
        f"/api/ai/escalations/{eid}",
        json={"status": "DISMISSED", "note": "重复处理请求"},
        headers=admin_headers,
    )
    assert conflict.status_code == 409

    filtered = await client.get(
        f"/api/competitions/{ai_data['competition_id']}/ai/escalations",
        params={"status": "RESOLVED"},
        headers=admin_headers,
    )
    assert filtered.status_code == 200, filtered.text
    assert [r["id"] for r in filtered.json()] == [eid]


# ───────────────────── 5. 状态过滤与 404 ─────────────────────
async def test_status_filters(
    client: AsyncClient,
    admin_headers: dict[str, str],
    ai_data: dict[str, str],
) -> None:
    assess_url = f"/api/competitions/{ai_data['competition_id']}/ai/assess"
    assert (await client.post(assess_url, headers=admin_headers)).status_code == 200
    listing = f"/api/competitions/{ai_data['competition_id']}/ai/assessments"

    succeeded = await client.get(listing, params={"status": "SUCCEEDED"}, headers=admin_headers)
    assert succeeded.status_code == 200, succeeded.text
    assert len(succeeded.json()) >= 1
    assert all(r["status"] == "SUCCEEDED" for r in succeeded.json())

    skipped = await client.get(listing, params={"status": "SKIPPED"}, headers=admin_headers)
    assert skipped.status_code == 200, skipped.text
    assert skipped.json() == []

    invalid = await client.get(listing, params={"status": "NOT_A_STATUS"}, headers=admin_headers)
    assert invalid.status_code == 422


async def test_missing_competition_returns_404(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    cid = "competition-that-does-not-exist"
    assert (await client.post(f"/api/competitions/{cid}/ai/assess", headers=admin_headers)).status_code == 404
    assert (await client.get(f"/api/competitions/{cid}/ai/assessments", headers=admin_headers)).status_code == 404
    assert (await client.post(f"/api/competitions/{cid}/ai/escalations/evaluate", headers=admin_headers)).status_code == 404
    assert (await client.get(f"/api/competitions/{cid}/ai/escalations", headers=admin_headers)).status_code == 404


async def test_missing_task_and_escalation_returns_404(
    client: AsyncClient,
    judge_headers: dict[str, str],
    admin_headers: dict[str, str],
) -> None:
    resp = await client.get(
        "/api/review-tasks/no-such-task/ai-risk-flags", headers=judge_headers
    )
    assert resp.status_code == 404
    patch = await client.patch(
        "/api/ai/escalations/no-such-escalation",
        json={"status": "RESOLVED", "note": "不存在的记录"},
        headers=admin_headers,
    )
    assert patch.status_code == 404


async def test_daily_budget_zero_uses_rule_fallback_score(
    client: AsyncClient,
    admin_headers: dict[str, str],
    ai_data: dict[str, str],
    monkeypatch,
) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "ai_daily_budget", 0)
    resp = await client.post(
        f"/api/competitions/{ai_data['competition_id']}/ai/assess",
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["total"] == 1 and data["succeeded"] == 1
    records = data["records"]
    assert records
    # 预算用尽不跳过：仍按 L1 规则兜底给出参考分，保证每篇都有评级结果
    assert all(r["status"] == "SUCCEEDED" for r in records)
    assert all(r["evaluation_level"] == "L1" for r in records)
    assert all(r["suggested_score"] is not None for r in records)
    assert all(r["confidence"] is not None and r["confidence"] <= 0.35 for r in records)
    assert all("预算已用尽" in (r["level_reason"] or "") for r in records)


# ───────────────────── 6. 本地 Ollama 模型接入 ─────────────────────
async def test_assess_with_ollama_provider_records_model_id(
    client: AsyncClient,
    admin_headers: dict[str, str],
    ai_data: dict[str, str],
    monkeypatch,
) -> None:
    from app.core.config import settings
    from app.services import ai

    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model_id", "")
    monkeypatch.setattr(settings, "ai_ollama_model", "qwen3:8b")

    async def fake_assess(self, *, text, rubric, flags):
        """替身模型：只验证装配与留档，不访问真实 Ollama；按 11 项二级指标各给 80 分。"""
        return ai.PreAssessment(
            dimensions=[
                ai.DimensionScore(
                    code=str(item["key"]),
                    score=80.0,
                    evidence=[ai.Evidence(page=1, quote=text[:20])],
                )
                for item in rubric
            ],
            confidence=0.72,
            risk_flags=flags,
        )

    monkeypatch.setattr(ai.OllamaProvider, "assess", fake_assess)

    resp = await client.post(
        f"/api/submissions/{ai_data['submission_id']}/ai-assessment",
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["model_id"] == "ollama:qwen3:8b"
    assert data["status"] == "SUCCEEDED"
    assert data["evaluation_level"] == "L2"
    assert data["authority"] == "ADVISORY"
    assert data["suggested_score"] == pytest.approx(80.0)
    assert data["grade"] == "良好"

    async with SessionLocal() as session:
        row = (
            await session.execute(
                select(AIReviewRecord).where(AIReviewRecord.id == data["id"])
            )
        ).scalar_one()
        assert row.model_id == "ollama:qwen3:8b"
        assert row.status == "SUCCEEDED"

    # 同一输入再次评估：命中幂等键直接复用，不重复调用模型
    calls = 0

    async def counting_assess(self, *, text, rubric, flags):
        nonlocal calls
        calls += 1
        return await fake_assess(self, text=text, rubric=rubric, flags=flags)

    monkeypatch.setattr(ai.OllamaProvider, "assess", counting_assess)
    again = await client.post(
        f"/api/submissions/{ai_data['submission_id']}/ai-assessment",
        headers=admin_headers,
    )
    assert again.status_code == 200, again.text
    assert again.json()["id"] == data["id"]
    assert calls == 0


async def test_ai_status_endpoint_reports_model_and_permissions(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
    monkeypatch,
) -> None:
    from app.core.config import settings
    from app.services import ai

    # 默认配置：离线启发式
    default = await client.get("/api/ai/status", headers=admin_headers)
    assert default.status_code == 200, default.text
    assert default.json()["provider"] == "heuristic"
    assert default.json()["model_id"] == "heuristic-local-v1"
    assert default.json()["reachable"] is True

    # 非管理员不可查看引擎状态
    forbidden = await client.get("/api/ai/status", headers=captain_headers)
    assert forbidden.status_code == 403

    # 切到 Ollama：返回实际模型标识与已安装模型清单
    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model_id", "")
    monkeypatch.setattr(settings, "ai_ollama_model", "qwen3:8b")

    async def fake_models(self) -> list[str]:
        return ["qwen3:8b", "deepseek-r1:7b"]

    monkeypatch.setattr(ai.OllamaProvider, "list_models", fake_models)

    resp = await client.get("/api/ai/status", headers=admin_headers)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["provider"] == "ollama"
    assert body["model_id"] == "ollama:qwen3:8b"
    assert body["reachable"] is True
    assert body["available_models"] == ["qwen3:8b", "deepseek-r1:7b"]
    assert body["prompt_version"]


# ───────────────────── 7. 每篇提交都必须有评级结果 ─────────────────────
def _clean_paper_text() -> str:
    """规范论文：7 个标准章节、图表与公式齐备、页数在 3~40 之间，L1 不会命中任何风险标记。"""
    paragraph = (
        "本文围绕城市共享单车潮汐调度问题展开分析，结合站点历史骑行数据建立需求预测与路径优化模型，"
        "并通过灵敏度分析检验参数扰动对调度成本的影响，结果显示所提方法能够有效降低高峰时段缺车率。"
    )
    body = (
        "一、摘要\n" + paragraph + "\n"
        "二、问题重述\n" + paragraph + "\n"
        "三、模型假设\n" + paragraph + "\n"
        "四、模型建立\n"
        "记需求函数为 $d_t = a + b t$。\n"
        "调度成本为 $C = \\sum_i c_i x_i$。\n"
        "约束条件为 $x_i \\ge 0$。\n"
        "图1 给出了需求预测曲线，图2 给出了调度路线示意。\n" + paragraph + "\n"
        "五、模型求解\n" + paragraph + "\n"
        "六、模型检验\n" + paragraph + "\n"
        "七、结论\n" + paragraph + "\n"
    )
    return body + paragraph * 40


async def _make_extra_submission(
    *, parse_status: str = "PARSED", with_text: bool = True
) -> dict[str, str]:
    """直接造一份已提交作品（用于边界场景）：可指定正文是否可提取。"""
    text = _clean_paper_text()
    async with SessionLocal() as session:
        comp = Competition(title=f"补评级测试赛事-{uuid.uuid4().hex[:6]}", state="DRAFT")
        session.add(comp)
        await session.flush()
        team = Team(name="补评级测试队", competition_id=comp.id)
        session.add(team)
        await session.flush()
        enr = Enrollment(
            competition_id=comp.id, team_id=team.id, status=EnrollmentStatus.APPROVED.value
        )
        session.add(enr)
        await session.flush()
        sub = Submission(enrollment_id=enr.id, status=SubmissionStatus.SUBMITTED.value)
        session.add(sub)
        await session.flush()
        blob = await _make_blob(session, text, "extra")
        version = SubmissionVersion(
            submission_id=sub.id,
            version_no=1,
            blob_id=blob.id,
            parsed_text=text if with_text else None,
            parse_status=parse_status,
        )
        session.add(version)
        await session.flush()
        sub.current_version_id = version.id
        await session.commit()
        return {
            "competition_id": comp.id,
            "submission_id": sub.id,
            "version_id": version.id,
        }


async def test_paper_without_risk_flags_still_gets_l2_rating(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    """旧逻辑下无风险标记会 SKIPPED 拿不到分数；现在必须照常进入 L2 给出参考分。"""
    data = await _make_extra_submission()
    resp = await client.post(
        f"/api/submissions/{data['submission_id']}/ai-assessment",
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "SUCCEEDED"
    assert body["evaluation_level"] == "L2"
    assert body["suggested_score"] is not None
    assert body["confidence"] is not None
    assert body["risk_flags"] == []
    assert "未发现风险标记" in (body["level_reason"] or "")


async def test_unextractable_paper_gets_rule_fallback_rating(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    """扫描件/待 OCR 作品正文暂不可提取：也要有 L1 规则兜底参考分，且标记 OCR_REQUIRED。"""
    data = await _make_extra_submission(parse_status="OCR_REQUIRED", with_text=False)
    resp = await client.post(
        f"/api/submissions/{data['submission_id']}/ai-assessment",
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "SUCCEEDED"
    assert body["evaluation_level"] == "L1"
    assert body["suggested_score"] is not None
    assert body["confidence"] is not None and body["confidence"] <= 0.35
    assert "兜底" in (body["level_reason"] or "")
    assert "OCR_REQUIRED" in [f["code"] for f in body["risk_flags"]]

    # 正文不可提取的兜底属于终态：重复调用幂等复用同一条记录
    again = await client.post(
        f"/api/submissions/{data['submission_id']}/ai-assessment",
        headers=admin_headers,
    )
    assert again.status_code == 200, again.text
    assert again.json()["id"] == body["id"]


async def test_llm_failure_falls_back_to_rule_score_then_retry_upgrades(
    client: AsyncClient,
    admin_headers: dict[str, str],
    ai_data: dict[str, str],
    monkeypatch,
) -> None:
    """模型调用失败不再写「无 AI 参考」：先给规则兜底分，模型恢复后重跑原地升级为 L2。"""
    import httpx

    from app.core.config import settings
    from app.services import ai

    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model_id", "")
    monkeypatch.setattr(settings, "ai_ollama_model", "qwen3:8b")

    async def broken_assess(self, *, text, rubric, flags):
        raise httpx.ConnectError("ollama is down")

    monkeypatch.setattr(ai.OllamaProvider, "assess", broken_assess)

    url = f"/api/submissions/{ai_data['submission_id']}/ai-assessment"
    first = await client.post(url, headers=admin_headers)
    assert first.status_code == 200, first.text
    degraded = first.json()
    assert degraded["status"] == "SUCCEEDED"
    assert degraded["evaluation_level"] == "L1"
    assert degraded["suggested_score"] is not None
    assert degraded["confidence"] is not None and degraded["confidence"] <= 0.45
    assert "兜底" in (degraded["level_reason"] or "")
    assert "模型调用失败" in (degraded["error_message"] or "")

    async def working_assess(self, *, text, rubric, flags):
        return ai.PreAssessment(
            dimensions=[
                ai.DimensionScore(
                    code=str(item["key"]),
                    score=80.0,
                    evidence=[ai.Evidence(page=1, quote=text[:20])],
                )
                for item in rubric
            ],
            confidence=0.75,
            risk_flags=flags,
        )

    monkeypatch.setattr(ai.OllamaProvider, "assess", working_assess)
    second = await client.post(url, headers=admin_headers)
    assert second.status_code == 200, second.text
    upgraded = second.json()
    assert upgraded["id"] == degraded["id"]
    assert upgraded["status"] == "SUCCEEDED"
    assert upgraded["evaluation_level"] == "L2"
    assert upgraded["suggested_score"] == pytest.approx(80.0)
    assert upgraded["error_message"] is None


async def test_submit_paper_automatically_creates_rating(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
) -> None:
    """任意赛事中队长正式提交论文，提交接口自动完成预评级，无需管理员手点。"""
    async with SessionLocal() as session:
        captain = (
            await session.execute(select(User).where(User.email == "captain@test.edu"))
        ).scalar_one()
        now = datetime.now(UTC)
        comp = Competition(
            title="自动预评级提交测试",
            state="SUBMISSION_OPEN",
            submission_opens_at=now - timedelta(days=1),
            submission_closes_at=now + timedelta(days=1),
        )
        session.add(comp)
        await session.flush()
        team = Team(name="自动评级测试队", competition_id=comp.id)
        session.add(team)
        await session.flush()
        session.add(
            TeamMember(
                team_id=team.id,
                user_id=captain.id,
                role_in_team=TeamMemberRole.CAPTAIN.value,
            )
        )
        enr = Enrollment(
            competition_id=comp.id, team_id=team.id, status=EnrollmentStatus.APPROVED.value
        )
        session.add(enr)
        await session.flush()
        sub = Submission(enrollment_id=enr.id, status=SubmissionStatus.DRAFT.value)
        session.add(sub)
        await session.flush()
        blob = await _make_blob(session, _paper_text(), "submit-auto")
        version = SubmissionVersion(submission_id=sub.id, version_no=1, blob_id=blob.id)
        session.add(version)
        await session.flush()
        sub.current_version_id = version.id
        await session.commit()
        comp_id, sub_id, version_id = comp.id, sub.id, version.id

    submitted = await client.post(f"/api/submissions/{sub_id}/submit", headers=captain_headers)
    assert submitted.status_code == 200, submitted.text

    listing = await client.get(
        f"/api/competitions/{comp_id}/ai/assessments", headers=admin_headers
    )
    assert listing.status_code == 200, listing.text
    rows = [r for r in listing.json() if r["version_id"] == version_id]
    assert len(rows) == 1
    assert rows[0]["status"] == "SUCCEEDED"
    assert rows[0]["suggested_score"] is not None
    assert rows[0]["evaluation_level"] == "L2"
    assert rows[0]["authority"] == "ADVISORY"


# ───────────────────── 8. 上传论文即时评级（11 项二级指标标准）─────────────────────
async def test_quick_assess_upload_markdown_returns_full_rubric_result(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    from app.services import ai_rubric

    content = _clean_paper_text().encode("utf-8")
    resp = await client.post(
        "/api/ai/quick-assess",
        files={"file": ("我的论文.md", content, "text/markdown")},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["filename"] == "我的论文.md"
    assert data["status"] == "SUCCEEDED"
    assert data["evaluation_level"] == "L2"
    assert data["model_id"] == "heuristic-local-v1"
    assert 0 <= data["total_score"] <= 100
    assert data["grade"] in {"优秀", "良好", "中等", "及格", "不及格"}

    # 4 个一级指标与权重按 题三.py：22 / 24 / 22 / 32
    assert [g["weight"] for g in data["groups"]] == [22.0, 24.0, 22.0, 32.0]
    assert [g["label"] for g in data["groups"]] == ["逻辑严密性", "方法合理性", "模型创新性", "结果有效性"]

    # 11 个二级指标齐备，权重合计 100，且每个指标都有证据片段
    indicators = data["indicators"]
    assert len(indicators) == 11
    assert [i["key"] for i in indicators] == [str(item["key"]) for item in ai_rubric.AI_RUBRIC_ITEMS]
    assert sum(i["weight"] for i in indicators) == pytest.approx(100.0)
    for ind in indicators:
        assert 0 <= ind["score"] <= 100
        assert ind["evidence"], f"指标 {ind['key']} 缺少证据"
        assert ind["evidence"][0]["quote"]

    # 总分 = 11 项加权；一级指标分 = 组内加权
    expected_total = sum(i["score"] * i["weight"] for i in indicators) / 100.0
    assert data["total_score"] == pytest.approx(expected_total, abs=0.02)
    group_map = ai_rubric.group_scores({i["key"]: i["score"] for i in indicators})
    for group in data["groups"]:
        assert group["score"] == pytest.approx(group_map[group["key"]], abs=0.01)

    # 两项辅助检测（题三.py）
    assert data["ai_trace"]["AI辅助程度等级"] in {"低辅助", "中等辅助", "较高辅助", "高风险辅助"}
    assert 0.0 <= data["ai_trace"]["AI辅助痕迹指数A"] <= 1.0
    assert data["logic_fault"]["逻辑断层等级"] in {"低断层", "中等断层", "高断层"}
    assert 0.0 <= data["logic_fault"]["逻辑断层指数D"] <= 1.0


async def test_quick_assess_upload_uses_current_llm_provider(
    client: AsyncClient,
    admin_headers: dict[str, str],
    monkeypatch,
) -> None:
    from app.core.config import settings
    from app.services import ai
    from app.services.ai_rubric import AI_RUBRIC_ITEMS

    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model_id", "")
    monkeypatch.setattr(settings, "ai_ollama_model", "qwen3:8b")

    scores = {str(item["key"]): 70.0 for item in AI_RUBRIC_ITEMS}
    scores["logic_connector_density"] = 90.0
    scores["validation_completeness"] = 95.0

    async def fake_assess(self, *, text, rubric, flags):
        return ai.PreAssessment(
            dimensions=[
                ai.DimensionScore(
                    code=str(item["key"]),
                    score=scores[str(item["key"])],
                    evidence=[ai.Evidence(page=1, quote=text[:20])],
                )
                for item in rubric
            ],
            confidence=0.88,
            risk_flags=flags,
        )

    monkeypatch.setattr(ai.OllamaProvider, "assess", fake_assess)

    resp = await client.post(
        "/api/ai/quick-assess",
        files={"file": ("论文.txt", _clean_paper_text().encode("utf-8"), "text/plain")},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["model_id"] == "ollama:qwen3:8b"
    assert data["evaluation_level"] == "L2"
    assert data["confidence"] == pytest.approx(0.88)
    expected_total = (
        sum(scores[str(item["key"])] * float(item["weight"]) for item in AI_RUBRIC_ITEMS) / 100.0
    )
    assert data["total_score"] == pytest.approx(expected_total, abs=0.02)
    by_key = {i["key"]: i for i in data["indicators"]}
    assert by_key["logic_connector_density"]["score"] == 90.0
    assert by_key["validation_completeness"]["score"] == 95.0
    assert by_key["consistency"]["score"] == 70.0


async def test_quick_assess_unextractable_file_still_gets_rule_score(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    resp = await client.post(
        "/api/ai/quick-assess",
        files={"file": ("扫描件.doc", b"legacy binary content", "application/msword")},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["status"] == "SUCCEEDED"
    assert data["evaluation_level"] == "L1"
    assert data["total_score"] > 0
    assert data["confidence"] <= 0.35
    assert "兜底" in (data["level_reason"] or "")
    assert "OCR_REQUIRED" in [f["code"] for f in data["risk_flags"]]
    assert len(data["indicators"]) == 11


async def test_quick_assess_permissions_and_file_validation(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
) -> None:
    content = "# 测试论文\n摘要：测试".encode()
    forbidden = await client.post(
        "/api/ai/quick-assess",
        files={"file": ("paper.md", content, "text/markdown")},
        headers=captain_headers,
    )
    assert forbidden.status_code == 403

    bad_ext = await client.post(
        "/api/ai/quick-assess",
        files={"file": ("paper.exe", b"MZ", "application/octet-stream")},
        headers=admin_headers,
    )
    assert bad_ext.status_code == 415

    empty = await client.post(
        "/api/ai/quick-assess",
        files={"file": ("empty.md", b"", "text/markdown")},
        headers=admin_headers,
    )
    assert empty.status_code == 400
