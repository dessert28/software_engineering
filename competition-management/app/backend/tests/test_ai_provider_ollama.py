"""AI 预评级接入大模型（Ollama provider）单元测试。

全部用 httpx.MockTransport 模拟 Ollama 响应，不依赖本机真实模型：
覆盖提示词契约、思考链/代码围栏剥离、维度归一、证据落地、风险合并、异常拒绝与引擎状态。
"""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import settings
from app.core.constants import RUBRIC_ITEMS, RiskFlagCode
from app.services import ai

PAPER = (
    "摘要：本文针对城市交通流量预测问题，建立时间序列组合预测模型。\n"
    "模型建立：记 $y_t = a y_{t-1} + b$，采用最小二乘估计参数。\n"
    "模型求解：利用梯度下降迭代优化，图1给出了预测结果。\n"
)


def _l1_flags() -> list[ai.RiskFlag]:
    return [ai.RiskFlag(code=RiskFlagCode.FEW_FIGURES, detail="未识别到图表编号")]


def _valid_payload() -> dict[str, object]:
    return {
        "dimensions": [
            {
                "code": "MODELING",
                "score": 82,
                "evidence": [
                    {"page": 0, "quote": "记 $y_t = a y_{t-1} + b$，采用最小二乘估计参数。"}
                ],
            },
            {
                "code": "求解与验证",
                "score": 74,
                "evidence": [{"page": 1, "quote": "这句话在正文里根本不存在，是模型编造的引用"}],
            },
            {
                "code": "writing",
                "score": 70.5,
                "evidence": [{"page": 1, "quote": "摘要：本文针对城市交通流量预测问题"}],
            },
        ],
        "confidence": 0.78,
        "risk_flags": [{"code": "SPARSE_FORMULAS", "detail": "公式数量偏少"}],
    }


def _mock_transport(content: str, seen: list[dict[str, object]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/api/chat"
        seen.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"message": {"role": "assistant", "content": content}, "done": True},
        )

    return httpx.MockTransport(handler)


# ───────────────────── 输出后处理 ─────────────────────
def test_finalize_strips_think_and_fence_and_normalizes() -> None:
    content = (
        "<think>先看摘要，再看模型部分，最后输出 JSON。</think>\n"
        "```json\n" + json.dumps(_valid_payload(), ensure_ascii=False) + "\n```"
    )
    result = ai.finalize_pre_assessment(
        content, text=PAPER, rubric=RUBRIC_ITEMS, flags=_l1_flags()
    )

    # 大小写 / 中文标签都归一成评分细则的维度键，顺序保持模型输出顺序
    assert [d.code for d in result.dimensions] == ["modeling", "solving", "writing"]
    assert result.dimensions[0].score == 82
    assert result.dimensions[2].score == 70.5
    assert result.confidence == 0.78


def test_finalize_clamps_page_and_grounds_fabricated_quote() -> None:
    result = ai.finalize_pre_assessment(
        json.dumps(_valid_payload(), ensure_ascii=False),
        text=PAPER,
        rubric=RUBRIC_ITEMS,
        flags=_l1_flags(),
    )
    modeling, solving, writing = result.dimensions

    # 模型对纯文本返回 page=0 → 兜底为第 1 页；真实引用原样保留
    assert modeling.evidence[0].page == 1
    assert modeling.evidence[0].quote in PAPER
    assert writing.evidence[0].quote in PAPER

    # 编造的引用不采信：替换为正文中真实存在的片段
    assert "编造" not in solving.evidence[0].quote
    assert solving.evidence[0].quote in PAPER


def test_finalize_merges_l1_flags_with_model_flags() -> None:
    result = ai.finalize_pre_assessment(
        json.dumps(_valid_payload(), ensure_ascii=False),
        text=PAPER,
        rubric=RUBRIC_ITEMS,
        flags=_l1_flags(),
    )
    codes = [flag.code.value for flag in result.risk_flags]
    # L1 确定性风险必须保留，模型补充的合法风险码并入其后
    assert codes == ["FEW_FIGURES", "SPARSE_FORMULAS"]


@pytest.mark.parametrize(
    ("mutate", "error", "message"),
    [
        (
            lambda data: data["dimensions"].pop(),
            ValueError,
            "维度集合",
        ),
        (
            lambda data: data["dimensions"][0].update(code="unknown_dim"),
            ValueError,
            "未定义的维度键",
        ),
        (
            lambda data: data["dimensions"][1].update(code="modeling"),
            ValueError,
            "重复的维度键",
        ),
        (
            lambda data: data["dimensions"][0].update(score=150),
            ValidationError,
            "less_than_equal",
        ),
        (
            lambda data: data["dimensions"][0].update(evidence=[]),
            ValidationError,
            "too_short",
        ),
        (
            lambda data: data.update(risk_flags=[{"code": "NOT_A_CODE", "detail": "非法风险码"}]),
            ValidationError,
            "Input should be",
        ),
    ],
)
def test_finalize_rejects_contract_violations(mutate, error, message) -> None:
    payload = _valid_payload()
    mutate(payload)
    with pytest.raises(error, match=message):
        ai.finalize_pre_assessment(
            json.dumps(payload, ensure_ascii=False),
            text=PAPER,
            rubric=RUBRIC_ITEMS,
            flags=_l1_flags(),
        )


