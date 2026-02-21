"""
generate_advice Skill 自定义执行器

规则引擎生成基础建议框架 + LLM 丰富自然语言内容。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from shared.metrics_utils import extract_json_from_text, extract_previous_outputs

DISCLAIMER = "以上建议仅供参考，不替代专业医疗诊断和治疗。如有不适请及时就医。"

# 指标 → 饮食建议映射
DIET_ADVICE_MAP: Dict[str, str] = {
    "空腹血糖":     "控制碳水化合物摄入，减少精制糖，增加全谷物和膳食纤维",
    "糖化血红蛋白": "严格控制糖分摄入，避免高GI食物，规律进餐",
    "总胆固醇":     "减少饱和脂肪和反式脂肪摄入，增加膳食纤维和不饱和脂肪酸",
    "甘油三酯":     "限制酒精摄入，减少精制碳水化合物，增加 omega-3 脂肪酸",
    "低密度脂蛋白": "减少红肉和加工食品，增加果蔬和豆类摄入",
    "谷丙转氨酶":   "严格戒酒，避免油腻食物，清淡饮食",
    "谷草转氨酶":   "戒酒，减少高脂食物，注意保肝护肝",
    "血尿酸":       "限制高嘌呤食物（海鲜、内脏、浓汤），多饮水",
    "血肌酐":       "适量控制蛋白质摄入，低盐饮食",
}


def _generate_rule_based_advice(
    parsed: Dict[str, Any],
    risk: Dict[str, Any],
) -> List[Dict[str, Any]]:
    """基于规则生成基础建议"""
    actions: List[Dict[str, Any]] = []

    # 1. 针对高风险维度生成就医建议
    for rf in risk.get("risk_factors", []):
        if rf.get("score", 0) >= 7:
            actions.append({
                "category": "就医",
                "priority": "紧急",
                "advice": f"{rf['category']}风险极高，请尽快前往相关科室就诊",
                "target_indicator": ", ".join(rf.get("evidence", [])),
                "expected_benefit": "早期干预，防止病情进展",
                "timeframe": "1周内",
            })
        elif rf.get("score", 0) >= 5:
            actions.append({
                "category": "复查",
                "priority": "重要",
                "advice": f"{rf['category']}风险偏高，建议 1-3 个月内复查相关指标",
                "target_indicator": ", ".join(rf.get("evidence", [])),
                "expected_benefit": "动态监测，及时发现变化",
                "timeframe": "1-3个月内",
            })

    # 2. 针对异常指标生成饮食建议
    for indicator in parsed.get("abnormal_indicators", []):
        name = indicator.get("name", "")
        diet = DIET_ADVICE_MAP.get(name)
        if diet:
            actions.append({
                "category": "饮食",
                "priority": "重要" if indicator.get("deviation_pct", 0) > 30 else "建议",
                "advice": diet,
                "target_indicator": f"{name}({indicator.get('status', '')})",
                "expected_benefit": f"改善{name}水平",
                "timeframe": "长期坚持",
            })

    # 3. BMI 相关运动建议
    bmi_cat = parsed.get("bmi_category", "正常")
    if bmi_cat in ("超重", "肥胖"):
        actions.append({
            "category": "运动",
            "priority": "重要",
            "advice": "建议每周进行 150 分钟中等强度有氧运动（如快走、游泳），配合力量训练",
            "target_indicator": f"BMI({bmi_cat})",
            "expected_benefit": "控制体重，改善代谢",
            "timeframe": "持续 3-6 个月评估效果",
        })
    elif bmi_cat == "偏瘦":
        actions.append({
            "category": "运动",
            "priority": "建议",
            "advice": "适当增加力量训练，配合营养补充，增加肌肉量",
            "target_indicator": f"BMI({bmi_cat})",
            "expected_benefit": "改善体质，增加体重",
            "timeframe": "持续 3-6 个月",
        })

    priority_order = {"紧急": 0, "重要": 1, "建议": 2}
    actions.sort(key=lambda a: priority_order.get(a.get("priority", "建议"), 2))

    return actions


def execute(llm: BaseChatModel, user_input: str, context: Dict[str, Any]) -> str:
    """生成健康建议"""

    parsed = context.get("parsed")
    risk = context.get("risk")

    if not parsed or not risk:
        prev = extract_previous_outputs(user_input)
        parsed = parsed or prev.get("parse_report")
        risk = risk or prev.get("assess_risk")

    if not parsed:
        parsed = extract_json_from_text(user_input) or {}
    if not risk:
        risk = {}

    # ---- 规则引擎生成基础建议 ----
    rule_actions = _generate_rule_based_advice(parsed, risk)

    # ---- LLM 生成摘要和复查计划 ----
    actions_text = "\n".join(
        f"- [{a['priority']}] {a['category']}: {a['advice']}"
        for a in rule_actions
    ) or "无特殊建议"

    try:
        resp = llm.invoke([
            SystemMessage(content=(
                "你是健康管理顾问，请根据以下体检结果和建议列表，生成：\n"
                "1. 整体建议摘要（2-3句话）\n"
                "2. 复查计划\n"
                "3. 重要提醒\n"
                "请用 JSON 格式返回: {\"summary\": \"...\", \"follow_up_plan\": \"...\", \"warnings\": [...]}"
            )),
            HumanMessage(content=(
                f"体检概况: {parsed.get('summary', '未知')}\n"
                f"综合风险: {risk.get('overall_risk', '未评估')}({risk.get('overall_score', 0)}分)\n"
                f"建议列表:\n{actions_text}"
            )),
        ])
        llm_result = extract_json_from_text(resp.content) or {}
    except Exception:
        llm_result = {}

    summary = llm_result.get("summary", "请关注异常指标，遵循上述建议改善健康状况。")
    follow_up = llm_result.get("follow_up_plan", "建议 3 个月后复查异常指标。")
    warnings = llm_result.get("warnings", [DISCLAIMER])

    if DISCLAIMER not in warnings:
        warnings.append(DISCLAIMER)

    result = {
        "priority_actions": rule_actions,
        "summary": summary,
        "follow_up_plan": follow_up,
        "warnings": warnings,
    }

    context["advice"] = result

    return json.dumps(result, ensure_ascii=False, indent=2)
