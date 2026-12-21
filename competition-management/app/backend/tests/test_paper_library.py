"""论文库：赛事分类（2027 年起 5 类赛事）+ 论文入库 + 同赛事全部论文批量评级测试。"""

from __future__ import annotations

import pytest
from httpx import AsyncClient

EXPECTED_EVENT_NAMES = [
    "浙江树人学院校预赛6月",
    "浙江树人学院校决赛6月",
    "数模国赛9月",
    "数模国赛决赛10月",
    "数模美赛1月",
]


def _paper_md(topic: str) -> bytes:
    return (
        f"# {topic}\n\n"
        "一、摘要\n"
        f"本文围绕{topic}建立数学模型，采用层次分析法确定权重，并结合熵权法与TOPSIS进行综合评价，"
        "同时引入遗传算法与自适应大邻域搜索进行组合优化，对模型参数与迭代次数进行了灵敏度分析。\n\n"
        "二、问题重述\n"
        f"结合{topic}的实际数据，分析需求预测与资源配置问题，明确数据来源、预处理步骤与目标函数。\n\n"
        "三、模型建立\n"
        "记需求函数为 $d_t = a + b t$。\n"
        "调度成本为 $C = \\sum_i c_i x_i$。\n"
        "约束条件为 $x_i \\ge 0$。\n"
        "因此必须引入短时需求预测，并通过对比基准方法说明方法选择的合理性。\n\n"
        "四、模型求解与检验\n"
        "利用梯度下降与遗传算法迭代求解，给出误差精度指标 RMSE=0.12、MAE=0.09，"
        "并开展交叉验证、鲁棒性测试与敏感性分析，结果可复现。\n\n"
        "五、结论\n"
        "综上，模型在测试集上误差降低，具有良好泛化能力与推广价值。\n"
    ).encode("utf-8")


async def _events(client: AsyncClient, headers: dict[str, str]) -> list[dict]:
    resp = await client.get("/api/paper-library/events", headers=headers)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def test_events_seeded_from_2027_with_five_categories(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
) -> None:
    events = await _events(client, admin_headers)
    years = sorted({e["year"] for e in events})
    assert years == [2027, 2028, 2029, 2030, 2031]
    assert len(events) == 25

    names = [e["name"] for e in events if e["year"] == 2027]
    assert names == EXPECTED_EVENT_NAMES
    for event in events:
        assert event["title"] == f"{event['year']}年{event['name']}"
        assert event["paper_count"] == 0
        assert event["assessed_count"] == 0
    assert events[0]["title"] == "2027年浙江树人学院校预赛6月"

    # 幂等：重复读取不重复生成
    again = await _events(client, admin_headers)
    assert len(again) == 25

    # 仅管理员可管理论文库
    assert (
        await client.get("/api/paper-library/events", headers=captain_headers)
    ).status_code == 403


