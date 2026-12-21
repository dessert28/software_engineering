"""AI 预评级标准（依据课程提供的《数学建模论文评级》脚本整理）。

来源：`mathematical modeling/题三.py` 与 11 个二级指标检测脚本。
- 4 个一级指标：逻辑严密性 22%、方法合理性 24%、模型创新性 22%、结果有效性 32%；
- 11 个二级指标及各自在组内权重见 AI_RUBRIC_GROUPS，展平后的百分制权重见 AI_RUBRIC_ITEMS（合计 100）；
- 辅助检测：AI 辅助痕迹指数 A（模板化 0.20 / 句式均匀度 0.15 / 泛化表达 0.25 / 证据不足 0.20 /
  模型结果脱节 0.20）与逻辑断层指数 D（数据 0.25 / 模型 0.30 / 结果解释 0.25 / 策略建议 0.20），
  分级阈值与 题三.py 保持一致；
- 综合等级：优秀 ≥90、良好 ≥80、中等 ≥70、及格 ≥60、不及格 <60（对应热力图五档图例）。
"""

from __future__ import annotations

import re
import statistics
from typing import Any

# ───────────────────── 4 个一级指标 / 11 个二级指标 ─────────────────────

AI_RUBRIC_GROUPS: list[dict[str, Any]] = [
    {
        "key": "logic_rigor",
        "label": "逻辑严密性",
        "weight": 22.0,
        "items": [
            {
                "key": "logic_connector_density",
                "label": "逻辑连接词密度",
                "weight": 40.0,
                "desc": (
                    "逻辑连接词（因此、从而、综上等）在可读正文中的密度（‰）：2‰~6‰ 满分，"
                    "<2‰ 按比例给分，6‰~12‰ 线性递减，>12‰ 归零；公式/代码块不计入字数。"
                ),
            },
            {
                "key": "consistency",
                "label": "无矛盾性",
                "weight": 60.0,
                "desc": (
                    "检查数据、假设、参数、模型与结论前后是否自相矛盾；无冲突得高分，"
                    "每发现一处明显矛盾或不一致按权重扣分。"
                ),
            },
        ],
    },
    {
        "key": "method_soundness",
        "label": "方法合理性",
        "weight": 24.0,
        "items": [
            {
                "key": "method_fitness",
                "label": "方法选择恰当性",
                "weight": 45.0,
                "desc": (
                    "方法是否与问题类型（预测/优化/评价/分类等）匹配、是否覆盖问题要求；"
                    "命中推荐方法越多、适配度越高得分越高，适配度弱的方法扣分。"
                ),
            },
            {
                "key": "alternative_comparison",
                "label": "替代方法对比",
                "weight": 25.0,
                "desc": (
                    "是否设置替代/基准方法并对比：替代方法数量 40%、对比讨论 20%、"
                    "优劣分析 20%、选择理由 15%、定量对比 5%。"
                ),
            },
            {
                "key": "parameter_reasonableness",
                "label": "参数合理性",
                "weight": 30.0,
                "desc": (
                    "关键算法参数是否给出取值与依据：取值说明占 55%、依据说明占 45%，"
                    "缺参数或未说明依据按比例扣分。"
                ),
            },
        ],
    },
    {
        "key": "model_innovation",
        "label": "模型创新性",
        "weight": 22.0,
        "items": [
            {
                "key": "new_method_citation",
                "label": "新方法引用率",
                "weight": 25.0,
                "desc": (
                    "近 5 年文献比例 65% + 跨领域方法引用 25% + 成熟方法证据 10%，"
                    "需有参考文献与正文引用标注。"
                ),
            },
            {
                "key": "improvement_count",
                "label": "改进点数量",
                "weight": 35.0,
                "desc": (
                    "明确指出的模型/算法/参数/数据等改进点数量与清晰度（目标、基线、效果、"
                    "所在章节），数量越多、描述越清晰得分越高。"
                ),
            },
            {
                "key": "combination_innovation",
                "label": "组合创新性",
                "weight": 40.0,
                "desc": (
                    "是否将两种以上方法组合或耦合，并说明流程、输入输出、参数传递、权重融合等细节；"
                    "组合证据与细节越充分得分越高。"
                ),
            },
        ],
    },
    {
        "key": "result_validity",
        "label": "结果有效性",
        "weight": 32.0,
        "items": [
            {
                "key": "validation_completeness",
                "label": "模型验证完整性",
                "weight": 40.0,
                "desc": "残差分析、交叉验证、敏感性分析、鲁棒性测试四项各占 25%，按是否开展及细节完整度给分。",
            },
            {
                "key": "error_accuracy",
                "label": "误差精度指标",
                "weight": 25.0,
                "desc": (
                    "具体误差/精度指标数值（最多 40 分）+ 基线对比（30 分）+ 差值显著性（20 分）"
                    "+ 解释完整性（10 分），并扣除明显错误。"
                ),
            },
            {
                "key": "result_reproducibility",
                "label": "结果可复现性",
                "weight": 35.0,
                "desc": (
                    "数据来源、公式/代码、超参数、随机种子、求解步骤等可复现要素的齐备度与清晰度，"
                    "按组件权重加权。"
                ),
            },
        ],
    },
]

