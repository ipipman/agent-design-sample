"""
交互协议定义
定义模型 ⇆ Skills ⇆ 外部工具三者间的标准 Request/Response 格式
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional
import json


class ActionType(Enum):
    """动作类型"""
    INVOKE_SKILL = "invoke_skill"
    INVOKE_TOOL = "invoke_tool"
    DEFAULT_CHAIN = "default_chain"
    CLARIFY = "clarify"  # 需要用户澄清


@dataclass
class AgentRequest:
    """
    标准化请求格式

    用于将用户输入 + 上下文 + 可用能力打包成统一格式
    传递给 LLM 或 Agent 处理
    """

    input: str
    context: List[Dict[str, Any]] = field(default_factory=list)
    available_skills: List[Dict[str, str]] = field(default_factory=list)
    available_tools: List[Dict[str, str]] = field(default_factory=list)
    session_id: Optional[str] = None
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "input": self.input,
            "context": self.context,
            "availableSkills": self.available_skills,
            "availableTools": self.available_tools,
            "sessionId": self.session_id,
            "timestamp": self.timestamp,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)


@dataclass
class AgentResponse:
    """
    标准化响应格式

    LLM / Skill / Tool 的统一输出格式
    """

    action: ActionType
    content: str = ""
    skill: Optional[str] = None
    tool: Optional[str] = None
    arguments: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)
    success: bool = True
    timestamp: str = field(default_factory=lambda: datetime.now().isoformat())

    def to_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action.value,
            "content": self.content,
            "skill": self.skill,
            "tool": self.tool,
            "arguments": self.arguments,
            "metadata": self.metadata,
            "success": self.success,
            "timestamp": self.timestamp,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=2)

    @classmethod
    def from_skill_result(cls, skill_name: str, output: str, success: bool = True):
        """从 Skill 执行结果创建"""
        return cls(
            action=ActionType.INVOKE_SKILL,
            content=output,
            skill=skill_name,
            success=success,
        )

    @classmethod
    def from_default(cls, content: str):
        """从默认对话链创建"""
        return cls(
            action=ActionType.DEFAULT_CHAIN,
            content=content,
        )
