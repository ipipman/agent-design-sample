"""
统一模型调用封装
基于 OpenAI 模型，支持自定义 base_url（代理）

特性：
- 透明的 Prompt 日志包装器：打印每次发给 LLM 的完整 Prompt
- 可通过环境变量 LOG_PROMPTS=true/false 控制是否打印
"""

from __future__ import annotations

import os
from typing import Any, List, Optional, Sequence

from dotenv import load_dotenv
from loguru import logger

load_dotenv()

# 是否打印发给模型的完整 Prompt（环境变量控制）
LOG_PROMPTS = os.getenv("LOG_PROMPTS", "true").lower() in ("true", "1", "yes")


# ============================================================
# Prompt 日志包装器
# ============================================================
class LoggingLLM:
    """
    透明代理：包装 LangChain 的 ChatModel，在 invoke 前打印完整 Prompt

    所有其他属性/方法都透传给底层模型，确保对 Planner / Executor / Synthesizer
    完全透明，零改动即可生效。
    """

    # 角色颜色映射（用于 Rich / loguru 日志）
    ROLE_LABELS = {
        "system": "🔧 SYSTEM",
        "human": "👤 HUMAN",
        "ai": "🤖 AI",
        "function": "⚙️ FUNCTION",
        "tool": "🔨 TOOL",
    }

    def __init__(self, llm):
        self._llm = llm
        self._call_count = 0

    def invoke(self, input: Any, config: Any = None, **kwargs) -> Any:
        """拦截 invoke 调用，打印 Prompt 后转发给底层模型"""
        self._call_count += 1

        if LOG_PROMPTS:
            self._log_prompt(input)

        response = self._llm.invoke(input, config=config, **kwargs)

        if LOG_PROMPTS:
            self._log_response(response)

        return response

    def _log_prompt(self, input: Any):
        """格式化并打印发送给模型的 Prompt"""
        separator = "=" * 70
        logger.info(f"\n{separator}")
        logger.info(f"📤 LLM 调用 #{self._call_count} — 发送 Prompt")
        logger.info(separator)

        # 处理不同输入类型
        if isinstance(input, str):
            logger.info(f"  [纯文本] {input}")
        elif isinstance(input, (list, tuple)):
            for i, msg in enumerate(input):
                role = getattr(msg, "type", "unknown")
                label = self.ROLE_LABELS.get(role, f"❓ {role.upper()}")
                content = getattr(msg, "content", str(msg))

                # 截取显示（太长的 content 折叠）
                if len(content) > 1500:
                    display = content[:1200] + f"\n... (共 {len(content)} 字符，已截断)"
                else:
                    display = content

                logger.info(f"\n  [{i+1}/{len(input)}] {label}")
                # 每行缩进 4 空格，方便阅读
                for line in display.split("\n"):
                    logger.info(f"    {line}")
        else:
            logger.info(f"  [其他类型: {type(input).__name__}] {str(input)[:500]}")

        logger.info(separator)

    def _log_response(self, response: Any):
        """打印模型返回的响应"""
        content = getattr(response, "content", str(response))
        separator = "-" * 70
        logger.info(f"\n{separator}")
        logger.info(f"📥 LLM 响应 #{self._call_count} — 长度 {len(content)} 字符")
        logger.info(separator)

        if len(content) > 800:
            display = content[:600] + f"\n... (共 {len(content)} 字符，已截断)"
        else:
            display = content

        for line in display.split("\n"):
            logger.info(f"    {line}")

        logger.info(separator)

    # ----------------------------------------------------------
    # 透传：将所有其他属性/方法代理到底层模型
    # ----------------------------------------------------------
    def __getattr__(self, name: str) -> Any:
        """透传所有未定义的属性到底层 LLM"""
        return getattr(self._llm, name)

    @property
    def call_count(self) -> int:
        """累计调用次数"""
        return self._call_count

    def __repr__(self):
        return f"<LoggingLLM wrapping={self._llm.__class__.__name__} calls={self._call_count}>"


# ============================================================
# 工厂函数
# ============================================================
def get_llm(
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    streaming: bool = False,
):
    """
    获取 OpenAI Chat 模型实例（自动包装 Prompt 日志）

    Args:
        model: 模型名称，默认从 config 读取
        temperature: 温度参数
        streaming: 是否启用流式输出

    Returns:
        LoggingLLM 包装后的 ChatOpenAI 实例
    """
    from langchain_openai import ChatOpenAI
    from config import OPENAI_API_BASE, OPENAI_MODEL, MODEL_TEMPERATURE

    _model = model or OPENAI_MODEL
    _temperature = temperature if temperature is not None else MODEL_TEMPERATURE

    logger.info(f"初始化 OpenAI 模型: {_model}, base_url={OPENAI_API_BASE}, temperature={_temperature}")
    logger.info(f"Prompt 日志: {'开启' if LOG_PROMPTS else '关闭'} (设置 LOG_PROMPTS=false 关闭)")

    raw_llm = ChatOpenAI(
        model=_model,
        temperature=_temperature,
        streaming=streaming,
        base_url=OPENAI_API_BASE,
    )

    return LoggingLLM(raw_llm)
