"""
Synthesizer — 最终综合器

在多 Skill 链式执行完成后，将 Scratchpad 中所有步骤的结果
综合成一个连贯、自然的最终回答。

这是 Claude Code 架构中的关键一环：
- 不是简单地返回最后一步的输出
- 而是理解用户的完整意图，将所有中间结果融合成最终回答
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.language_models import BaseChatModel
from loguru import logger

from .scratchpad import Scratchpad


SYNTHESIZE_PROMPT = """你是一个回答综合专家。用户提出了一个复杂请求，系统已经分步骤完成了所有子任务。

请根据以下信息，生成一个**连贯、自然、完整**的最终回答。

用户原始请求：
{user_input}

各步骤执行结果：
{steps_detail}

要求：
1. 将所有步骤的结果融合为一个完整的回答
2. 保持逻辑连贯，让用户能清楚看到每个子任务的结果
3. 使用自然的语言，不要出现"步骤1"、"步骤2"等机械化表述
4. 如果某个步骤失败了，说明失败原因并给出建议
5. 回答要直接面向用户，语气友好"""


class Synthesizer:
    """
    结果综合器

    在多步执行完成后，将 Scratchpad 中的所有结果
    综合成对用户友好的最终回答
    """

    def __init__(self, llm: BaseChatModel):
        self.llm = llm

    def synthesize(self, scratchpad: Scratchpad) -> str:
        """
        综合所有步骤结果，生成最终回答

        Args:
            scratchpad: 包含所有步骤记录的 Scratchpad

        Returns:
            综合后的最终回答文本
        """
        # 如果只有一步且成功，直接返回（无需综合）
        if len(scratchpad.steps) == 1 and scratchpad.steps[0].is_success:
            return scratchpad.steps[0].output

        # 构造步骤详情
        steps_detail = self._format_steps(scratchpad)

        prompt = SYNTHESIZE_PROMPT.format(
            user_input=scratchpad.user_input,
            steps_detail=steps_detail,
        )

        messages = [
            SystemMessage(content=prompt),
            HumanMessage(content="请生成最终回答"),
        ]

        try:
            response = self.llm.invoke(messages)
            result = response.content
            logger.info(f"综合器生成最终回答，长度: {len(result)}")
            return result
        except Exception as e:
            logger.error(f"综合器执行失败: {e}，回退到拼接模式")
            return self._fallback_concat(scratchpad)

    def _format_steps(self, scratchpad: Scratchpad) -> str:
        """将 Scratchpad 步骤格式化为可读文本"""
        parts = []
        for step in scratchpad.steps:
            status = "完成" if step.is_success else "失败"
            parts.append(
                f"[{status}] {step.skill} — {step.sub_task}\n"
                f"输出：{step.output or step.error or '无输出'}"
            )
        return "\n\n".join(parts)

    def _fallback_concat(self, scratchpad: Scratchpad) -> str:
        """综合器失败时的回退方案：简单拼接"""
        parts = []
        for step in scratchpad.steps:
            if step.is_success:
                parts.append(f"**{step.sub_task}**\n{step.output}")
            else:
                parts.append(f"**{step.sub_task}**\n（执行失败：{step.error}）")
        return "\n\n---\n\n".join(parts)
