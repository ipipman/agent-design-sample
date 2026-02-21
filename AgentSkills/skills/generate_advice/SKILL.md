---
name: generate_advice
description: 基于风险评估结果生成个性化健康建议，包括饮食、运动、复查和就医建议
triggers:
  - 健康建议
  - 调理建议
  - 怎么改善
  - 注意事项
  - 保健方案
  - 体检建议
tags:
  - 健康
  - 建议生成
  - 个性化方案
version: "1.0.0"
input_format: "assess_risk 输出的 RiskAssessment JSON + parse_report 的 ParsedReport"
output_format: "JSON 格式的健康建议（AdviceResult schema）"
---

# generate_advice — 健康建议生成

## 功能

综合体检解析数据和风险评估结果，生成个性化的健康建议方案：

1. **紧急就医建议** — 针对极高风险指标，建议及时就医
2. **饮食调理** — 针对异常指标给出饮食方面的建议
3. **运动建议** — 根据 BMI 和心血管风险制定运动方案
4. **复查计划** — 针对异常指标制定复查时间表
5. **生活习惯改善** — 戒烟限酒、作息调整等

## 输出说明

返回 `AdviceResult` 结构，包含：
- `priority_actions`: 按优先级排序的建议列表
- `summary`: 整体建议摘要（自然语言）
- `follow_up_plan`: 复查计划
- `warnings`: 重要提醒

## 约束

- 必须基于 assess_risk 的输出生成建议
- 高风险和极高风险指标必须包含就医建议
- 建议需要具体、可执行，避免泛泛而谈
- 免责声明：建议仅供参考，不替代专业医疗诊断
