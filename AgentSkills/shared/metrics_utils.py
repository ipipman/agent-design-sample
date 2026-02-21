"""
共享健康指标计算工具

被多个 Skill 的 executor / tools 复用的通用计算逻辑，
以及从 build_step_input 输出中解析前置步骤数据的工具函数。
"""

from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple


# ============================================================
# BMI 计算与分类
# ============================================================
def calculate_bmi(height_cm: float, weight_kg: float) -> float:
    """计算 BMI（保留一位小数）"""
    if height_cm <= 0:
        return 0.0
    height_m = height_cm / 100
    return round(weight_kg / (height_m ** 2), 1)


def classify_bmi(bmi: float) -> str:
    """BMI 分类（中国标准）"""
    if bmi < 18.5:
        return "偏瘦"
    elif bmi < 24.0:
        return "正常"
    elif bmi < 28.0:
        return "超重"
    else:
        return "肥胖"


# ============================================================
# 血压分类
# ============================================================
def classify_blood_pressure(systolic: float, diastolic: float) -> str:
    """
    血压分类（中国高血压防治指南 2024）

    Returns: "正常" | "正常高值" | "高血压1级" | "高血压2级" | "高血压3级"
    """
    if systolic < 120 and diastolic < 80:
        return "正常"
    elif systolic < 140 and diastolic < 90:
        return "正常高值"
    elif systolic < 160 and diastolic < 100:
        return "高血压1级"
    elif systolic < 180 and diastolic < 110:
        return "高血压2级"
    else:
        return "高血压3级"


# ============================================================
# 指标异常判断
# ============================================================
def check_indicator(
    value: float,
    ref_low: float,
    ref_high: float,
) -> Tuple[str, float]:
    """
    检查单个指标是否在参考范围内

    Returns:
        (status, deviation_pct)
        status: "正常" | "偏高" | "偏低"
        deviation_pct: 偏离百分比（正常为 0）
    """
    if ref_low <= value <= ref_high:
        return "正常", 0.0

    if value > ref_high:
        deviation = round((value - ref_high) / ref_high * 100, 1) if ref_high > 0 else 0.0
        return "偏高", deviation
    else:
        deviation = round((ref_low - value) / ref_low * 100, 1) if ref_low > 0 else 0.0
        return "偏低", deviation


def risk_score_for_deviation(deviation_pct: float) -> float:
    """根据偏离百分比估算风险分数（0-10）"""
    if deviation_pct <= 0:
        return 0.0
    elif deviation_pct <= 10:
        return 2.0
    elif deviation_pct <= 30:
        return 4.0
    elif deviation_pct <= 50:
        return 6.0
    elif deviation_pct <= 100:
        return 8.0
    else:
        return 10.0


# ============================================================
# 常见体检指标参考范围
# ============================================================
REFERENCE_RANGES: Dict[str, Dict[str, Any]] = {
    "空腹血糖":      {"unit": "mmol/L", "low": 3.9,  "high": 6.1},
    "糖化血红蛋白":  {"unit": "%",      "low": 4.0,  "high": 6.0},
    "总胆固醇":      {"unit": "mmol/L", "low": 2.8,  "high": 5.2},
    "甘油三酯":      {"unit": "mmol/L", "low": 0.56, "high": 1.7},
    "高密度脂蛋白":  {"unit": "mmol/L", "low": 1.0,  "high": 2.0},
    "低密度脂蛋白":  {"unit": "mmol/L", "low": 0.0,  "high": 3.4},
    "谷丙转氨酶":    {"unit": "U/L",    "low": 0,    "high": 40},
    "谷草转氨酶":    {"unit": "U/L",    "low": 0,    "high": 40},
    "血肌酐":        {"unit": "μmol/L", "low": 44,   "high": 133},
    "血尿酸":        {"unit": "μmol/L", "low": 150,  "high": 420},
    "尿素氮":        {"unit": "mmol/L", "low": 2.9,  "high": 8.2},
    "白细胞":        {"unit": "10⁹/L",  "low": 4.0,  "high": 10.0},
    "血红蛋白":      {"unit": "g/L",    "low": 120,  "high": 160},
    "血小板":        {"unit": "10⁹/L",  "low": 100,  "high": 300},
    "促甲状腺激素":  {"unit": "mIU/L",  "low": 0.27, "high": 4.2},
}


def get_reference_range(indicator_name: str) -> Optional[Dict[str, Any]]:
    """获取指标的参考范围，未收录返回 None"""
    return REFERENCE_RANGES.get(indicator_name)


# ============================================================
# JSON 提取工具
# ============================================================
def extract_json_from_text(text: str) -> Optional[Dict[str, Any]]:
    """
    从文本中提取 JSON 对象

    支持:
    - 纯 JSON 文本
    - 包含在 markdown 代码块中的 JSON
    - 混合文本中的 JSON（取第一个 { ... } 块）
    """
    text = text.strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    code_block = re.search(r"```(?:json)?\s*\n(.*?)\n```", text, re.DOTALL)
    if code_block:
        try:
            return json.loads(code_block.group(1))
        except json.JSONDecodeError:
            pass

    brace_start = text.find("{")
    if brace_start != -1:
        depth = 0
        for i in range(brace_start, len(text)):
            if text[i] == "{":
                depth += 1
            elif text[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(text[brace_start : i + 1])
                    except json.JSONDecodeError:
                        break

    return None


# ============================================================
# build_step_input 输出解析
# ============================================================
def extract_previous_outputs(user_input: str) -> Dict[str, Any]:
    """
    从 build_step_input 的输出中提取前置步骤的结构化结果

    解析格式:
        前置步骤结果：
        [步骤 1] skill_name — sub_task
        结果：{...json...}

    Returns:
        {skill_name: parsed_json_dict}
    """
    outputs = {}

    pattern = (
        r"\[步骤 \d+\]\s+(\S+)\s+—\s+.*?\n结果：(.*?)(?=\n\n\[步骤|\n\n约束条件|\Z)"
    )
    matches = re.findall(pattern, user_input, re.DOTALL)

    for skill_name, result_text in matches:
        parsed = extract_json_from_text(result_text.strip())
        if parsed:
            outputs[skill_name] = parsed

    return outputs


def extract_report_data(user_input: str) -> Optional[Dict[str, Any]]:
    """
    从用户输入中提取体检报告 JSON 数据

    支持:
    - 直接在消息中嵌入 JSON
    - "用户原始请求" 部分包含的 JSON
    """
    original_match = re.search(
        r"用户原始请求[：:](.*?)(?=\n\n--- |\n\n前置步骤|\n\n约束条件|\Z)",
        user_input,
        re.DOTALL,
    )
    if original_match:
        data = extract_json_from_text(original_match.group(1))
        if data:
            return data

    return extract_json_from_text(user_input)