def test_finalize_rejects_non_json_content() -> None:
    with pytest.raises(ValueError):
        ai.finalize_pre_assessment(
            "我觉得这篇论文写得不错，给 80 分。", text=PAPER, rubric=RUBRIC_ITEMS, flags=_l1_flags()
        )


# ───────────────────── OllamaProvider ─────────────────────
async def test_ollama_provider_sends_contract_payload_and_parses() -> None:
    seen: list[dict[str, object]] = []
    transport = _mock_transport(
        "```json\n" + json.dumps(_valid_payload(), ensure_ascii=False) + "\n```", seen
    )
    provider = ai.OllamaProvider(
        "ollama:qwen3:8b",
        "http://127.0.0.1:11434/",
        "qwen3:8b",
        timeout=5.0,
        num_ctx=4096,
        max_input_chars=100,
        transport=transport,
    )
    result = await provider.assess(text=PAPER, rubric=RUBRIC_ITEMS, flags=_l1_flags())

    assert provider.model_id == "ollama:qwen3:8b"
    assert len(seen) == 1
    payload = seen[0]
    assert payload["model"] == "qwen3:8b"
    assert payload["stream"] is False
    assert payload["format"] == "json"
    assert payload["think"] is False
    assert payload["keep_alive"] == "10m"
    assert payload["options"]["temperature"] == 0
    assert payload["options"]["num_ctx"] == 4096
    assert [m["role"] for m in payload["messages"]] == ["system", "user"]
    # 正文按 AI_OLLAMA_MAX_INPUT_CHARS 截断后再送模型
    assert len(payload["messages"][1]["content"]) < len(PAPER) + 120
    assert [d.code for d in result.dimensions] == ["modeling", "solving", "writing"]
    assert "FEW_FIGURES" in [f.code.value for f in result.risk_flags]


async def test_ollama_provider_propagates_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "model runner crashed"})

    provider = ai.OllamaProvider(
        "ollama:qwen3:8b", "http://127.0.0.1:11434", "qwen3:8b", transport=httpx.MockTransport(handler)
    )
    with pytest.raises(httpx.HTTPStatusError):
        await provider.assess(text=PAPER, rubric=RUBRIC_ITEMS, flags=_l1_flags())


async def test_ollama_provider_list_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(
            200, json={"models": [{"name": "qwen3:8b"}, {"name": "deepseek-r1:7b"}]}
        )

    provider = ai.OllamaProvider(
        "ollama:qwen3:8b",
        "http://127.0.0.1:11434",
        "qwen3:8b",
        transport=httpx.MockTransport(handler),
    )
    assert await provider.list_models() == ["qwen3:8b", "deepseek-r1:7b"]


# ───────────────────── provider 装配与状态 ─────────────────────
def test_get_provider_ollama_resolves_model_id(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model_id", "")
    monkeypatch.setattr(settings, "ai_ollama_model", "qwen3:8b")

    provider = ai.get_provider()
    assert isinstance(provider, ai.OllamaProvider)
    assert provider.model_id == "ollama:qwen3:8b"
    assert settings.resolved_ai_model_id == "ollama:qwen3:8b"

    # 显式 AI_MODEL_ID 优先，便于灰度或对比评测时自定义留档标识
    monkeypatch.setattr(settings, "ai_model_id", "my-qwen-eval")
    assert ai.get_provider().model_id == "my-qwen-eval"


def test_get_provider_unknown_raises(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ai_provider", "ollama-typo")
    with pytest.raises(ValueError, match="未知的 AI_PROVIDER"):
        ai.get_provider()


async def test_provider_status_heuristic(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ai_provider", "heuristic")
    monkeypatch.setattr(settings, "ai_model_id", "")
    status = await ai.provider_status()
    assert status["provider"] == "heuristic"
    assert status["model_id"] == "heuristic-local-v1"
    assert status["reachable"] is True
    assert status["available_models"] == []


async def test_provider_status_ollama_online_and_missing_model(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model_id", "")
    monkeypatch.setattr(settings, "ai_ollama_model", "qwen3:8b")

    async def online(self: ai.OllamaProvider) -> list[str]:
        return ["qwen3:8b", "deepseek-r1:7b"]

    monkeypatch.setattr(ai.OllamaProvider, "list_models", online)
    status = await ai.provider_status()
    assert status["provider"] == "ollama"
    assert status["model_id"] == "ollama:qwen3:8b"
    assert status["reachable"] is True
    assert status["available_models"] == ["qwen3:8b", "deepseek-r1:7b"]
    assert "qwen3:8b 可用" in str(status["detail"])

    async def missing(self: ai.OllamaProvider) -> list[str]:
        return ["deepseek-r1:7b"]

    monkeypatch.setattr(ai.OllamaProvider, "list_models", missing)
    status = await ai.provider_status()
    assert status["reachable"] is False
    assert "ollama pull qwen3:8b" in str(status["detail"])


async def test_provider_status_ollama_unreachable(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ai_provider", "ollama")
    monkeypatch.setattr(settings, "ai_model_id", "")

    async def boom(self: ai.OllamaProvider) -> list[str]:
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(ai.OllamaProvider, "list_models", boom)
    status = await ai.provider_status()
    assert status["reachable"] is False
    assert "无法连接本机 Ollama" in str(status["detail"])


async def test_provider_status_unknown_provider(monkeypatch) -> None:
    monkeypatch.setattr(settings, "ai_provider", "bogus")
    status = await ai.provider_status()
    assert status["reachable"] is False
    assert "未知的 AI_PROVIDER" in str(status["detail"])