AI_RUBRIC_ITEMS: list[dict[str, Any]] = [
    {
        "key": str(item["key"]),
        "label": str(item["label"]),
        "weight": round(float(group["weight"]) * float(item["weight"]) / 100.0, 2),
        "desc": str(item["desc"]),
        "group_key": str(group["key"]),
        "group_label": str(group["label"]),
    }
    for group in AI_RUBRIC_GROUPS
    for item in group["items"]
]

AI_ITEM_META: dict[str, dict[str, Any]] = {str(item["key"]): item for item in AI_RUBRIC_ITEMS}


def group_scores(dimension_scores: dict[str, float]) -> dict[str, float]:
    """二级指标分 → 一级指标分（100 分制），组内按子权重加权。"""
    result: dict[str, float] = {}
    for group in AI_RUBRIC_GROUPS:
        acc = 0.0
        for item in group["items"]:
            acc += float(dimension_scores.get(str(item["key"]), 0.0)) * float(item["weight"])
        result[str(group["key"])] = round(acc / 100.0, 2)
    return result


def grade_for_score(score: float) -> str:
    """综合总分 → 质量等级（对应热力图五档图例）。"""
    if score >= 90:
        return "优秀"
    if score >= 80:
        return "良好"
    if score >= 70:
        return "中等"
    if score >= 60:
        return "及格"
    return "不及格"


# ───────────────────── 规则兜底用的启发式指标分 ─────────────────────

_LOGIC_WORDS = [
    "因此", "所以", "从而", "因而", "可得", "可知", "说明", "表明",
    "首先", "其次", "进一步", "然而", "综上",
]
_METHOD_WORDS = [
    "层次分析法", "AHP", "德尔菲", "Delphi", "熵权法", "TOPSIS", "模糊综合评价", "模糊评价",
    "聚类", "K-means", "KMeans", "回归", "多元线性回归", "OLS", "XGBoost", "随机森林",
    "支持向量机", "SVM", "主成分", "PCA", "灰色关联", "神经网络", "BP", "时间序列",
    "系统动力学", "结构方程", "SEM", "方差分析", "ANOVA", "机器学习", "岭回归", "LASSO",
    "因子分析", "相关性分析", "Kendall", "肯德尔", "变异系数", "CRITIC", "DQN",
    "深度强化学习", "PSO", "NSGAIII", "差分进化", "残差修正", "组合预测",
]
_VALIDATION_WORDS = [
    "模型检验", "灵敏度", "敏感性", "误差", "准确率", "验证", "鲁棒", "对比", "基准",
    "收敛", "交叉验证", "残差", "鲁棒性", "泛化能力",
]
_PARAM_WORDS = ["参数", "迭代", "学习率", "权重", "惩罚", "粒子", "种群", "折扣因子", "c1", "c2", "惯性"]
_IMPROVEMENT_WORDS = ["改进", "优化", "引入", "提升", "新增", "扩展", "创新"]
_COMBINATION_WORDS = ["组合", "融合", "结合", "耦合", "联合", "集成"]
_ERROR_WORDS = ["误差", "精度", "准确率", "RMSE", "MAE", "MAPE", "R2", "R²", "残差", "拟合优度"]


