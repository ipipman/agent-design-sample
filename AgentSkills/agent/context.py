"""
AgentContext — 结构化三层上下文管理器

设计原则（五大原则）：
  1. 模块化 — 分为三层，各 Skill 可按需读写不同部分
  2. 结构化 — 每层都有明确 schema，JSON 可序列化
  3. 渐进式更新 — 每个 Skill 执行后增量写入，而不是一次性拼全量
  4. 可审计 — 所有读写操作都记入审计日志，便于调试与复盘
  5. 可控大小 — 提供 token 预算，超限时自动压缩/摘要

三层结构：
  ┌────────────────────────────────────────┐
  │ Layer 1: User Input（用户输入层）       │
  │   原始指令、解析后的意图、约束条件     │
  ├────────────────────────────────────────┤
  │ Layer 2: Scratchpad（中间状态层）       │
  │   步骤执行记录、结构化输出             │
  ├────────────────────────────────────────┤
  │ Layer 3: Environment（环境信息层）      │
  │   Skill 元数据、可用工具、token 限制   │
  └────────────────────────────────────────┘

典型流程：
  1. Coordinator 创建 AgentContext
  2. Planner 读取 Layer1 + Layer3 → 生成计划，写回 Layer1.plan_steps
  3. 每步执行：
     - Coordinator 调用 ctx.build_step_input(step_num) 构建精准输入
     - Executor 执行 Skill
     - 结果通过 ctx.complete_step() 写回 Layer2
  4. Synthesizer 读取 Layer1 + Layer2 → 生成最终回答
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Dict, List, Optional

from loguru import logger

from .scratchpad import Scratchpad


# ============================================================
# 常量
# ============================================================
DEFAULT_TOKEN_BUDGET = 4000  # 单步上下文默认 token 预算
CHARS_PER_TOKEN = 3.5       # 中英文混合的粗略估算比


# ============================================================
# 审计日志
# ============================================================
class ContextOp(str, Enum):
    """上下文操作类型"""
    READ = "read"
    WRITE = "write"
    DELETE = "delete"
    COMPRESS = "compress"


@dataclass
class AuditEntry:
    """单条审计记录"""
    timestamp: str
    layer: str          # user_input | scratchpad | environment
    op: ContextOp
    key: str
    source: str         # 操作发起方（如 skill 名称或 coordinator）
    detail: str = ""    # 附加信息

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "layer": self.layer,
            "op": self.op.value,
            "key": self.key,
            "source": self.source,
            "detail": self.detail,
        }


# ============================================================
# Layer 1: 用户输入层
# ============================================================
@dataclass
class UserInputLayer:
    """
    用户输入层

    存储原始输入以及 Planner 解析后的意图和步骤计划，
    供后续所有步骤引用。
    """
    raw_input: str = ""                                     # 用户原始输入
    intent: str = ""                                        # 解析后的意图
    plan_steps: List[Dict[str, Any]] = field(default_factory=list)  # Planner 分解的步骤
    constraints: Dict[str, Any] = field(default_factory=dict)       # 用户约束条件

    def to_dict(self) -> Dict[str, Any]:
        return {
            "raw_input": self.raw_input,
            "intent": self.intent,
            "plan_steps": self.plan_steps,
            "constraints": self.constraints,
        }


# ============================================================
# Layer 3: 环境信息层
# ============================================================
@dataclass
class EnvironmentLayer:
    """
    环境信息层

    存储 Skill 描述、可用工具、token 限制等元信息。
    帮助 Executor 精确构建 Prompt，帮助上下文管理器做大小控制。
    """
    skill_descriptions: Dict[str, str] = field(default_factory=dict)
    available_tools: List[str] = field(default_factory=list)
    token_budget: int = DEFAULT_TOKEN_BUDGET
    user_preferences: Dict[str, Any] = field(default_factory=dict)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "skill_descriptions": self.skill_descriptions,
            "available_tools": self.available_tools,
            "token_budget": self.token_budget,
            "user_preferences": self.user_preferences,
            "metadata": self.metadata,
        }


# ============================================================
# 核心类: AgentContext
# ============================================================
class AgentContext:
    """
    三层结构化上下文管理器

    核心解决的问题（旧设计的缺陷）：
      旧: 第一步用原始 user_input，后续步骤 pad.build_context_for_step()
      新: 每一步统一由 build_step_input() 构建：
          - 以 sub_task 为主指令（而不是原始 user_input）
          - 前置步骤的结果作为参考上下文
          - 受 token_budget 约束，超限时自动压缩
    """

    def __init__(
        self,
        user_input: str,
        token_budget: int = DEFAULT_TOKEN_BUDGET,
    ):
        # Layer 1: 用户输入层
        self.user_input = UserInputLayer(raw_input=user_input)

        # Layer 2: 中间状态层（复用 Scratchpad）
        self.scratchpad = Scratchpad(user_input=user_input)

        # Layer 3: 环境信息层
        self.environment = EnvironmentLayer(token_budget=token_budget)

        # 审计日志
        self._audit_log: List[AuditEntry] = []

        # 元数据
        self.created_at = datetime.now().isoformat()

        logger.debug(f"AgentContext 已创建, token_budget={token_budget}")

    # ----------------------------------------------------------
    # 审计辅助
    # ----------------------------------------------------------
    def _audit(
        self,
        layer: str,
        op: ContextOp,
        key: str,
        source: str,
        detail: str = "",
    ):
        entry = AuditEntry(
            timestamp=datetime.now().isoformat(),
            layer=layer,
            op=op,
            key=key,
            source=source,
            detail=detail[:200],
        )
        self._audit_log.append(entry)

    # ----------------------------------------------------------
    # Layer 1: 用户输入层操作
    # ----------------------------------------------------------
    def set_intent(self, intent: str, source: str = "planner"):
        """设置解析后的意图"""
        self.user_input.intent = intent
        self._audit("user_input", ContextOp.WRITE, "intent", source, intent[:100])

    def set_plan_steps(self, steps: List[Dict[str, Any]], source: str = "planner"):
        """设置计划步骤"""
        self.user_input.plan_steps = steps
        self._audit("user_input", ContextOp.WRITE, "plan_steps", source, f"{len(steps)} steps")

    def set_constraint(self, key: str, value: Any, source: str = "user"):
        """设置用户约束"""
        self.user_input.constraints[key] = value
        self._audit("user_input", ContextOp.WRITE, f"constraints.{key}", source)

    # ----------------------------------------------------------
    # Layer 2: Scratchpad 操作（带审计的代理方法）
    # ----------------------------------------------------------
    def add_step(self, skill: str, sub_task: str, source: str = "planner"):
        """向 Scratchpad 添加步骤"""
        record = self.scratchpad.add_step(skill=skill, sub_task=sub_task)
        self._audit("scratchpad", ContextOp.WRITE, f"step_{record.step}", source, sub_task[:100])
        return record

    def complete_step(self, step_num: int, output: str, source: str = "executor"):
        """标记步骤完成"""
        step = self.scratchpad.get_step(step_num)
        if step:
            step.mark_completed(output)
            self._audit(
                "scratchpad", ContextOp.WRITE, f"step_{step_num}.output",
                source, f"len={len(output)}",
            )

    def fail_step(self, step_num: int, error: str, source: str = "executor"):
        """标记步骤失败"""
        step = self.scratchpad.get_step(step_num)
        if step:
            step.mark_failed(error)
            self._audit("scratchpad", ContextOp.WRITE, f"step_{step_num}.error", source, error[:100])

    def read_step_output(self, step_num: int, reader: str = "executor") -> str:
        """读取指定步骤的输出（带审计）"""
        step = self.scratchpad.get_step(step_num)
        output = step.output if step and step.is_success else ""
        self._audit("scratchpad", ContextOp.READ, f"step_{step_num}.output", reader)
        return output

    def read_all_outputs(self, reader: str = "executor") -> Dict[str, str]:
        """读取所有步骤输出"""
        outputs = self.scratchpad.get_all_outputs()
        self._audit("scratchpad", ContextOp.READ, "all_outputs", reader, f"{len(outputs)} entries")
        return outputs

    # ----------------------------------------------------------
    # Layer 3: 环境层操作
    # ----------------------------------------------------------
    def set_skill_descriptions(self, descriptions: Dict[str, str], source: str = "registry"):
        """设置可用 Skill 描述"""
        self.environment.skill_descriptions = descriptions
        self._audit("environment", ContextOp.WRITE, "skill_descriptions", source)

    def set_available_tools(self, tools: List[str], source: str = "registry"):
        """设置可用工具"""
        self.environment.available_tools = tools
        self._audit("environment", ContextOp.WRITE, "available_tools", source)

    def set_metadata(self, key: str, value: Any, source: str = "system"):
        """设置环境元信息"""
        self.environment.metadata[key] = value
        self._audit("environment", ContextOp.WRITE, f"metadata.{key}", source)

    # ----------------------------------------------------------
    # 核心方法: 为每一步构建精准的 Skill 输入
    # ----------------------------------------------------------
    def build_step_input(self, step_num: int, reader: str = "executor") -> str:
        """
        为指定步骤构建 Skill 输入（核心方法）

        设计理念：
        - **每一步**都以 Planner 分解的 sub_task 为主指令
          （而不是第一步用原始 user_input、后面用 Scratchpad）
        - 原始请求作为背景参考附在后面
        - 前置步骤的结果作为参考上下文
        - 受 token_budget 约束，超限时自动压缩

        返回格式：
            当前任务：<sub_task>

            --- 参考信息 ---
            用户原始请求：<raw_input>

            前置步骤结果：
            [步骤 1] translate_skill — 将 hello 翻译为中文
            结果：你好
        """
        step = self.scratchpad.get_step(step_num)
        if not step:
            return self.user_input.raw_input

        self._audit("scratchpad", ContextOp.READ, f"build_step_input({step_num})", reader)

        # ---- 主指令：当前步骤的 sub_task ----
        main_instruction = f"当前任务：{step.sub_task}"

        # ---- 参考信息 ----
        ref_parts: List[str] = []

        # 1) 原始请求（背景）
        ref_parts.append(f"用户原始请求：{self.user_input.raw_input}")

        # 2) 前置步骤结果
        prev_outputs: List[str] = []
        for prev in self.scratchpad.steps:
            if prev.step >= step_num:
                break
            if prev.is_success and prev.output:
                prev_outputs.append(
                    f"[步骤 {prev.step}] {prev.skill} — {prev.sub_task}\n"
                    f"结果：{prev.output}"
                )

        if prev_outputs:
            ref_parts.append("前置步骤结果：\n" + "\n\n".join(prev_outputs))

        # 3) 约束条件
        if self.user_input.constraints:
            constraint_lines = [f"- {k}: {v}" for k, v in self.user_input.constraints.items()]
            ref_parts.append("约束条件：\n" + "\n".join(constraint_lines))

        # ---- 组装 ----
        reference = "\n\n".join(ref_parts)

        # ---- token 预算控制（原则5: 可控大小）----
        budget = self.environment.token_budget
        max_chars = int(budget * CHARS_PER_TOKEN)

        if len(main_instruction) + len(reference) + 20 > max_chars:
            reference = self._compress_reference(reference, max_chars - len(main_instruction) - 20)
            self._audit(
                "scratchpad", ContextOp.COMPRESS, f"step_{step_num}_context",
                reader, f"compressed to ~{max_chars} chars",
            )

        if reference:
            return f"{main_instruction}\n\n--- 参考信息 ---\n{reference}"
        return main_instruction

    def _compress_reference(self, reference: str, max_chars: int) -> str:
        """
        压缩参考信息以适配 token 预算

        策略:
        1. 始终保留原始请求（第一段）
        2. 只保留最近一步的完整输出
        3. 更早的步骤只保留摘要
        """
        if max_chars <= 0:
            return ""

        paragraphs = reference.split("\n\n")

        # 第一段是原始请求，始终保留
        compressed = [paragraphs[0]] if paragraphs else []
        remaining = max_chars - len(compressed[0]) if compressed else max_chars

        # 后续段落：从后往前保留（最近的步骤优先）
        other_parts = paragraphs[1:] if len(paragraphs) > 1 else []
        kept: List[str] = []
        for part in reversed(other_parts):
            if len(part) <= remaining:
                kept.insert(0, part)
                remaining -= len(part)
            elif remaining > 100:
                kept.insert(0, part[:remaining - 20] + "\n... (已压缩)")
                remaining = 0
                break
            else:
                break

        compressed.extend(kept)
        return "\n\n".join(compressed)

    # ----------------------------------------------------------
    # 单 Skill 场景：构建输入（不经过多步 Scratchpad）
    # ----------------------------------------------------------
    def build_single_skill_input(self, sub_task: str = "", reader: str = "executor") -> str:
        """
        单 Skill 执行时构建输入

        如果 Planner 给出了 sub_task，以 sub_task 为主指令；
        否则直接用原始输入。
        """
        self._audit("user_input", ContextOp.READ, "single_skill_input", reader)
        if sub_task and sub_task != self.user_input.raw_input:
            return f"当前任务：{sub_task}\n\n用户原始请求：{self.user_input.raw_input}"
        return self.user_input.raw_input

    # ----------------------------------------------------------
    # 序列化
    # ----------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        """完整上下文快照（三层 + 审计统计）"""
        return {
            "user_input": self.user_input.to_dict(),
            "scratchpad": self.scratchpad.to_dict(),
            "environment": self.environment.to_dict(),
            "created_at": self.created_at,
            "audit_log_count": len(self._audit_log),
        }

    # ----------------------------------------------------------
    # 审计
    # ----------------------------------------------------------
    def get_audit_log(self, last_n: Optional[int] = None) -> List[Dict[str, Any]]:
        """获取审计日志"""
        entries = self._audit_log[-last_n:] if last_n else self._audit_log
        return [e.to_dict() for e in entries]

    def get_audit_summary(self) -> Dict[str, int]:
        """审计统计摘要：按 layer.op 计数"""
        summary: Dict[str, int] = {}
        for entry in self._audit_log:
            key = f"{entry.layer}.{entry.op.value}"
            summary[key] = summary.get(key, 0) + 1
        return summary

    def __repr__(self):
        steps = len(self.scratchpad.steps)
        audits = len(self._audit_log)
        return f"<AgentContext steps={steps} audits={audits} budget={self.environment.token_budget}>"
