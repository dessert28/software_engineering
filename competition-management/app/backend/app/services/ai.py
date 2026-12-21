"""AI 预评级引擎：两级评估 + 确定性分流。

实现 docs/tech-stack/tech-stack-python.md §10 的六条原则：
1. AI 是路由器不是评委 —— 结果 authority 恒为 ADVISORY，永不进入成绩加权；
2. 边界判定用规则 —— 五条触发规则全部确定性，阈值取自 rule_profile；
3. 防锚定 —— 专家端只读风险标记，不暴露分数（由路由层保证）；
4. 可复现 —— (version_id, model_id, prompt_version, input_hash) 唯一键幂等；
5. 每篇都有结果 —— 已提交作品一律给出参考分：正文可提取的进 L2 深评（不再按风险标记跳过），
   正文暂不可提取、模型失败或预算用尽时按 L1 规则兜底给出参考分（非模型结论）；人工流程照常；
6. 输出强校验 —— Pydantic 校验失败不算模型结论，降级为规则兜底分，绝不把自由文本当结果。

L1 粗筛用规则提取轻量特征（章节齐备度/图表数/公式数/页数异常），覆盖全部版本；
L2 深评只在边界带与候选上跑。provider 可插拔：
- heuristic（默认）：离线启发式，保证无模型也能跑通全链路；
- ollama：本机 Ollama 模型（默认 qwen3:8b），结构化 JSON 输出，离线可跑；
- openai_compatible：任意 OpenAI 兼容端点，需配置 base_url/api_key/model_name。
所有 LLM 输出都必须经过同一套后处理（去思考链 → Pydantic 强校验 → 维度归一 → 证据落地 → 风险合并），
校验不通过或模型不可用时按 L1 规则兜底给出参考分（非模型结论），保证每篇作品都有评级结果。

评级标准（4 个一级指标 / 11 个二级指标 / 综合等级 / AI 辅助痕迹 / 逻辑断层）见 app/services/ai_rubric.py。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import math
import re
from datetime import UTC, datetime
from typing import Protocol

import httpx
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.constants import (
    DEFAULT_AI_MODEL_ID,
    DEFAULT_AI_RULE_VERSION,
    DEFAULT_AI_THRESHOLDS,
    AIReviewStatus,
    EscalationRuleCode,
    EscalationStatus,
    EvaluationLevel,
    ReviewTaskStatus,
    RiskFlagCode,
    ScoreAuthority,
)
from app.models import (
    AIReviewRecord,
    BlobObject,
    Competition,
    Enrollment,
    ReviewEscalation,
    ReviewTask,
    ScoreRecord,
    Submission,
    SubmissionVersion,
    User,
)
from app.services import ai_rubric, audit
from app.services.document_parse import parse_blob
from app.services.rules import compute_total

# ───────────────────── 结构化输出契约 ─────────────────────


class Evidence(BaseModel):
    page: int = Field(ge=1)
    quote: str = Field(min_length=4, max_length=300)


class DimensionScore(BaseModel):
    code: str = Field(min_length=1, max_length=40)
    score: float = Field(ge=0, le=100)
    evidence: list[Evidence] = Field(min_length=1)


class RiskFlag(BaseModel):
    code: RiskFlagCode
    detail: str = Field(min_length=2, max_length=300)


class PreAssessment(BaseModel):
    """L2 强校验契约：每条维度分必须有至少一处证据，无证据即判无效。"""

    dimensions: list[DimensionScore] = Field(min_length=1, max_length=20)
    confidence: float = Field(ge=0, le=1)
    risk_flags: list[RiskFlag] = Field(default_factory=list)


class L1Features(BaseModel):
    char_count: int = Field(ge=0)
    page_count: int = Field(ge=1)
    section_count: int = Field(ge=0)
    figure_count: int = Field(ge=0)
    formula_count: int = Field(ge=0)
    text_extractable: bool = True


# ───────────────────── L1 规则粗筛 ─────────────────────

_SECTION_RE = re.compile(
    r"(?:^|\n)\s*(?:[一二三四五六七八九十]+[、.．]|\d+[.．])\s*"
    r"(摘要|问题重述|问题分析|模型假设|符号说明|模型建立|模型求解|"
    r"模型检验|结果分析|模型评价|结论|参考文献|附录)"
)
_FIGURE_RE = re.compile(r"图\s*\d+|Figure\s*\d+", flags=re.IGNORECASE)
_FORMULA_RE = re.compile(r"\$[^$\n]+\$|^[^\n]{0,60}[=＝][^\n]{0,120}$", flags=re.MULTILINE)

def read_extractable_text(blob: BlobObject, max_chars: int = 200_000) -> str:
    """提取正文：纯文本 / DOCX / PDF；扫描件或解析失败返回空串并交人工核实。"""
    try:
        result = parse_blob(blob, max_chars=max_chars)
    except Exception:
        return ""
    if result.status == "PARSED":
        return result.text[:max_chars]
    return ""


def extract_l1(text: str, original_name: str | None = None) -> tuple[L1Features, list[RiskFlag]]:
    """纯规则粗筛，不调用任何模型。返回特征与风险标记清单。"""
    sections = set(_SECTION_RE.findall(text))
    figures = len(_FIGURE_RE.findall(text))
    formulas = len(_FORMULA_RE.findall(text))
    chars = len(text)
    pages = text.count("\f") + 1 if "\f" in text else max(1, math.ceil(chars / 1800))
    extractable = bool(text.strip())

    features = L1Features(
        char_count=chars,
        page_count=pages,
        section_count=len(sections),
        figure_count=figures,
        formula_count=formulas,
        text_extractable=extractable,
    )

    flags: list[RiskFlag] = []
    if not extractable:
        flags.append(
            RiskFlag(
                code=RiskFlagCode.OCR_REQUIRED,
                detail="文件为 PDF/DOCX 等格式，首版不解析正文，需人工核实结构完整性",
            )
        )
    else:
        if len(sections) < 4:
            flags.append(
                RiskFlag(code=RiskFlagCode.MISSING_SECTION, detail=f"仅识别到 {len(sections)} 个标准章节")
            )
        if figures == 0:
            flags.append(RiskFlag(code=RiskFlagCode.FEW_FIGURES, detail="未识别到图表编号"))
        if formulas < 2:
            flags.append(RiskFlag(code=RiskFlagCode.SPARSE_FORMULAS, detail="公式/等式数量偏少"))
        if pages < 3 or pages > 40:
            flags.append(RiskFlag(code=RiskFlagCode.PAGE_ANOMALY, detail=f"估算页数 {pages} 偏离常见区间"))
        if chars < 200:
            flags.append(RiskFlag(code=RiskFlagCode.UNUSUAL_LENGTH, detail="可提取正文过短"))
        elif chars > 60_000:
            flags.append(RiskFlag(code=RiskFlagCode.UNUSUAL_LENGTH, detail="可提取正文异常长"))
    return features, flags


# ───────────────────── 阈值与幂等 ─────────────────────


def resolve_thresholds(competition: Competition) -> tuple[dict[str, float], str]:
    """阈值来自 rule_profile.ai_thresholds，缺省回落到 constants，绝不写死在判断里。"""
    raw: dict[str, object] = {}
    profile = competition.rule_profile
    if profile is not None:
        try:
            data = json.loads(profile.rubric_json or "{}")
            if isinstance(data, dict) and isinstance(data.get("ai_thresholds"), dict):
                raw = data["ai_thresholds"]
        except json.JSONDecodeError:
            raw = {}

    merged = dict(DEFAULT_AI_THRESHOLDS)
    for key, value in raw.items():
        if key in merged:
            try:
                merged[key] = float(value)
            except (TypeError, ValueError):
                continue
    rule_version = str(raw.get("ai_rule_version") or settings.ai_rule_version or DEFAULT_AI_RULE_VERSION)
    return merged, rule_version


def compute_input_hash(
    version: SubmissionVersion,
    blob: BlobObject,
    text: str,
    prompt_version: str,
    rule_version: str,
    thresholds: dict[str, float],
) -> str:
    """输入指纹：文件字节、版本、提示词、规则版本、阈值任一变化都算新输入。"""
    payload = json.dumps(
        {
            "version_id": version.id,
            "version_no": version.version_no,
            "md5": blob.md5,
            "size": blob.size_bytes,
            "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
            "prompt_version": prompt_version,
            "rule_version": rule_version,
            "thresholds": thresholds,
        },
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def should_run_l2(
    features: L1Features, flags: list[RiskFlag], thresholds: dict[str, float]
) -> tuple[bool, str]:
    """L2 覆盖全部已提交作品：不再按风险标记数量或字数门槛跳过，保证每篇都有参考分。

    只有正文完全不可提取（如扫描件待 OCR）时才不调模型，由调用方按 L1 规则兜底给分。
    ``thresholds`` 保留参数仅为兼容旧版本 rule_profile 中的阈值键。
    """
    del thresholds
    if not features.text_extractable:
        return False, "正文暂不可提取（扫描件或解析失败），按 L1 规则兜底给出参考分（非模型结论）"
    if flags:
        return True, f"命中 {len(flags)} 个 L1 风险标记，进入 L2 结构化深评"
    return True, "L1 未发现风险标记，仍进入 L2 结构化深评（每篇作品都要有评级结果）"


# ───────────────────── LLM 提示词与输出后处理（各 provider 共用）─────────────────────

_DIM_KEYWORDS = {
    "logic_connector_density": "因此",
    "consistency": "假设",
    "method_fitness": "模型",
    "alternative_comparison": "对比",
    "parameter_reasonableness": "参数",
    "new_method_citation": "参考文献",
    "improvement_count": "改进",
    "combination_innovation": "结合",
    "validation_completeness": "检验",
    "error_accuracy": "误差",
    "result_reproducibility": "求解",
    "modeling": "模型",
    "solving": "求解",
    "writing": "摘要",
}
_THINK_RE = re.compile(r"<think>.*?</think>", flags=re.IGNORECASE | re.DOTALL)
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", flags=re.IGNORECASE | re.DOTALL)


def _build_l2_messages(
    *, text: str, rubric: list[dict[str, object]], flags: list[RiskFlag], max_chars: int
) -> list[dict[str, str]]:
    """L2 结构化深评提示词：把维度键、权重、指标说明、L1 风险码与输出契约放进 system，正文放 user。"""
    keys = [str(item["key"]) for item in rubric]
    rubric_lines = "\n".join(
        f"- {item['key']}（{item.get('label', item['key'])}，权重 {item.get('weight', 0)}）："
        f"{item.get('desc', '')}"
        for item in rubric
    )
    flag_codes = [flag.code.value for flag in flags]
    allowed_flags = "、".join(flag_codes) if flag_codes else "（无，返回空数组即可）"
    system = (
        "你是数学建模论文的预评级路由器，不是评委。只输出一个严格 JSON 对象，不要输出解释、推理过程或 Markdown。\n"
        '输出结构：{"dimensions":[{"code":"维度键","score":0到100的数字,'
        '"evidence":[{"page":不小于1的页码,"quote":"原文中真实存在的连续片段"}]}],'
        '"confidence":0到1的小数,"risk_flags":[{"code":"风险码","detail":"说明"}]}。\n'
        f"维度键必须且只能是以下 {len(keys)} 个，每个都必须给出维度分：\n{rubric_lines}\n"
        "每个维度至少给出一条 evidence，quote 必须逐字摘抄正文、不得改写或编造；"
        "只依据论文实际内容打分：有明确证据或数据才给高分，缺少相应内容要给低分。\n"
        f"risk_flags 的 code 只能从 {allowed_flags} 中选，可为空数组。\n"
        "不要输出最终成绩、奖项或申诉意见。"
    )
    user = (
        f"【L1 规则粗筛命中的风险标记】{allowed_flags}\n\n"
        f"【论文正文（节选）】\n{text[:max_chars]}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _clean_llm_content(content: str) -> str:
    """剥离推理模型的 <think> 思考段与 Markdown 代码围栏，只留 JSON 文本。"""
    text = content.strip()
    text = _THINK_RE.sub("", text).strip()
    match = _FENCE_RE.search(text)
    if match:
        text = match.group(1).strip()
    if not text.startswith("{"):
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    return text


def _normalize_dimensions(result: PreAssessment, rubric: list[dict[str, object]]) -> PreAssessment:
    """把模型返回的大小写/中文标签统一映射到评分细则维度键；缺项、多项、重复均判无效。"""
    by_key = {str(item["key"]): str(item["key"]) for item in rubric}
    by_label = {
        str(item.get("label", "")).strip(): str(item["key"])
        for item in rubric
        if str(item.get("label", "")).strip()
    }
    expected = set(by_key)
    normalized: list[DimensionScore] = []
    seen: set[str] = set()
    for dim in result.dimensions:
        raw = dim.code.strip()
        key = by_key.get(raw) or by_key.get(raw.lower()) or by_label.get(raw)
        if key is None:
            raise ValueError(f"LLM 返回了未定义的维度键：{raw}")
        if key in seen:
            raise ValueError(f"LLM 返回了重复的维度键：{key}")
        seen.add(key)
        normalized.append(dim.model_copy(update={"code": key}))
    if seen != expected:
        raise ValueError(f"LLM 返回的维度集合与评分细则不一致：缺少 {sorted(expected - seen)}")
    return result.model_copy(update={"dimensions": normalized})


def _ground_evidence(result: PreAssessment, text: str) -> PreAssessment:
    """证据落地校验：quote 必须在正文中逐字出现；模型编造或改写的引用不采信，按维度另取真实片段兜底。"""
    haystack = re.sub(r"\s+", "", text)
    dimensions: list[DimensionScore] = []
    for dim in result.dimensions:
        grounded: list[Evidence] = []
        for evidence in dim.evidence:
            quote = re.sub(r"\s+", "", evidence.quote)
            if quote and quote in haystack:
                grounded.append(evidence)
                continue
            grounded.append(_find_quote(text, _DIM_KEYWORDS.get(dim.code, dim.code)))
        dimensions.append(dim.model_copy(update={"evidence": grounded}))
    return result.model_copy(update={"dimensions": dimensions})


def _merge_risk_flags(result: PreAssessment, l1_flags: list[RiskFlag]) -> PreAssessment:
    """风险标记以确定性 L1 为准：保留全部 L1 标记，再并入模型给出的合法新增标记。"""
    merged = list(l1_flags)
    known = {flag.code for flag in merged}
    for flag in result.risk_flags:
        if flag.code not in known:
            known.add(flag.code)
            merged.append(flag)
    return result.model_copy(update={"risk_flags": merged})


def finalize_pre_assessment(
    content: str, *, text: str, rubric: list[dict[str, object]], flags: list[RiskFlag]
) -> PreAssessment:
    """LLM 输出统一后处理：去思考链 → JSON 解析 → Pydantic 强校验 → 维度归一 → 证据落地 → 风险合并。"""
    data = json.loads(_clean_llm_content(content))
    # 页码容错：模型对纯文本常返回 0，按第 1 页兜底；其余字段仍保持严格校验
    if isinstance(data, dict) and isinstance(data.get("dimensions"), list):
        for dim in data["dimensions"]:
            if not isinstance(dim, dict) or not isinstance(dim.get("evidence"), list):
                continue
            for evidence in dim["evidence"]:
                if isinstance(evidence, dict):
                    try:
                        evidence["page"] = max(1, int(evidence.get("page", 1) or 1))
                    except (TypeError, ValueError):
                        evidence["page"] = 1
    result = PreAssessment.model_validate(data)
    result = _normalize_dimensions(result, rubric)
    result = _ground_evidence(result, text)
    return _merge_risk_flags(result, flags)


# ───────────────────── Provider（可插拔）─────────────────────


class AIProvider(Protocol):
    model_id: str

    async def assess(
        self, *, text: str, rubric: list[dict[str, object]], flags: list[RiskFlag]
    ) -> PreAssessment: ...


def _find_quote(text: str, keyword: str, page_hint: int = 1) -> Evidence:
    """从正文里取一段真实证据并估算页码，避免模型编造引用。"""
    lines = [ln.strip() for ln in text.splitlines() if len(ln.strip()) >= 8]
    for line in lines:
        if keyword in line:
            return Evidence(page=page_hint, quote=line[:280])
    fallback = lines[0] if lines else "正文未识别到可用片段"
    return Evidence(page=page_hint, quote=fallback[:280])


class HeuristicProvider:
    """默认离线 provider：确定性启发式，保证无 LLM 也能跑通全链路。"""

    def __init__(self, model_id: str) -> None:
        self.model_id = model_id

    async def assess(
        self, *, text: str, rubric: list[dict[str, object]], flags: list[RiskFlag]
    ) -> PreAssessment:
        keys = [str(item["key"]) for item in rubric]
        features, _ = extract_l1(text)
        structure = min(features.section_count, 8)
        figure = min(features.figure_count, 8)
        penalty = min(len(flags), 6) * 3

        # 11 个二级指标按 ai_rubric 的规则启发式折算；旧三项维度保留兼容
        scores = ai_rubric.heuristic_indicator_scores(text)
        scores.setdefault("modeling", 58 + structure * 3 - penalty)
        scores.setdefault("solving", 56 + structure * 2 + figure * 2 - penalty)
        scores.setdefault("writing", 60 + min(features.char_count // 500, 20) + structure * 2 - penalty)
        dimensions = [
            DimensionScore(
                code=key,
                score=float(max(0.0, min(100.0, scores.get(key, 60.0) - penalty))),
                evidence=[_find_quote(text, _DIM_KEYWORDS.get(key, key))],
            )
            for key in keys
        ]
        confidence = round(max(0.1, min(0.95, 0.55 + structure * 0.04 + min(figure, 5) * 0.02)), 4)
        return PreAssessment(dimensions=dimensions, confidence=confidence, risk_flags=flags)


class OpenAICompatibleProvider:
    """可选 provider：OpenAI 兼容 chat/completions + response_format=json_object。

    返回内容统一走 finalize_pre_assessment；校验失败抛异常，由 assess_version 降级为规则兜底参考分。
    """

    def __init__(self, model_id: str, base_url: str, api_key: str, model_name: str) -> None:
        self.model_id = model_id
        self._base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._model_name = model_name

    async def assess(
        self, *, text: str, rubric: list[dict[str, object]], flags: list[RiskFlag]
    ) -> PreAssessment:
        messages = _build_l2_messages(text=text, rubric=rubric, flags=flags, max_chars=60_000)
        async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as http:
            response = await http.post(
                f"{self._base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json={
                    "model": self._model_name,
                    "temperature": 0,
                    "response_format": {"type": "json_object"},
                    "messages": messages,
                },
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        return finalize_pre_assessment(content, text=text, rubric=rubric, flags=flags)


class OllamaProvider:
    """本机 Ollama provider（默认 qwen3:8b）：/api/chat + format=json，关闭思考链，无需 API Key。

    - 请求带 ``think: false``：qwen3 等混合思考模型默认会先输出大段思考链，L2 只要结论；
    - ``keep_alive`` 让模型权重常驻显存，避免每篇论文都重新冷启动；
    - 返回内容走 ``finalize_pre_assessment`` 统一后处理，校验失败由 ``assess_version`` 降级为规则兜底参考分。
    """

    def __init__(
        self,
        model_id: str,
        base_url: str,
        model_name: str,
        *,
        timeout: float = 180.0,
        num_ctx: int = 8192,
        max_input_chars: int = 6000,
        num_predict: int = 900,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.model_id = model_id
        self._base_url = base_url.rstrip("/")
        self._model_name = model_name
        self._timeout = timeout
        self._num_ctx = num_ctx
        self._max_input_chars = max_input_chars
        self._num_predict = num_predict
        self._transport = transport

    async def assess(
        self, *, text: str, rubric: list[dict[str, object]], flags: list[RiskFlag]
    ) -> PreAssessment:
        payload = {
            "model": self._model_name,
            "stream": False,
            "format": "json",
            "think": False,
            "keep_alive": "10m",
            "options": {
                "temperature": 0,
                "seed": 42,
                "num_ctx": self._num_ctx,
                "num_predict": self._num_predict,
            },
            "messages": _build_l2_messages(
                text=text, rubric=rubric, flags=flags, max_chars=self._max_input_chars
            ),
        }
        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as http:
            response = await http.post(f"{self._base_url}/api/chat", json=payload)
            response.raise_for_status()
            content = response.json()["message"]["content"]
        return finalize_pre_assessment(content, text=text, rubric=rubric, flags=flags)

    async def list_models(self) -> list[str]:
        """列出 Ollama 已安装模型名，用于管理端状态展示。"""
        async with httpx.AsyncClient(timeout=5.0, transport=self._transport) as http:
            response = await http.get(f"{self._base_url}/api/tags")
            response.raise_for_status()
            data = response.json()
        return [
            str(item["name"])
            for item in data.get("models", [])
            if isinstance(item, dict) and item.get("name")
        ]


_ai_semaphore: asyncio.Semaphore | None = None
_ai_semaphore_loop: asyncio.AbstractEventLoop | None = None


def _get_ai_semaphore() -> asyncio.Semaphore:
    """限制并发 L2 调用；事件循环变化（测试每个用例新 loop）时重建。"""
    global _ai_semaphore, _ai_semaphore_loop
    loop = asyncio.get_running_loop()
    if _ai_semaphore is None or _ai_semaphore_loop is not loop:
        _ai_semaphore = asyncio.Semaphore(max(1, int(settings.ai_max_concurrency)))
        _ai_semaphore_loop = loop
    return _ai_semaphore


def get_provider() -> AIProvider:
    """按 AI_PROVIDER 构造 provider；未知取值直接报错，避免拼写错误被静默降级成启发式。"""
    provider = settings.ai_provider.strip().lower()
    if provider == "ollama":
        if not (settings.ai_ollama_base_url and settings.ai_ollama_model):
            raise ValueError("AI_PROVIDER=ollama 需配置 AI_OLLAMA_BASE_URL/AI_OLLAMA_MODEL")
        return OllamaProvider(
            settings.resolved_ai_model_id,
            settings.ai_ollama_base_url,
            settings.ai_ollama_model,
            timeout=settings.ai_ollama_timeout_seconds,
            num_ctx=settings.ai_ollama_num_ctx,
            max_input_chars=settings.ai_ollama_max_input_chars,
            num_predict=settings.ai_ollama_num_predict,
        )
    if provider == "openai_compatible":
        if not (settings.ai_base_url and settings.ai_api_key and settings.ai_model_name):
            raise ValueError("AI_PROVIDER=openai_compatible 需配置 AI_BASE_URL/AI_API_KEY/AI_MODEL_NAME")
        return OpenAICompatibleProvider(
            settings.resolved_ai_model_id,
            settings.ai_base_url,
            settings.ai_api_key,
            settings.ai_model_name,
        )
    if provider == "heuristic":
        return HeuristicProvider(settings.resolved_ai_model_id)
    raise ValueError(
        f"未知的 AI_PROVIDER：{settings.ai_provider}（可选 heuristic / ollama / openai_compatible）"
    )


def _ollama_model_ready(models: list[str], model_name: str) -> bool:
    """Ollama 列表里可能带 :latest 等标签，未写标签的配置按同名前缀也算已安装。"""
    if model_name in models:
        return True
    if ":" not in model_name:
        return any(name.split(":", 1)[0] == model_name for name in models)
    return False


async def provider_status() -> dict[str, object]:
    """当前 AI 引擎配置与可用性，管理端用来展示「这次用的是哪个模型」。"""
    status: dict[str, object] = {
        "provider": settings.ai_provider,
        "model_id": settings.resolved_ai_model_id,
        "prompt_version": settings.ai_prompt_version,
        "reachable": True,
        "available_models": [],
        "detail": "",
    }
    try:
        provider = get_provider()
    except ValueError as exc:
        status["reachable"] = False
        status["detail"] = str(exc)
        return status

    if isinstance(provider, HeuristicProvider):
        status["detail"] = "离线启发式规则（不调用大模型），结果确定、无外部依赖"
        return status
    if isinstance(provider, OllamaProvider):
        try:
            models = await provider.list_models()
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            status["reachable"] = False
            status["detail"] = f"无法连接本机 Ollama（{settings.ai_ollama_base_url}）：{exc}"[:300]
            return status
        status["available_models"] = models
        if _ollama_model_ready(models, settings.ai_ollama_model):
            status["detail"] = f"本机 Ollama 模型 {settings.ai_ollama_model} 可用"
        else:
            status["reachable"] = False
            status["detail"] = (
                f"Ollama 已启动，但未找到模型 {settings.ai_ollama_model}；"
                f"可执行 ollama pull {settings.ai_ollama_model}"
            )
        return status
    status["detail"] = "OpenAI 兼容端点（调用失败时按 L1 规则兜底给出参考分）"
    return status


# ───────────────────── 主流程：预评级 ─────────────────────


async def assess_version(
    session: AsyncSession,
    version_id: str,
    competition: Competition,
    actor: User,
    *,
    provider: AIProvider | None = None,
) -> AIReviewRecord:
    """对单个版本做 L1→L2 预评级，幂等复用；任何情况下都尽量给出参考分，不向调用方抛模型异常。

    - 正文可提取：一律调用当前 provider 做 L2 深评（不再按风险标记/字数跳过）；
    - 正文不可提取、模型调用/校验失败或预算用尽：按 L1 规则兜底给出参考分（evaluation_level=L1，
      低置信度，level_reason 说明原因），保证每篇已提交作品都有评级结果；
    - 仅 L2 模型成功或「正文不可提取的规则兜底」视为终态直接复用；模型失败的 L1 兜底记录下次会重试升级。

    ``provider`` 显式传入时覆盖全局配置（种子演示数据固定用启发式，避免启动时调用真实模型）；
    model_id 与幂等键随实际 provider 走，不同模型的评估结果各自留档、互不覆盖。
    """
    model_id = provider.model_id if provider is not None else settings.resolved_ai_model_id
    version = await session.get(SubmissionVersion, version_id)
    if version is None:
        raise LookupError("版本不存在")
    blob = await session.get(BlobObject, version.blob_id)
    if blob is None:
        raise LookupError("文件对象不存在")

    # AI 预评级固定采用课程评级标准（4 个一级指标 / 11 个二级指标），不跟随人工评分细则
    rubric = ai_rubric.AI_RUBRIC_ITEMS
    thresholds, rule_version = resolve_thresholds(competition)
    prompt_version = settings.ai_prompt_version
    if version.parsed_text:
        text = version.parsed_text[:200_000]
    elif version.parse_status in ("OCR_REQUIRED", "FAILED", "UNSUPPORTED"):
        text = ""
    else:
        text = read_extractable_text(blob)
    features, flags = extract_l1(text, blob.original_name)
    run_l2, reason = should_run_l2(features, flags, thresholds)
    input_hash = compute_input_hash(version, blob, text, prompt_version, rule_version, thresholds)

    existing = (
        await session.execute(
            select(AIReviewRecord).where(
                AIReviewRecord.version_id == version_id,
                AIReviewRecord.model_id == model_id,
                AIReviewRecord.prompt_version == prompt_version,
                AIReviewRecord.input_hash == input_hash,
            )
        )
    ).scalar_one_or_none()
    # 幂等：模型深评成功，或正文不可提取时已按规则兜底 → 直接复用；旧 SKIPPED/FAILED/模型失败的兜底会重算
    already_final = (
        existing is not None
        and existing.status == AIReviewStatus.SUCCEEDED.value
        and (existing.evaluation_level == EvaluationLevel.L2.value or not run_l2)
    )
    if already_final and existing is not None:
        return existing

    record = existing or AIReviewRecord(
        version_id=version_id,
        model_id=model_id,
        prompt_version=prompt_version,
        input_hash=input_hash,
    )
    record.authority = ScoreAuthority.ADVISORY.value
    record.rule_version = rule_version
    record.features_json = features.model_dump_json()
    record.risk_flags_json = json.dumps([f.model_dump(mode="json") for f in flags], ensure_ascii=False)
    record.evaluation_level = EvaluationLevel.L1.value
    record.status = AIReviewStatus.PENDING.value
    record.error_message = None
    if existing is None:
        session.add(record)

    def _store(assessment: PreAssessment, level: EvaluationLevel) -> None:
        record.suggested_score = compute_total(
            {d.code: d.score for d in assessment.dimensions}, rubric
        )
        record.confidence = assessment.confidence
        record.dimension_json = json.dumps(
            [d.model_dump(mode="json") for d in assessment.dimensions],
            ensure_ascii=False,
        )
        # 风险标记 = 确定性 L1 标记 ∪ 模型补充的合法标记（finalize 已做校验与合并）
        record.risk_flags_json = json.dumps(
            [f.model_dump(mode="json") for f in assessment.risk_flags], ensure_ascii=False
        )
        record.evaluation_level = level.value
        record.status = AIReviewStatus.SUCCEEDED.value

    async def _apply_rule_fallback(confidence_cap: float, detail: str) -> None:
        """确定性兜底：模型不可用/预算用尽/正文不可提取时，用离线启发式给出一份真实存在的参考分。"""
        baseline = await HeuristicProvider(DEFAULT_AI_MODEL_ID).assess(
            text=text, rubric=rubric, flags=flags
        )
        baseline = baseline.model_copy(
            update={"confidence": round(min(baseline.confidence, confidence_cap), 4)}
        )
        _store(baseline, EvaluationLevel.L1)
        record.level_reason = detail[:500]

    now = datetime.now(UTC)

    if not run_l2:
        await _apply_rule_fallback(0.35, reason)
    else:
        today_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        used_today = (
            await session.execute(
                select(func.count())
                .select_from(AIReviewRecord)
                .where(
                    AIReviewRecord.status == AIReviewStatus.SUCCEEDED.value,
                    AIReviewRecord.evaluation_level == EvaluationLevel.L2.value,
                    AIReviewRecord.assessed_at.is_not(None),
                    AIReviewRecord.assessed_at >= today_start,
                    AIReviewRecord.id != record.id,
                )
            )
        ).scalar_one()
        if int(used_today) >= int(settings.ai_daily_budget):
            # 预算只约束真实模型调用；不跳过，按规则兜底保证仍有参考分
            await _apply_rule_fallback(
                0.35, "今日 AI 预算已用尽，未调用模型，按 L1 规则兜底给出参考分（非模型结论）"
            )
        else:
            try:
                active_provider = provider or get_provider()
                async with _get_ai_semaphore():
                    assessment = await active_provider.assess(text=text, rubric=rubric, flags=flags)
                _store(assessment, EvaluationLevel.L2)
                trace = ai_rubric.compute_ai_trace(text)
                fault = ai_rubric.compute_logic_fault(text)
                record.level_reason = (
                    f"{reason}；AI辅助痕迹：{trace['AI辅助程度等级']}({trace['AI辅助痕迹指数A']:.2f})"
                    f"；逻辑断层：{fault['逻辑断层等级']}({fault['逻辑断层指数D']:.2f})"
                )
            except (ValidationError, ValueError, httpx.HTTPError, KeyError, TypeError, json.JSONDecodeError) as exc:
                # 模型失败不写「无 AI 参考」：降级为规则兜底分，并保留失败原因；下次重跑会重试模型
                record.error_message = f"L2 模型调用失败：{exc}"[:500]
                await _apply_rule_fallback(
                    0.45,
                    f"模型调用或输出校验失败，已按 L1 规则兜底给出参考分（非模型结论）：{exc}",
                )

    record.assessed_at = now
    await session.flush()
    await audit.record(
        session,
        action="AI_ASSESS",
        object_type="AIReviewRecord",
        object_id=record.id,
        actor=actor,
        after={
            "version_id": version_id,
            "model_id": model_id,
            "status": record.status,
            "level": record.evaluation_level,
            "score": record.suggested_score,
        },
        reason=record.level_reason or reason,
    )
    return record


# ───────────────────── 主流程：上传论文即时评级（不落库）─────────────────────


def _build_indicators(
    assessment: PreAssessment, rubric: list[dict[str, object]]
) -> list[dict[str, object]]:
    by_code = {d.code: d for d in assessment.dimensions}
    indicators: list[dict[str, object]] = []
    for item in rubric:
        key = str(item["key"])
        dim = by_code.get(key)
        indicators.append(
            {
                "key": key,
                "label": str(item.get("label", key)),
                "group_key": str(item.get("group_key", "")),
                "group_label": str(item.get("group_label", "")),
                "weight": float(item.get("weight", 0)),
                "score": float(dim.score) if dim else 0.0,
                "evidence": [e.model_dump(mode="json") for e in (dim.evidence if dim else [])],
            }
        )
    return indicators


async def quick_assess_text(
    *, text: str, original_name: str | None = None, parse_note: str | None = None
) -> dict[str, object]:
    """上传论文的即时评级（不写数据库）：同一套 11 项二级指标标准，返回分组得分、证据与辅助检测。

    与正式预评级一样保证有分：正文不可提取、模型失败时按 L1 规则兜底给出参考分（低置信度）。
    """
    rubric = ai_rubric.AI_RUBRIC_ITEMS
    features, flags = extract_l1(text, original_name)
    run_l2, reason = should_run_l2(features, flags, {})
    model_id = settings.resolved_ai_model_id
    level = EvaluationLevel.L1.value
    confidence_cap = 0.35
    error_message: str | None = None
    level_reason = reason
    assessment: PreAssessment | None = None

    if run_l2:
        try:
            provider = get_provider()
            async with _get_ai_semaphore():
                assessment = await provider.assess(text=text, rubric=rubric, flags=flags)
            level = EvaluationLevel.L2.value
            confidence_cap = 1.0
        except (
            ValidationError,
            ValueError,
            httpx.HTTPError,
            KeyError,
            TypeError,
            json.JSONDecodeError,
        ) as exc:
            error_message = f"L2 模型调用失败：{exc}"[:500]
            level_reason = f"模型调用或输出校验失败，已按 L1 规则兜底给出参考分（非模型结论）：{exc}"
            confidence_cap = 0.45

    if not text.strip() and parse_note:
        level_reason = f"{parse_note}；{level_reason}"

    if assessment is None:
        assessment = await HeuristicProvider(DEFAULT_AI_MODEL_ID).assess(
            text=text, rubric=rubric, flags=flags
        )
        assessment = assessment.model_copy(
            update={"confidence": round(min(assessment.confidence, confidence_cap), 4)}
        )

    scores = {d.code: d.score for d in assessment.dimensions}
    total = compute_total(scores, rubric)
    group_map = ai_rubric.group_scores(scores)
    groups = [
        {
            "key": str(group["key"]),
            "label": str(group["label"]),
            "weight": float(group["weight"]),
            "score": group_map[str(group["key"])],
        }
        for group in ai_rubric.AI_RUBRIC_GROUPS
    ]
    return {
        "model_id": model_id,
        "evaluation_level": level,
        "status": AIReviewStatus.SUCCEEDED.value,
        "total_score": total,
        "grade": ai_rubric.grade_for_score(total),
        "confidence": assessment.confidence,
        "groups": groups,
        "indicators": _build_indicators(assessment, rubric),
        "ai_trace": ai_rubric.compute_ai_trace(text),
        "logic_fault": ai_rubric.compute_logic_fault(text),
        "risk_flags": [f.model_dump(mode="json") for f in assessment.risk_flags],
        "features": features.model_dump(),
        "level_reason": level_reason[:500],
        "error_message": error_message,
    }


# ───────────────────── 主流程：确定性分流 ─────────────────────

_AWARD_CUTOFFS_DEFAULT = [85.0, 75.0, 60.0]


def _award_cutoffs(competition: Competition) -> list[float]:
    profile = competition.rule_profile
    if profile is not None:
        try:
            data = json.loads(profile.rubric_json or "{}")
            raw = data.get("award_cutoffs")
            if isinstance(raw, list) and raw:
                return [float(x) for x in raw]
        except (json.JSONDecodeError, TypeError, ValueError):
            pass
    return _AWARD_CUTOFFS_DEFAULT


def _near_boundary(score: float, cutoffs: list[float], tolerance: float) -> bool:
    return any(abs(score - cutoff) <= tolerance for cutoff in cutoffs)


async def evaluate_escalations(
    session: AsyncSession, competition: Competition, actor: User
) -> list[ReviewEscalation]:
    """五条确定性规则扫描全部作品；命中即留档，不受模型判断影响。"""
    thresholds, rule_version = resolve_thresholds(competition)
    cutoffs = _award_cutoffs(competition)
    # Submission 不直接带 competition_id，须经 Enrollment 关联
    submissions = (
        await session.execute(
            select(Submission)
            .join(Enrollment, Submission.enrollment_id == Enrollment.id)
            .where(Enrollment.competition_id == competition.id)
        )
    ).scalars().all()
    created: list[ReviewEscalation] = []
    # 已触发过的 (submission, rule) 先查出来，避免重复写入；
    # 早先的实现在命中唯一约束时 session.rollback()，会把同事务里的对象全部过期，
    # 后续访问 submission.id 触发异步懒加载直接炸 MissingGreenlet。
    existing_keys: set[tuple[str, str]] = set(
        (
            await session.execute(
                select(ReviewEscalation.submission_id, ReviewEscalation.rule_code).where(
                    ReviewEscalation.competition_id == competition.id
                )
            )
        ).all()
    )

    for submission in submissions:
        tasks = (
            await session.execute(
                select(ReviewTask).where(
                    ReviewTask.submission_id == submission.id,
                    ReviewTask.status == ReviewTaskStatus.SUBMITTED.value,
                )
            )
        ).scalars().all()
        score_rows = (
            await session.execute(
                select(ScoreRecord).where(
                    ScoreRecord.task_id.in_([t.id for t in tasks]),
                    ScoreRecord.is_final.is_(True),
                    ScoreRecord.authority != ScoreAuthority.ADVISORY.value,
                )
            )
        ).scalars().all()
        values = [float(s.total_score) for s in score_rows]
        if not values:
            continue
        mean = round(sum(values) / len(values), 2)

        ai: AIReviewRecord | None = None
        if submission.current_version_id:
            ai = (
                await session.execute(
                    select(AIReviewRecord)
                    .where(
                        AIReviewRecord.version_id == submission.current_version_id,
                        AIReviewRecord.status == AIReviewStatus.SUCCEEDED.value,
                    )
                    .order_by(AIReviewRecord.created_at.desc())
                )
            ).scalars().first()

        triggered: list[tuple[EscalationRuleCode, dict[str, object], str, str | None]] = []

        # SCORE_GAP：任意两位专家分差超阈值 → 第三位专家盲评
        if len(values) >= 2:
            gap = round(max(values) - min(values), 2)
            if gap > thresholds["score_gap"]:
                triggered.append(
                    (
                        EscalationRuleCode.SCORE_GAP,
                        {"scores": values, "gap": gap, "threshold": thresholds["score_gap"]},
                        "分差超阈值，追加第三位专家盲评",
                        score_rows[0].id,
                    )
                )

        # AI_HUMAN_GAP：AI 只做参考，差值超阈值时要求补充理由（不改分数）
        if ai is not None and ai.suggested_score is not None:
            gap = round(abs(mean - float(ai.suggested_score)), 2)
            if gap > thresholds["ai_human_gap"]:
                triggered.append(
                    (
                        EscalationRuleCode.AI_HUMAN_GAP,
                        {
                            "human_mean": mean,
                            "ai_reference": float(ai.suggested_score),
                            "gap": gap,
                            "threshold": thresholds["ai_human_gap"],
                        },
                        "人机评分差异显著，要求专家补充评分理由（AI 分不加权）",
                        score_rows[0].id,
                    )
                )
            if float(ai.confidence or 1) < thresholds["low_confidence"] and _near_boundary(
                mean, cutoffs, thresholds["award_boundary"]
            ):
                triggered.append(
                    (
                        EscalationRuleCode.LOW_CONFIDENCE,
                        {
                            "confidence": float(ai.confidence or 0),
                            "threshold": thresholds["low_confidence"],
                            "human_mean": mean,
                        },
                        "AI 置信度低且总分处于奖项边界，转专家组复核",
                        score_rows[0].id,
                    )
                )

        # RISK_CONFIRMED：专家评语确认了 AI 标出的风险 → 强制规范审查
        flags = json.loads(ai.risk_flags_json or "[]") if ai is not None else []
        confirmed = [
            s.id
            for s in score_rows
            if any(word in (s.comment or "") for word in ("确认", "风险", "存疑"))
        ]
        if flags and confirmed:
            triggered.append(
                (
                    EscalationRuleCode.RISK_CONFIRMED,
                    {"risk_flags": flags, "confirmed_by": confirmed},
                    "专家确认 AI 风险标记，强制复审与规范审查",
                    confirmed[0],
                )
            )

        # AWARD_BOUNDARY：总分落在奖项分界 ±N 分内 → 复审队列
        if _near_boundary(mean, cutoffs, thresholds["award_boundary"]):
            triggered.append(
                (
                    EscalationRuleCode.AWARD_BOUNDARY,
                    {"human_mean": mean, "cutoffs": cutoffs, "tolerance": thresholds["award_boundary"]},
                    "总分位于奖项边界，自动进入复审队列",
                    score_rows[0].id,
                )
            )

        for code, observed, action, score_id in triggered:
            key = (submission.id, code.value)
            if key in existing_keys:
                continue  # 同一作品同一规则只触发一次
            row = ReviewEscalation(
                competition_id=competition.id,
                submission_id=submission.id,
                rule_code=code.value,
                rule_version=rule_version,
                thresholds_json=json.dumps(thresholds, sort_keys=True),
                observed_json=json.dumps(observed, ensure_ascii=False),
                action=action,
                status=EscalationStatus.OPEN.value,
                ai_review_id=ai.id if ai is not None else None,
                triggered_by_score_id=score_id,
            )
            try:
                # 用 SAVEPOINT 兜底并发写入：失败只回滚这一行，不影响外层事务
                async with session.begin_nested():
                    session.add(row)
                    await session.flush()
            except IntegrityError:
                continue
            existing_keys.add(key)
            created.append(row)
            await audit.record(
                session,
                action="ESCALATE",
                object_type="ReviewEscalation",
                object_id=row.id,
                actor=actor,
                after={"rule": code.value, "submission_id": submission.id, "observed": observed},
                reason=action,
            )
    return created
