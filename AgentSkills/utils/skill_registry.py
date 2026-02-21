"""
Skill 注册表
管理所有已加载的 Skill，提供查询、匹配和动态加载能力
"""

from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from loguru import logger

from .skill_loader import Skill, discover_skills, load_skill


class SkillRegistry:
    """
    Skill 注册表 - 管理技能的生命周期

    支持:
    - 初始化时批量加载
    - 运行时动态注册/注销
    - 基于关键词的 Skill 匹配
    - 列出所有可用 Skill 及其元数据
    """

    def __init__(self, skills_dir: Optional[str | Path] = None):
        self._skills: Dict[str, Skill] = {}
        if skills_dir:
            self.load_all(skills_dir)

    def load_all(self, skills_dir: str | Path) -> None:
        """从目录批量加载所有 Skill"""
        loaded = discover_skills(skills_dir)
        self._skills.update(loaded)

    def register(self, skill: Skill) -> None:
        """动态注册一个 Skill"""
        self._skills[skill.name] = skill
        logger.info(f"已注册 Skill: {skill.name}")

    def unregister(self, name: str) -> bool:
        """注销一个 Skill"""
        if name in self._skills:
            del self._skills[name]
            logger.info(f"已注销 Skill: {name}")
            return True
        return False

    def get(self, name: str) -> Optional[Skill]:
        """按名称获取 Skill"""
        return self._skills.get(name)

    def list_skills(self) -> List[Dict]:
        """列出所有 Skill 的摘要信息（用于传递给 LLM）"""
        result = []
        for s in self._skills.values():
            info = {
                "name": s.name,
                "description": s.metadata.description,
                "triggers": s.metadata.triggers,
                "tags": s.metadata.tags,
            }
            # 如果有子模式，也传递给 Planner
            if s.metadata.modes:
                info["modes"] = [
                    {"name": m.get("name", ""), "description": m.get("description", "")}
                    for m in s.metadata.modes
                ]
            result.append(info)
        return result

    def match_by_keywords(self, text: str) -> Optional[Skill]:
        """
        基于关键词匹配 Skill

        检查顺序:
        1. 精确名称匹配
        2. trigger 关键词匹配
        3. tag 匹配
        4. 描述中的关键词匹配

        Args:
            text: 用户输入文本

        Returns:
            最匹配的 Skill，未匹配到返回 None
        """
        text_lower = text.lower()

        # 1. 精确名称匹配
        for name, skill in self._skills.items():
            if name.lower() in text_lower:
                return skill

        # 2. trigger 关键词匹配
        best_match: Optional[Skill] = None
        best_score = 0
        for skill in self._skills.values():
            score = 0
            for trigger in skill.metadata.triggers:
                if trigger.lower() in text_lower:
                    score += 2  # trigger 权重更高
            for tag in skill.metadata.tags:
                if tag.lower() in text_lower:
                    score += 1
            if score > best_score:
                best_score = score
                best_match = skill

        if best_match:
            logger.info(
                f"关键词匹配到 Skill: {best_match.name} (score={best_score})"
            )
            return best_match

        return None

    def match_by_intent(self, intent: str) -> Optional[Skill]:
        """
        基于意图标签匹配 Skill

        Args:
            intent: 意图标签（由 LLM 分析得出）

        Returns:
            匹配的 Skill
        """
        intent_lower = intent.lower()
        for skill in self._skills.values():
            if intent_lower in [t.lower() for t in skill.metadata.tags]:
                return skill
            if intent_lower in [t.lower() for t in skill.metadata.triggers]:
                return skill
        return None

    @property
    def count(self) -> int:
        return len(self._skills)

    @property
    def names(self) -> List[str]:
        return list(self._skills.keys())

    def __contains__(self, name: str) -> bool:
        return name in self._skills

    def __repr__(self):
        return f"<SkillRegistry skills={self.names}>"
