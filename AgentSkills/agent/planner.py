"""
Agent 规划器
负责意图分析和多 Skill 链式编排

核心设计（参考 Claude Code 模式）：
- Planner 先拆解任务为有序步骤
- 每步对应一个 Skill + 子任务描述
- 支持 ReAct 模式：在执行过程中根据中间结果动态调整计划
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.language_models import BaseChatModel
from loguru import logger

from utils.skill_registry import SkillRegistry


# ============================================
# 多 Skill 链式规划提示
# ============================================
PLAN_PROMPT = """你是一个智能任务规划器。你的职责是将用户的请求分解为有序的执行步骤。

每个步骤对应一个技能（Skill）。用户的一句话可能包含多个子任务。

当前可用的技能：
{skills_json}

请分析用户输入，返回 **严格的 JSON**（不要包含 markdown 代码块标记）：
{{
  "intent": "对用户意图的整体描述",
  "steps": [
    {{
      "skill": "skill 名称",
      "sub_task": "这一步要完成的具体子任务",
      "depends_on": "依赖的上一步（如 step_1 的输出），第一步填 null",
      "confidence": 0.0 到 1.0
    }}
  ],
  "reasoning": "规划理由"
}}

规则：
1. 只返回 JSON
2. steps 按执行顺序排列
3. 如果只需一个 Skill，steps 里放一个元素
4. 如果不匹配任何 Skill，返回空 steps: []
5. 后续步骤通过 depends_on 引用前步结果
6. confidence < 0.5 的步骤应省略"""


# ============================================
# ReAct 重新规划提示（执行中动态调整）
# ============================================
REPLAN_PROMPT = """你是一个任务规划器。当前正在执行一个多步骤计划，但遇到了问题需要重新规划。

原始用户请求：{user_input}

当前执行状态：
{scratchpad_summary}

问题：{issue}

可用技能：
{skills_json}

请重新规划剩余步骤，返回 **严格的 JSON**：
{{
  "action": "continue" 或 "abort" 或 "retry",
  "remaining_steps": [
    {{
      "skill": "skill 名称",
      "sub_task": "子任务",
      "confidence": 0.0-1.0
    }}
  ],
  "reasoning": "重新规划的理由"
}}"""


class AgentPlanner:
    """
    Agent 规划器

    两种模式：
    1. Plan 模式（默认）：一次性生成完整计划
    2. ReAct 模式：在执行过程中根据中间结果动态调整
    """

    def __init__(self, llm: BaseChatModel, registry: SkillRegistry):
        self.llm = llm
        self.registry = registry

    def plan(self, user_input: str, use_llm: bool = True) -> Dict[str, Any]:
        """
        生成执行计划

        Returns:
            {
                "action": "invoke_skills" | "invoke_skill" | "default_chain",
                "steps": [{"skill": ..., "sub_task": ..., "confidence": ...}],
                "reasoning": "..."
            }
        """
        if use_llm and self.registry.count > 0:
            analysis = self._llm_plan(user_input)
        else:
            analysis = self._fallback_match(user_input)

        # 过滤无效步骤
        valid_steps = []
        for step in analysis.get("steps", []):
            skill_name = step.get("skill")
            confidence = step.get("confidence", 0)
            if skill_name and confidence >= 0.5 and skill_name in self.registry:
                valid_steps.append(step)
            elif skill_name and skill_name not in self.registry:
                logger.warning(f"规划中的 Skill '{skill_name}' 不存在，跳过")

        if len(valid_steps) > 1:
            return {
                "action": "invoke_skills",
                "steps": valid_steps,
                "reasoning": analysis.get("reasoning", ""),
            }
        elif len(valid_steps) == 1:
            return {
                "action": "invoke_skill",
                "steps": valid_steps,
                "skill_name": valid_steps[0]["skill"],
                "confidence": valid_steps[0].get("confidence", 0.6),
                "reasoning": analysis.get("reasoning", ""),
            }
        else:
            return {
                "action": "default_chain",
                "steps": [],
                "reasoning": analysis.get("reasoning", "使用默认对话链"),
            }

    def replan(
        self,
        user_input: str,
        scratchpad_summary: str,
        issue: str,
    ) -> Dict[str, Any]:
        """
        ReAct 重新规划：基于当前执行状态动态调整后续步骤

        Args:
            user_input: 原始用户输入
            scratchpad_summary: 当前 Scratchpad 状态摘要
            issue: 遇到的问题描述

        Returns:
            {"action": "continue"|"abort"|"retry", "remaining_steps": [...]}
        """
        skills_info = self.registry.list_skills()
        prompt = REPLAN_PROMPT.format(
            user_input=user_input,
            scratchpad_summary=scratchpad_summary,
            issue=issue,
            skills_json=json.dumps(skills_info, ensure_ascii=False, indent=2),
        )

        messages = [
            SystemMessage(content=prompt),
            HumanMessage(content="请重新规划"),
        ]

        try:
            response = self.llm.invoke(messages)
            content = self._clean_json(response.content)
            result = json.loads(content)
            logger.info(f"重新规划结果: {result}")
            return result
        except Exception as e:
            logger.warning(f"重新规划失败: {e}")
            return {"action": "abort", "remaining_steps": [], "reasoning": str(e)}

    def _llm_plan(self, user_input: str) -> Dict[str, Any]:
        """使用 LLM 生成计划"""
        skills_info = self.registry.list_skills()
        prompt = PLAN_PROMPT.format(
            skills_json=json.dumps(skills_info, ensure_ascii=False, indent=2)
        )

        messages = [
            SystemMessage(content=prompt),
            HumanMessage(content=user_input),
        ]

        try:
            response = self.llm.invoke(messages)
            content = self._clean_json(response.content)
            result = json.loads(content)
            logger.info(f"意图分析结果: {result}")
            return result
        except (json.JSONDecodeError, Exception) as e:
            logger.warning(f"LLM 规划失败: {e}，回退到关键词匹配")
            return self._fallback_match(user_input)

    def _fallback_match(self, user_input: str) -> Dict[str, Any]:
        """回退：关键词匹配"""
        skill = self.registry.match_by_keywords(user_input)
        if skill:
            return {
                "intent": "keyword_match",
                "steps": [{"skill": skill.name, "sub_task": user_input, "confidence": 0.6}],
                "reasoning": f"关键词匹配: {skill.name}",
            }
        return {"intent": "general_chat", "steps": [], "reasoning": "未匹配"}

    @staticmethod
    def _clean_json(text: str) -> str:
        """清理 LLM 返回中可能的 markdown 代码块标记"""
        text = text.strip()
        if text.startswith("```"):
            # 去掉开头的 ```json 或 ```
            first_newline = text.find("\n")
            if first_newline != -1:
                text = text[first_newline + 1:]
            else:
                text = text[3:]
            # 去掉结尾的 ```
            if text.endswith("```"):
                text = text[:-3]
            text = text.strip()
        return text
