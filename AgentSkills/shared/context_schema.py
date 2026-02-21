"""
健康体检 Skills 共享上下文 Schema

定义三段式 Skills 之间传递的结构化数据格式。
当 Skills 通过链式执行时，每一步的输出会写入 context 并传递给下一步。

数据流:
    raw_report  ──→  parse_report  ──→  assess_risk  ──→  generate_advice
      │               │ parsed            │ risk              │ advice
      └───────────────┴──────────────────┴──────────────────┘
                           SkillChainContext
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

try:
    from typing import TypedDict
except ImportError:
    from typing_extensions import TypedDict


# ============================================================
# 原始体检报告数据
# ============================================================
class LabItem(TypedDict, total=False):
    """单项检验指标"""
    name: str               # 指标名称，如"空腹血糖"
    value: float            # 检测值
    unit: str               # 单位，如 "mmol/L"
    reference_low: float    # 参考范围下限
    reference_high: float   # 参考范围上限
    is_abnormal: bool       # 是否异常


class RawReport(TypedDict, total=False):
    """体检原始报告数据（由用户或数据平台提供）"""

    # 基本信息
    patient_name: str
    gender: str             # "男" | "女"
    age: int
    exam_date: str          # "2026-01-15"

    # 基础体征
    height: float           # cm
    weight: float           # kg
    bmi: float
    systolic_bp: float      # 收缩压 mmHg
    diastolic_bp: float     # 舒张压 mmHg
    heart_rate: int         # 心率 bpm

    # 检验指标
    lab_items: List[LabItem]

    # 影像/其他检查结论（文本）
    imaging_findings: List[str]

    # 既往病史 & 家族史
    medical_history: List[str]
    family_history: List[str]

    # 生活方式
    lifestyle: Dict[str, Any]   # {"smoking": true, "alcohol": "occasional", ...}


# ============================================================
# Skill 1: parse_report 输出
# ============================================================
class ParsedIndicator(TypedDict):
    """解析后的单项指标"""
    name: str
    value: float
    unit: str
    reference_range: str        # "3.9-6.1 mmol/L"
    status: str                 # "正常" | "偏高" | "偏低" | "异常"
    deviation_pct: float        # 偏离参考范围百分比，正常为 0


class ParsedReport(TypedDict):
    """体检数据解析结果"""
    summary: str                            # LLM 生成的体检概况
    bmi_category: str                       # "偏瘦" | "正常" | "超重" | "肥胖"
    bp_category: str                        # "正常" | "正常高值" | "高血压1级" | ...
    abnormal_indicators: List[ParsedIndicator]  # 异常指标列表
    normal_indicators: List[ParsedIndicator]    # 正常指标列表
    imaging_summary: str                        # 影像检查概述


# ============================================================
# Skill 2: assess_risk 输出
# ============================================================
class RiskFactor(TypedDict):
    """风险因子"""
    category: str           # "心血管" | "代谢" | "肝脏" | "肾脏" | "肿瘤" | ...
    risk_level: str         # "低" | "中" | "高" | "极高"
    score: float            # 0-10 风险评分
    evidence: List[str]     # 支持证据（异常指标列表）
    description: str        # 风险说明


class RiskAssessment(TypedDict):
    """健康风险评估结果"""
    overall_risk: str                   # 综合风险等级
    overall_score: float                # 综合风险分 0-10
    risk_factors: List[RiskFactor]      # 各维度风险
    priority_concerns: List[str]        # 需优先关注的问题
    llm_reasoning: str                  # LLM 推理过程


# ============================================================
# Skill 3: generate_advice 输出
# ============================================================
class HealthAdvice(TypedDict, total=False):
    """单条健康建议"""
    category: str           # "饮食" | "运动" | "用药" | "复查" | "就医" | "生活习惯"
    priority: str           # "紧急" | "重要" | "建议"
    advice: str             # 建议内容
    target_indicator: str   # 针对的指标
    expected_benefit: str   # 预期效果
    timeframe: str          # 建议时间框架，如 "1个月内复查"


class AdviceResult(TypedDict):
    """健康建议结果"""
    priority_actions: List[HealthAdvice]    # 按优先级排序的建议
    summary: str                            # 整体建议摘要（LLM 生成）
    follow_up_plan: str                     # 复查计划
    warnings: List[str]                     # 重要提醒/警告


# ============================================================
# 链式执行共享上下文
# ============================================================
class ExecutionRecord(TypedDict):
    """执行记录"""
    skill: str
    output: Dict[str, Any]


class SkillChainContext(TypedDict, total=False):
    """
    三段式 Skills 链式执行的共享上下文

    在 coordinator._execute_chain() 中创建并逐步填充，
    作为 context 参数传递给每个 Skill 的 executor。
    """
    raw_report: RawReport
    parsed: ParsedReport
    risk: RiskAssessment
    advice: AdviceResult
    execution_history: List[ExecutionRecord]
