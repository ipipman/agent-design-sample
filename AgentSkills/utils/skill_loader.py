"""
Skill 加载器
负责发现、解析和加载 Skill 目录中的所有技能
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from loguru import logger


@dataclass
class SkillMetadata:
    """Skill 元数据结构"""

    name: str
    description: str = ""
    triggers: List[str] = field(default_factory=list)
    tags: List[str] = field(default_factory=list)
    version: str = "1.0.0"
    author: str = ""
    tools: List[Any] = field(default_factory=list)         # 工具绑定（字符串或字典）
    modes: List[Dict[str, Any]] = field(default_factory=list)  # 子模式定义
    input_format: str = ""                                  # 输入格式约定
    output_format: str = ""                                 # 输出格式约定
    glossary: Dict[str, str] = field(default_factory=dict)  # 术语表
    extra: Dict[str, Any] = field(default_factory=dict)     # 其他扩展字段


@dataclass
class Skill:
    """
    代表一个可被 Agent 加载和执行的技能

    Attributes:
        name: 技能名称
        path: 技能目录路径
        metadata: 解析后的元数据
        prompt_template: 提示模板内容
        has_executor: 是否有自定义执行逻辑
        full_description: SKILL.md body 部分的完整文档（包含示例、约束等）
    """

    name: str
    path: Path
    metadata: SkillMetadata
    prompt_template: str = ""
    has_executor: bool = False
    full_description: str = ""  # SKILL.md 的 body，包含详细文档

    def __repr__(self):
        return f"<Skill '{self.name}' triggers={self.metadata.triggers} modes={len(self.metadata.modes)}>"


def parse_skill_md(content: str) -> Dict[str, Any]:
    """
    解析 SKILL.md 文件中的 YAML front matter 和正文

    Args:
        content: SKILL.md 文件的完整内容

    Returns:
        包含 'frontmatter'（字典）和 'body'（字符串）的字典
    """
    frontmatter = {}
    body = content

    # 匹配 YAML front matter（--- ... ---）
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)", content, re.DOTALL)
    if match:
        try:
            frontmatter = yaml.safe_load(match.group(1)) or {}
        except yaml.YAMLError as e:
            logger.warning(f"解析 SKILL.md front matter 失败: {e}")
        body = match.group(2).strip()

    return {"frontmatter": frontmatter, "body": body}


def load_skill(skill_dir: Path) -> Optional[Skill]:
    """
    从指定目录加载单个 Skill

    Args:
        skill_dir: Skill 目录路径

    Returns:
        Skill 实例，加载失败返回 None
    """
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        logger.debug(f"跳过 {skill_dir.name}: 缺少 SKILL.md")
        return None

    # 解析元数据
    raw = skill_md.read_text(encoding="utf-8")
    parsed = parse_skill_md(raw)
    fm = parsed["frontmatter"]

    # 已知字段集合
    known_fields = {
        "name", "description", "triggers", "tags", "version", "author",
        "tools", "modes", "input_format", "output_format", "glossary",
    }

    metadata = SkillMetadata(
        name=fm.get("name", skill_dir.name),
        description=fm.get("description", parsed["body"][:200]),
        triggers=fm.get("triggers", []),
        tags=fm.get("tags", []),
        version=fm.get("version", "1.0.0"),
        author=fm.get("author", ""),
        tools=fm.get("tools", []),
        modes=fm.get("modes", []),
        input_format=fm.get("input_format", ""),
        output_format=fm.get("output_format", ""),
        glossary=fm.get("glossary", {}),
        extra={k: v for k, v in fm.items() if k not in known_fields},
    )

    # 加载 prompt 模板
    prompt_template = ""
    template_file = skill_dir / "prompt.template"
    if template_file.exists():
        prompt_template = template_file.read_text(encoding="utf-8")

    # 检查是否有 executor
    has_executor = (skill_dir / "executor.py").exists()

    skill = Skill(
        name=metadata.name,
        path=skill_dir,
        metadata=metadata,
        prompt_template=prompt_template,
        has_executor=has_executor,
        full_description=parsed["body"],
    )

    logger.info(f"已加载 Skill: {skill}")
    return skill


def discover_skills(skills_dir: str | Path) -> Dict[str, Skill]:
    """
    发现并加载指定目录下所有 Skill

    Args:
        skills_dir: Skills 根目录路径

    Returns:
        {skill_name: Skill} 字典
    """
    skills_path = Path(skills_dir)
    if not skills_path.exists():
        logger.warning(f"Skills 目录不存在: {skills_path}")
        return {}

    skills = {}
    for child in sorted(skills_path.iterdir()):
        if child.is_dir() and not child.name.startswith(("_", ".")):
            skill = load_skill(child)
            if skill is not None:
                skills[skill.name] = skill

    logger.info(f"共发现 {len(skills)} 个 Skill: {list(skills.keys())}")
    return skills
