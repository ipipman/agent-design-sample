"""
对话管理器
管理多轮对话上下文、会话状态和消息历史
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from loguru import logger

from config import MAX_HISTORY_TURNS


class Message:
    """单条消息"""

    def __init__(
        self,
        role: str,
        content: str,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        self.role = role  # 'user' | 'assistant' | 'system'
        self.content = content
        self.metadata = metadata or {}
        self.timestamp = datetime.now().isoformat()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "role": self.role,
            "content": self.content,
            "metadata": self.metadata,
            "timestamp": self.timestamp,
        }


class Session:
    """单个对话会话"""

    def __init__(self, session_id: Optional[str] = None):
        self.session_id = session_id or str(uuid.uuid4())[:8]
        self.messages: List[Message] = []
        self.context: Dict[str, Any] = {}
        self.created_at = datetime.now().isoformat()
        self.skills_used: List[str] = []

    def add_message(self, role: str, content: str, metadata: Optional[Dict] = None):
        """添加消息"""
        msg = Message(role=role, content=content, metadata=metadata)
        self.messages.append(msg)
        return msg

    def add_user_message(self, content: str) -> Message:
        return self.add_message("user", content)

    def add_assistant_message(
        self, content: str, skill_used: Optional[str] = None
    ) -> Message:
        metadata = {}
        if skill_used:
            metadata["skill_used"] = skill_used
            if skill_used not in self.skills_used:
                self.skills_used.append(skill_used)
        return self.add_message("assistant", content, metadata)

    def get_history(self, max_turns: Optional[int] = None) -> List[Dict]:
        """获取对话历史（用于传递给 LLM）"""
        limit = max_turns or MAX_HISTORY_TURNS
        recent = self.messages[-limit * 2 :] if limit else self.messages
        return [m.to_dict() for m in recent]

    def set_context(self, key: str, value: Any):
        """设置会话级上下文"""
        self.context[key] = value

    def get_context(self, key: str, default: Any = None) -> Any:
        return self.context.get(key, default)

    @property
    def turn_count(self) -> int:
        return len([m for m in self.messages if m.role == "user"])

    def __repr__(self):
        return f"<Session {self.session_id} turns={self.turn_count}>"


class DialogueManager:
    """
    对话管理器

    管理多个会话，维护对话状态
    """

    def __init__(self):
        self._sessions: Dict[str, Session] = {}
        self._current_session_id: Optional[str] = None

    def create_session(self, session_id: Optional[str] = None) -> Session:
        """创建新会话"""
        session = Session(session_id=session_id)
        self._sessions[session.session_id] = session
        self._current_session_id = session.session_id
        logger.info(f"创建新会话: {session.session_id}")
        return session

    def get_session(self, session_id: str) -> Optional[Session]:
        """获取指定会话"""
        return self._sessions.get(session_id)

    @property
    def current_session(self) -> Optional[Session]:
        """获取当前活跃会话"""
        if self._current_session_id:
            return self._sessions.get(self._current_session_id)
        return None

    def get_or_create_session(self, session_id: Optional[str] = None) -> Session:
        """获取或创建会话"""
        if session_id and session_id in self._sessions:
            self._current_session_id = session_id
            return self._sessions[session_id]
        return self.create_session(session_id)

    def list_sessions(self) -> List[Dict]:
        """列出所有会话摘要"""
        return [
            {
                "session_id": s.session_id,
                "turns": s.turn_count,
                "created_at": s.created_at,
                "skills_used": s.skills_used,
            }
            for s in self._sessions.values()
        ]

    def close_session(self, session_id: str) -> bool:
        """关闭会话"""
        if session_id in self._sessions:
            del self._sessions[session_id]
            if self._current_session_id == session_id:
                self._current_session_id = None
            logger.info(f"关闭会话: {session_id}")
            return True
        return False
