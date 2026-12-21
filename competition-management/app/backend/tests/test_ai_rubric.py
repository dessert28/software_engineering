"""AI 评级标准（4 个一级指标 / 11 个二级指标 + 两项辅助检测）单元测试。"""

from __future__ import annotations

import pytest

from app.services import ai, ai_rubric

EXPECTED_GROUP_WEIGHTS = [22.0, 24.0, 22.0, 32.0]
EXPECTED_ITEMS = [
    "logic_connector_density",
    "consistency",
    "method_fitness",
    "alternative_comparison",
    "parameter_reasonableness",
    "new_method_citation",
    "improvement_count",
    "combination_innovation",
    "validation_completeness",
    "error_accuracy",
    "result_reproducibility",
]


def test_rubric_structure_and_weights() -> None:
    groups = ai_rubric.AI_RUBRIC_GROUPS
    assert [g["key"] for g in groups] == [
        "logic_rigor",
        "method_soundness",
        "model_innovation",
        "result_validity",
    ]
    assert [float(g["weight"]) for g in groups] == EXPECTED_GROUP_WEIGHTS
    # 每个一级指标组内子权重合计 100
    for group in groups:
        assert sum(float(item["weight"]) for item in group["items"]) == pytest.approx(100.0)

    items = ai_rubric.AI_RUBRIC_ITEMS
    assert [item["key"] for item in items] == EXPECTED_ITEMS
    # 展平后的百分制权重：一级权重 × 组内权重，合计 100
    assert sum(float(item["weight"]) for item in items) == pytest.approx(100.0)
    assert ai_rubric.AI_ITEM_META["logic_connector_density"]["weight"] == pytest.approx(8.8)
    assert ai_rubric.AI_ITEM_META["validation_completeness"]["weight"] == pytest.approx(12.8)
    assert all(str(item["desc"]).strip() for item in items)


def test_group_scores_and_grade_thresholds() -> None:
    all_same = {key: 80.0 for key in EXPECTED_ITEMS}
    groups = ai_rubric.group_scores(all_same)
    assert groups == {
        "logic_rigor": 80.0,
        "method_soundness": 80.0,
        "model_innovation": 80.0,
        "result_validity": 80.0,
    }
    assert ai_rubric.grade_for_score(95) == "优秀"
    assert ai_rubric.grade_for_score(90) == "优秀"
    assert ai_rubric.grade_for_score(89.9) == "良好"
    assert ai_rubric.grade_for_score(70) == "中等"
    assert ai_rubric.grade_for_score(60) == "及格"
    assert ai_rubric.grade_for_score(59.9) == "不及格"


def test_heuristic_indicator_scores_cover_all_items() -> None:
    empty = ai_rubric.heuristic_indicator_scores("")
    assert set(empty) == set(EXPECTED_ITEMS)
    assert all(0.0 <= score <= 100.0 for score in empty.values())

    rich = ai_rubric.heuristic_indicator_scores(
        "本文采用层次分析法与熵权法，并融合TOPSIS进行多目标优化；因此参数权重与迭代次数设置如下，"
        "并对模型进行灵敏度分析、误差检验与对比，结果显示RMSE误差为0.12。"
    )
    assert set(rich) == set(EXPECTED_ITEMS)
    assert all(0.0 <= score <= 100.0 for score in rich.values())
    # 方法、验证、参数、组合证据更多，对应指标应高于空文本的默认分
    assert rich["method_fitness"] > empty["method_fitness"]
    assert rich["validation_completeness"] > empty["validation_completeness"]
    assert rich["combination_innovation"] > empty["combination_innovation"]
    assert rich["error_accuracy"] > empty["error_accuracy"]


def test_ai_trace_and_logic_fault_detectors() -> None:
    trace = ai_rubric.compute_ai_trace(
        "第一段内容。第二段内容。第三段内容。第四段内容。第五段内容。"
    )
    assert set(trace) == {
        "模板化表达指数",
        "句式均匀度指数",
        "泛化表达指数",
        "证据不足指数",
        "模型结果脱节指数",
        "AI辅助痕迹指数A",
        "AI辅助程度等级",
    }
    assert 0.0 <= trace["AI辅助痕迹指数A"] <= 1.0
    assert trace["AI辅助程度等级"] in {"低辅助", "中等辅助", "较高辅助", "高风险辅助"}

    heavy = ai_rubric.compute_ai_trace(
        "本文旨在具有重要意义，提供参考与科学依据，优化配置提升效率，研究表明有效促进。"
        "本文旨在具有重要意义，提供参考与科学依据，优化配置提升效率，研究表明有效促进。"
        "本文旨在具有重要意义，提供参考与科学依据，优化配置提升效率，研究表明有效促进。"
    )
    assert heavy["模板化表达指数"] > trace["模板化表达指数"]

    base = ai_rubric.compute_logic_fault(
        "数据来源与预处理完整，目标函数清晰，包含状态空间、动作空间与奖励函数，"
        "并通过对比检验验证，优化结果表明策略有效，并给出实施成本预算。"
    )
    assert set(base) == {
        "数据断层指数",
        "模型断层指数",
        "结果解释断层指数",
        "策略建议断层指数",
        "逻辑断层指数D",
        "逻辑断层等级",
    }
    assert 0.0 <= base["逻辑断层指数D"] <= 1.0
    assert base["逻辑断层等级"] in {"低断层", "中等断层", "高断层"}

    broken = ai_rubric.compute_logic_fault("本文提出政策建议，但未说明其他内容。")
    assert broken["逻辑断层指数D"] > base["逻辑断层指数D"]


def test_l2_prompt_lists_all_eleven_indicators() -> None:
    messages = ai._build_l2_messages(
        text="论文正文示例：" + "内容" * 50,
        rubric=ai_rubric.AI_RUBRIC_ITEMS,
        flags=[],
        max_chars=200,
    )
    system = messages[0]["content"]
    assert "11 个" in system
    for item in ai_rubric.AI_RUBRIC_ITEMS:
        assert str(item["key"]) in system
        assert str(item["label"]) in system
    # 正文按上限截断，避免挤爆本地模型上下文
    assert "论文正文示例" in messages[1]["content"]
    assert len(messages[1]["content"]) < 300
