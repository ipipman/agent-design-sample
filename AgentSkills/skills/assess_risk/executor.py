"""
assess_risk Skill 自定义执行器

规则引擎计算各维度风险分 + LLM 生成推理过程说明。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Tuple

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from shared.metrics_utils import (
    extract_json_from_text,
    extract_previous_outputs,
    risk_score_for_deviation,
)

# 指标到风险维度的映射
INDICATOR_CATEGORY_MAP: Dict[str, str] = {
    "总胆固醇": "心血管",
    "甘油三酯": "心血管",
    "高密度脂蛋白": "心血管",
    "低密度脂蛋白": "心血管",
    "空腹血糖": "代谢",
    "糖化血红蛋白": "代谢",
    "血尿酸": "代谢",
    "谷丙转氨酶": "肝脏",
    "谷草转氨酶": "肝脏",
    "血肌酐": "肾脏",
    "尿素氮": "肾脏",
}

# 各维度权重
CATEGORY_WEIGHTS: Dict[str, float] = {
    "心血管": 0.35,
    "代谢": 0.30,
    "肝脏": 0.15,
    "肾脏": 0.20,
}


def _classify_risk(score: float) -> str:
    if score < 3:
        return "低"
    elif score < 5:
        return "中"
    elif score < 7:
        return "高"
    else:
        return "极高"


def _assess_bp_risk(bp_category: str) -> float:
    bp_risk_map = {
        "正常": 0.0,
        "正常高值": 2.0,
        "高血压1级": 5.0,
        "高血压2级": 7.0,
        "高血压3级": 9.0,
    }
    return bp_risk_map.get(bp_category, 0.0)


def _assess_bmi_risk(bmi_category: str) -> float:
    bmi_risk_map = {
        "偏瘦": 1.5,
        "正常": 0.0,
        "超重": 3.0,
        "肥胖": 5.0,
    }
    return bmi_risk_map.get(bmi_category, 0.0)


def execute(llm: BaseChatModel, user_input: str, context: Dict[str, Any]) -> str:
    """评估健康风险"""

    parsed = context.get("parsed")
    if not parsed:
        prev = extract_previous_outputs(user_input)
        parsed = prev.get("parse_report")
    if not parsed:
        parsed = extract_json_from_text(user_input)
    if not parsed:
        return json.dumps({"error": "未找到体检解析数据"}, ensure_ascii=False)

    # ---- 按维度聚合异常指标 ----
    category_scores: Dict[str, List[float]] = {cat: [] for cat in CATEGORY_WEIGHTS}
    category_evidence: Dict[str, List[str]] = {cat: [] for cat in CATEGORY_WEIGHTS}

    for indicator in parsed.get("abnormal_indicators", []):
        name = indicator.get("name", "")
        category = INDICATOR_CATEGORY_MAP.get(name)
        if category and category in category_scores:
            score = risk_score_for_deviation(indicator.get("deviation_pct", 0))
            category_scores[category].append(score)
            category_evidence[category].append(
                f"{name}={indicator['value']}{indicator.get('unit', '')}({indicator['status']})"
            )

    # 加入 BMI 和血压对心血管/代谢维度的影响
    bmi_risk = _assess_bmi_risk(parsed.get("bmi_category", "正常"))
    bp_risk = _assess_bp_risk(parsed.get("bp_category", "正常"))

    if bmi_risk > 0:
        category_scores["心血管"].append(bmi_risk)
        category_scores["代谢"].append(bmi_risk)
        category_evidence["心血管"].append(f"BMI分类: {parsed.get('bmi_category')}")
        category_evidence["代谢"].append(f"BMI分类: {parsed.get('bmi_category')}")
    if bp_risk > 0:
        category_scores["心血管"].append(bp_risk)
        category_evidence["心血管"].append(f"血压分级: {parsed.get('bp_category')}")

    # ---- 计算各维度风险分 ----
    risk_factors = []
    weighted_total = 0.0
    weight_sum = 0.0

    for cat, weight in CATEGORY_WEIGHTS.items():
        scores = category_scores[cat]
        avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0
        level = _classify_risk(avg_score)

        risk_factors.append({
            "category": cat,
            "risk_level": level,
            "score": avg_score,
            "evidence": category_evidence[cat],
            "description": f"{cat}风险{level}（评分 {avg_score}/10）",
        })

        weighted_total += avg_score * weight
        weight_sum += weight

    overall_score = round(weighted_total / weight_sum, 1) if weight_sum > 0 else 0.0
    overall_risk = _classify_risk(overall_score)

    priority_concerns = [
        rf["description"] for rf in risk_factors if rf["score"] >= 5.0
    ]

    # ---- LLM 生成推理说明 ----
    risk_summary_text = "\n".join(
        f"- {rf['category']}: {rf['risk_level']}({rf['score']}分), 证据: {', '.join(rf['evidence']) or '无'}"
        for rf in risk_factors
    )

    try:
        resp = llm.invoke([
            SystemMessage(content="你是健康风险评估专家，请用 3-5 句话解释风险评估推理过程。"),
            HumanMessage(content=(
                f"体检概况: {parsed.get('summary', '')}\n"
                f"各维度风险:\n{risk_summary_text}\n"
                f"综合风险: {overall_risk}({overall_score}分)"
            )),
        ])
        reasoning = resp.content.strip()
    except Exception:
        reasoning = f"综合评估结果为{overall_risk}风险，综合评分 {overall_score}/10。"

    result = {
        "overall_risk": overall_risk,
        "overall_score": overall_score,
        "risk_factors": risk_factors,
        "priority_concerns": priority_concerns,
        "llm_reasoning": reasoning,
    }

    context["risk"] = result

    return json.dumps(result, ensure_ascii=False, indent=2)
