"""共享模块 — 健康体检分析 Skills 的公共组件"""

from .context_schema import (
    LabItem,
    RawReport,
    ParsedIndicator,
    ParsedReport,
    RiskFactor,
    RiskAssessment,
    HealthAdvice,
    AdviceResult,
    ExecutionRecord,
    SkillChainContext,
)

from .metrics_utils import (
    calculate_bmi,
    classify_bmi,
    classify_blood_pressure,
    check_indicator,
    risk_score_for_deviation,
    get_reference_range,
    extract_json_from_text,
    extract_previous_outputs,
    extract_report_data,
    REFERENCE_RANGES,
)

__all__ = [
    "LabItem",
    "RawReport",
    "ParsedIndicator",
    "ParsedReport",
    "RiskFactor",
    "RiskAssessment",
    "HealthAdvice",
    "AdviceResult",
    "ExecutionRecord",
    "SkillChainContext",
    "calculate_bmi",
    "classify_bmi",
    "classify_blood_pressure",
    "check_indicator",
    "risk_score_for_deviation",
    "get_reference_range",
    "extract_json_from_text",
    "extract_previous_outputs",
    "extract_report_data",
    "REFERENCE_RANGES",
]