async def test_upload_collect_batch_assess_and_detail(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    events = await _events(client, admin_headers)
    event = events[0]
    eid = event["id"]

    # 1) 上传三篇论文到同一赛事：两篇可解析 Markdown + 一篇旧版 .doc（走规则兜底）
    uploaded_ids: list[str] = []
    for title, filename, content, mime in [
        ("队伍A-多目标优化", "team_a.md", _paper_md("城市康养资源配置"), "text/markdown"),
        ("队伍B-预测与调度", "team_b.md", _paper_md("共享单车潮汐调度"), "text/markdown"),
        ("队伍C-扫描件", "team_c.doc", b"legacy binary word document", "application/msword"),
    ]:
        resp = await client.post(
            f"/api/paper-library/events/{eid}/papers",
            files={"file": (filename, content, mime)},
            data={"title": title},
            headers=admin_headers,
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["title"] == title
        assert body["event_id"] == eid
        assert body["latest_assessment"] is None
        uploaded_ids.append(body["id"])

    # 同赛事重复上传相同内容 → 409；不同赛事允许收录同一篇论文
    dup = await client.post(
        f"/api/paper-library/events/{eid}/papers",
        files={"file": ("again.md", _paper_md("城市康养资源配置"), "text/markdown")},
        headers=admin_headers,
    )
    assert dup.status_code == 409

    other = events[1]
    cross = await client.post(
        f"/api/paper-library/events/{other['id']}/papers",
        files={"file": ("team_a_final.md", _paper_md("城市康养资源配置"), "text/markdown")},
        data={"title": "校决赛-队伍A"},
        headers=admin_headers,
    )
    assert cross.status_code == 201, cross.text

    # 2) 入库但尚未评级：按赛事分类列出
    listed = await client.get(
        f"/api/paper-library/events/{eid}/papers", headers=admin_headers
    )
    assert listed.status_code == 200, listed.text
    papers = listed.json()
    assert len(papers) == 3
    by_title = {p["title"]: p for p in papers}
    assert by_title["队伍A-多目标优化"]["parsed_chars"] > 100
    assert by_title["队伍A-多目标优化"]["parse_status"] == "PARSED"
    assert by_title["队伍C-扫描件"]["parse_status"] == "OCR_REQUIRED"
    assert by_title["队伍C-扫描件"]["parsed_chars"] == 0
    assert all(p["latest_assessment"] is None for p in papers)

    # 3) 同一赛事全部论文一起评级：每篇都给出结果
    batch = await client.post(
        f"/api/paper-library/events/{eid}/assess", headers=admin_headers
    )
    assert batch.status_code == 200, batch.text
    data = batch.json()
    assert data["event_title"] == "2027年浙江树人学院校预赛6月"
    assert data["total"] == 3
    assert data["newly_assessed"] == 3
    assert data["reused"] == 0
    assert data["failed"] == 0
    assert len(data["papers"]) == 3
    for paper in data["papers"]:
        summary = paper["latest_assessment"]
        assert summary is not None
        assert summary["status"] == "SUCCEEDED"
        assert summary["total_score"] is not None
        assert summary["grade"] in {"优秀", "良好", "中等", "及格", "不及格"}
        assert sum(g["weight"] for g in summary["groups"]) == 100.0
        assert len(summary["groups"]) == 4

    result_by_title = {p["title"]: p["latest_assessment"] for p in data["papers"]}
    good = result_by_title["队伍A-多目标优化"]
    assert good["evaluation_level"] == "L2"
    assert good["model_id"] == "heuristic-local-v1"
    scanned = result_by_title["队伍C-扫描件"]
    assert scanned["evaluation_level"] == "L1"
    assert scanned["confidence"] <= 0.35
    assert "兜底" in (scanned["level_reason"] or "")

    # 幂等：同样输入再次批量评级全部复用，不重复计算
    again = await client.post(
        f"/api/paper-library/events/{eid}/assess", headers=admin_headers
    )
    assert again.status_code == 200, again.text
    assert again.json()["newly_assessed"] == 0
    assert again.json()["reused"] == 3

    # 另一赛事尚未评级，说明按赛事隔离分类
    other_papers = (
        await client.get(
            f"/api/paper-library/events/{other['id']}/papers", headers=admin_headers
        )
    ).json()
    assert len(other_papers) == 1
    assert other_papers[0]["latest_assessment"] is None

    # 赛事统计回显：论文数与已评级数
    events_after = await _events(client, admin_headers)
    stat = next(e for e in events_after if e["id"] == eid)
    assert stat["paper_count"] == 3
    assert stat["assessed_count"] == 3

    # 4) 查看单篇论文完整结果：11 个二级指标 + 证据 + 两项辅助检测
    detail = await client.get(
        f"/api/paper-library/papers/{uploaded_ids[0]}", headers=admin_headers
    )
    assert detail.status_code == 200, detail.text
    detail_body = detail.json()
    assert detail_body["title"] == "队伍A-多目标优化"
    assert detail_body["event_title"] == "2027年浙江树人学院校预赛6月"
    assessment = detail_body["assessment"]
    assert assessment["authority"] == "ADVISORY"
    assert len(assessment["indicators"]) == 11
    assert all(ind["evidence"] for ind in assessment["indicators"])
    assert assessment["ai_trace"]["AI辅助程度等级"] in {
        "低辅助", "中等辅助", "较高辅助", "高风险辅助"
    }
    assert assessment["logic_fault"]["逻辑断层等级"] in {"低断层", "中等断层", "高断层"}
    assert isinstance(assessment["risk_flags"], list)

    # 5) 删除论文：留档与文件一起清理，赛事统计同步
    removed = await client.delete(
        f"/api/paper-library/papers/{uploaded_ids[2]}", headers=admin_headers
    )
    assert removed.status_code == 200, removed.text
    assert removed.json()["deleted"] is True
    assert (
        await client.get(
            f"/api/paper-library/papers/{uploaded_ids[2]}", headers=admin_headers
        )
    ).status_code == 404
    remaining = (
        await client.get(
            f"/api/paper-library/events/{eid}/papers", headers=admin_headers
        )
    ).json()
    assert len(remaining) == 2
    stat_after_delete = next(
        e for e in await _events(client, admin_headers) if e["id"] == eid
    )
    assert stat_after_delete["paper_count"] == 2
    assert stat_after_delete["assessed_count"] == 2


async def test_batch_assess_uses_current_model_and_validates_files(
    client: AsyncClient,
    admin_headers: dict[str, str],
    captain_headers: dict[str, str],
    monkeypatch,
) -> None:
    from app.core.config import settings
    from app.services import ai

    events = await _events(client, admin_headers)
    eid = events[3]["id"]

    # 仅管理员可上传/批量评级
    forbidden = await client.post(
        f"/api/paper-library/events/{eid}/papers",
        files={"file": ("a.md", _paper_md("越权上传"), "text/markdown")},
        headers=captain_headers,
    )
    assert forbidden.status_code == 403
    assert (
        await client.post(f"/api/paper-library/events/{eid}/assess", headers=captain_headers)
    ).status_code == 403

    # 扩展名/空文件校验
    bad_ext = await client.post(
        f"/api/paper-library/events/{eid}/papers",
        files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
        headers=admin_headers,
    )
    assert bad_ext.status_code == 415
    empty = await client.post(
        f"/api/paper-library/events/{eid}/papers",
        files={"file": ("empty.md", b"", "text/markdown")},
        headers=admin_headers,
    )
    assert empty.status_code == 400

    uploaded = await client.post(
        f"/api/paper-library/events/{eid}/papers",
        files={"file": ("nation.md", _paper_md("国赛论文"), "text/markdown")},
        headers=admin_headers,
    )
    assert uploaded.status_code == 201, uploaded.text
    paper_id = uploaded.json()["id"]

    # 切到本地模型 provider（替身），批量评级应记录 ollama:qwen3:8b 与真实总分
    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model_id", "")
    monkeypatch.setattr(settings, "ai_ollama_model", "qwen3:8b")

    async def fake_assess(self, *, text, rubric, flags):
        return ai.PreAssessment(
            dimensions=[
                ai.DimensionScore(
                    code=str(item["key"]),
                    score=80.0,
                    evidence=[ai.Evidence(page=1, quote=text[:20])],
                )
                for item in rubric
            ],
            confidence=0.86,
            risk_flags=flags,
        )

    monkeypatch.setattr(ai.OllamaProvider, "assess", fake_assess)

    batch = await client.post(
        f"/api/paper-library/events/{eid}/assess", headers=admin_headers
    )
    assert batch.status_code == 200, batch.text
    summary = batch.json()["papers"][0]["latest_assessment"]
    assert summary["model_id"] == "ollama:qwen3:8b"
    assert summary["total_score"] == pytest.approx(80.0)
    assert summary["grade"] == "良好"
    assert summary["confidence"] == pytest.approx(0.86)

    detail = (
        await client.get(f"/api/paper-library/papers/{paper_id}", headers=admin_headers)
    ).json()
    assert detail["assessment"]["model_id"] == "ollama:qwen3:8b"
    assert len(detail["assessment"]["indicators"]) == 11
    assert all(ind["score"] == 80.0 for ind in detail["assessment"]["indicators"])


async def test_missing_event_or_paper_returns_404(
    client: AsyncClient,
    admin_headers: dict[str, str],
) -> None:
    assert (
        await client.get("/api/paper-library/events/no-such-event/papers", headers=admin_headers)
    ).status_code == 404
    assert (
        await client.post("/api/paper-library/events/no-such-event/assess", headers=admin_headers)
    ).status_code == 404
    assert (
        await client.get("/api/paper-library/papers/no-such-paper", headers=admin_headers)
    ).status_code == 404
    assert (
        await client.delete("/api/paper-library/papers/no-such-paper", headers=admin_headers)
    ).status_code == 404
