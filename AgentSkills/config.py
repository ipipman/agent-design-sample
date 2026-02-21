"""
全局配置

从环境变量或 .env 文件中加载配置项。
被 agent/coordinator.py、dialogue/manager.py 等模块引用。
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

load_dotenv()

# ============================================================
# Agent 核心配置
# ============================================================
CONTEXT_TOKEN_BUDGET: int = int(os.getenv("CONTEXT_TOKEN_BUDGET", "4000"))
MAX_RETRY_PER_STEP: int = int(os.getenv("MAX_RETRY_PER_STEP", "2"))

# ============================================================
# 对话管理
# ============================================================
MAX_HISTORY_TURNS: int = int(os.getenv("MAX_HISTORY_TURNS", "20"))

# ============================================================
# LLM 配置
# ============================================================
OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
OPENAI_API_BASE: str = os.getenv("OPENAI_API_BASE", "")
OPENAI_MODEL: str = os.getenv("OPENAI_MODEL", "gpt-4.1")
MODEL_TEMPERATURE: float = float(os.getenv("MODEL_TEMPERATURE", "0.7"))

# ============================================================
# Skills 配置
# ============================================================
SKILLS_DIR: str = os.getenv("SKILLS_DIR", "skills")

# ============================================================
# 日志配置
# ============================================================
LOG_LEVEL: str = os.getenv("LOG_LEVEL", "INFO")
LOG_PROMPTS: bool = os.getenv("LOG_PROMPTS", "false").lower() == "true"