def _clean_text(text: str) -> str:
    """去掉代码块、公式与 Markdown 符号，只保留可读正文。"""
    cleaned = re.sub(r"```.*?```", " ", text, flags=re.S)
    cleaned = re.sub(r"\$\$.*?\$\$", " ", cleaned, flags=re.S)
    cleaned = re.sub(r"\$.*?\$", " ", cleaned, flags=re.S)
    cleaned = re.sub(r"[#>*_`|\\{}\[\]<>]", " ", cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def word_units(text: str) -> int:
    """题三.py 的字词数口径：中文字符数 + 英文单词/数字词元数。"""
    return len(re.findall(r"[\u4e00-\u9fff]", text)) + len(
        re.findall(r"[A-Za-z]+|\d+(?:\.\d+)?%?", text)
    )


def _moderate_score(x: float, low: float, high: float, max_high: float) -> float:
    if x <= 0:
        return 0.0
    if x < low:
        return 100.0 * x / low
    if x <= high:
        return 100.0
    if x < max_high:
        return 100.0 * (max_high - x) / (max_high - high)
    return 0.0


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _hits(text: str, words: list[str]) -> int:
    lowered = text.lower()
    return sum(lowered.count(word.lower()) for word in words)


def heuristic_indicator_scores(text: str) -> dict[str, float]:
    """离线规则兜底：按 题三.py 思路把文本特征折算成 11 个二级指标百分制分数。"""
    clean = _clean_text(text)
    n = max(1, word_units(clean))
    logic_density = sum(clean.count(word) for word in _LOGIC_WORDS) / n * 1000.0
    method_hits = _hits(text, _METHOD_WORDS)
    validation_hits = _hits(text, _VALIDATION_WORDS)
    param_hits = _hits(text, _PARAM_WORDS)
    improve_hits = _hits(text, _IMPROVEMENT_WORDS)
    combo_hits = _hits(text, _COMBINATION_WORDS)
    error_hits = _hits(text, _ERROR_WORDS)
    conflict_hits = len(re.findall(r"矛盾|不一致|冲突|相悖", text))
    formulas = len(re.findall(r"\$\$.*?\$\$", text, flags=re.S)) + len(
        re.findall(r"(?<!\$)\$(?!\$).+?(?<!\$)\$(?!\$)", text, flags=re.S)
    )
    scores = {
        "logic_connector_density": _moderate_score(logic_density, 2.0, 6.0, 12.0),
        "consistency": _clamp(88.0 - conflict_hits * 15.0),
        "method_fitness": _clamp(50.0 + method_hits * 2.0),
        "alternative_comparison": _clamp(50.0 + validation_hits * 2.5),
        "parameter_reasonableness": _clamp(50.0 + param_hits * 1.5),
        "new_method_citation": _clamp(60.0 + method_hits * 1.2),
        "improvement_count": _clamp(50.0 + improve_hits * 8.0),
        "combination_innovation": _clamp(50.0 + combo_hits * 6.0),
        "validation_completeness": _clamp(40.0 + validation_hits * 3.0),
        "error_accuracy": _clamp(50.0 + error_hits * 6.0),
        "result_reproducibility": _clamp(55.0 + formulas * 0.4),
    }
    return {key: round(value, 2) for key, value in scores.items()}


# ───────────────────── AI 辅助痕迹指数（题三.py 问题二）─────────────────────

_AI_TEMPLATE_PHRASES = [
    "具有重要意义", "提供参考", "科学依据", "优化配置", "提升效率",
    "综上所述", "本文旨在", "研究表明", "有效促进",
]
_AI_GENERIC_WORDS = [
    "重要", "显著", "合理", "科学", "有效", "优化", "完善", "提升", "推动",
    "促进", "综合", "系统", "动态", "协同", "智能", "高效",
]
_AI_TRACE_WEIGHTS = {
    "模板化表达指数": 0.20,
    "句式均匀度指数": 0.15,
    "泛化表达指数": 0.25,
    "证据不足指数": 0.20,
    "模型结果脱节指数": 0.20,
}


def _density_score(count: int, n: int, target: float) -> float:
    return max(0.0, min(1.0, (count / max(n, 1) * 1000.0) / target))


def _sentence_uniformity(text: str) -> float:
    sentences = [s for s in re.split(r"[。！？!?；;]", text) if word_units(s) >= 5]
    if len(sentences) < 5:
        return 0.5
    lengths = [word_units(sentence) for sentence in sentences]
    mean = statistics.mean(lengths)
    cv = statistics.pstdev(lengths) / mean if mean else 0.0
    return max(0.0, min(1.0, 1.0 - cv / 0.8))


def compute_ai_trace(text: str) -> dict[str, Any]:
    """AI 辅助痕迹指数 A 及等级：低辅助 / 中等辅助 / 较高辅助 / 高风险辅助。"""
    n = word_units(text) or 1
    template = _density_score(sum(text.count(word) for word in _AI_TEMPLATE_PHRASES), n, 3.0)
    uniformity = _sentence_uniformity(text)
    generic = _density_score(sum(text.count(word) for word in _AI_GENERIC_WORDS), n, 12.0)

    refs = len(re.findall(r"(?m)^\s*(?:\[\d+\]|\d+[\.、])\s*.+", text))
    cites = len(re.findall(r"(?<!\!)\[\d+(?:[-,，]\d+)*\]", text))
    evidence_gap = max(
        0.0,
        1.0 - min(refs, 12) / 12.0 * 0.6 - min(cites, refs if refs else 1) / max(refs, 1) * 0.4,
    )

    detachment = 0.5
    if "DQN" in text and "奖励函数" not in text:
        detachment += 0.2
    if "随机" in text and "距离矩阵" in text:
        detachment += 0.15
    if "总量固定" in text and re.search(r"新增|增加", text):
        detachment += 0.25
    detachment = min(1.0, detachment)

    result: dict[str, Any] = {
        "模板化表达指数": round(template, 4),
        "句式均匀度指数": round(uniformity, 4),
        "泛化表达指数": round(generic, 4),
        "证据不足指数": round(evidence_gap, 4),
        "模型结果脱节指数": round(detachment, 4),
    }
    score = sum(float(result[key]) * weight for key, weight in _AI_TRACE_WEIGHTS.items())
    result["AI辅助痕迹指数A"] = round(score, 4)
    if score < 0.25:
        level = "低辅助"
    elif score < 0.50:
        level = "中等辅助"
    elif score < 0.75:
        level = "较高辅助"
    else:
        level = "高风险辅助"
    result["AI辅助程度等级"] = level
    return result


# ───────────────────── 逻辑断层指数（题三.py 问题三）─────────────────────

_LOGIC_FAULT_WEIGHTS = {
    "数据断层指数": 0.25,
    "模型断层指数": 0.30,
    "结果解释断层指数": 0.25,
    "策略建议断层指数": 0.20,
}


def _has_any(text: str, words: list[str]) -> bool:
    return any(word in text for word in words)


def compute_logic_fault(text: str) -> dict[str, Any]:
    """逻辑断层指数 D 及等级：低断层 / 中等断层 / 高断层。"""
    data_fault = 0.25
    if not _has_any(text, ["数据来源", "数据收集", "预处理"]):
        data_fault += 0.25
    if "随机" in text and "距离矩阵" in text:
        data_fault += 0.30
    if "网格" in text and "行政区" in text and not _has_any(text, ["映射", "转换", "权重"]):
        data_fault += 0.15

    model_fault = 0.25
    method_hits = sum(
        1 for word in ["DQN", "PSO", "DE", "NSGAIII", "SLSQP", "TOPSIS", "灰色关联", "熵权法"]
        if word in text
    )
    if method_hits >= 5:
        model_fault += 0.25
    if "DQN" in text and not _has_any(text, ["状态空间", "动作空间", "奖励函数"]):
        model_fault += 0.25
    if "目标函数" not in text:
        model_fault += 0.15

    result_fault = 0.25
    if re.search(r"增加\s*\d{3,}", text) or re.search(r"新增\s*\d{3,}", text):
        result_fault += 0.30
    if "总量固定" in text and _has_any(text, ["新增", "增加"]):
        result_fault += 0.25
    if not _has_any(text, ["对比", "敏感性", "检验", "验证"]):
        result_fault += 0.20

    policy_fault = 0.25
    if _has_any(text, ["政策建议", "策略建议"]) and not _has_any(
        text, ["根据模型结果", "由结果可知", "优化结果表明"]
    ):
        policy_fault += 0.20
    if not _has_any(text, ["实施", "预算", "成本"]):
        policy_fault += 0.15

    result: dict[str, Any] = {
        "数据断层指数": round(min(data_fault, 1.0), 4),
        "模型断层指数": round(min(model_fault, 1.0), 4),
        "结果解释断层指数": round(min(result_fault, 1.0), 4),
        "策略建议断层指数": round(min(policy_fault, 1.0), 4),
    }
    score = sum(float(result[key]) * weight for key, weight in _LOGIC_FAULT_WEIGHTS.items())
    result["逻辑断层指数D"] = round(score, 4)
    if score < 0.25:
        level = "低断层"
    elif score < 0.45:
        level = "中等断层"
    else:
        level = "高断层"
    result["逻辑断层等级"] = level
    return result
