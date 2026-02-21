"""
parse_report Skill 自定义执行器

先用规则引擎做结构化解析（BMI、血压、指标比对），
再调用 LLM 生成自然语言摘要，合并输出。
"""

from __future__ import annotations

import json
from typing import Any, Dict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

from shared.metrics_utils import (
    calculate_bmi,
    classify_bmi,
    classify_blood_pressure,
    check_indicator,
    get_reference_range,
    extract_report_data,
    REFERENCE_RANGES,
)


def execute(llm: BaseChatModel, user_input: str, context: Dict[str, Any]) -> str:
    """
    解析体检报告数据

    先做规则计算，再让 LLM 生成自然语言摘要。
    """
    raw = context.get("raw_report") or extract_report_data(user_input)
    if not raw:
        return json.dumps({"error": "未找到体检报告数据"}, ensure_ascii=False)

    # ---- 规则计算 ----
    height = raw.get("height", 0)
    weight = raw.get("weight", 0)
    bmi = raw.get("bmi") or calculate_bmi(height, weight)
    bmi_category = classify_bmi(bmi)

    systolic = raw.get("systolic_bp", 0)
    diastolic = raw.get("diastolic_bp", 0)
    bp_category = classify_blood_pressure(systolic, diastolic)

    abnormal = []
    normal = []

    for item in raw.get("lab_items", []):
        name = item.get("name", "")
        value = item.get("value", 0)
        unit = item.get("unit", "")

        ref = get_reference_range(name)
        ref_low = ref["low"] if ref else item.get("reference_low", 0)
        ref_high = ref["high"] if ref else item.get("reference_high", 0)
        unit = ref["unit"] if ref else unit

        if ref_low == 0 and ref_high == 0:
            continue

        status, dev = check_indicator(value, ref_low, ref_high)
        record = {
            "name": name,
            "value": value,
            "unit": unit,
            "reference_range": f"{ref_low}-{ref_high} {unit}",
            "status": status,
            "deviation_pct": dev,
        }
        if status != "正常":
            abnormal.append(record)
        else:
            normal.append(record)

    imaging = raw.get("imaging_findings", [])
    imaging_summary = "；".join(imaging) if imaging else "未见明显异常"

    # ---- LLM 生成自然语言摘要 ----
    patient_info = (
        f"姓名: {raw.get('patient_name', '未知')}, "
        f"性别: {raw.get('gender', '未知')}, "
        f"年龄: {raw.get('age', '未知')}岁"
    )
    abnormal_text = ", ".join(
        f"{a['name']}={a['value']}{a['unit']}({a['status']})" for a in abnormal
    ) or "无"

    summary_prompt = (
        f"请用 2-3 句话概括以下体检结果：\n"
        f"基本信息: {patient_info}\n"
        f"BMI: {bmi}({bmi_category}), 血压: {systolic}/{diastolic}mmHg({bp_category})\n"
        f"异常指标: {abnormal_text}\n"
        f"影像: {imaging_summary}"
    )

    try:
        resp = llm.invoke([
            SystemMessage(content="你是专业的体检报告解读助手，请简洁地概括体检结果。"),
            HumanMessage(content=summary_prompt),
        ])
        summary = resp.content.strip()
    except Exception:
        summary = f"受检者 BMI {bmi}（{bmi_category}），血压{bp_category}，共 {len(abnormal)} 项指标异常。"

    result = {
        "summary": summary,
        "bmi_category": bmi_category,
        "bp_category": bp_category,
        "abnormal_indicators": abnormal,
        "normal_indicators": normal,
        "imaging_summary": imaging_summary,
    }

    context["parsed"] = result

    return json.dumps(result, ensure_ascii=False, indent=2)
