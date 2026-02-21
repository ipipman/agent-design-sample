"""
Scratchpad — 结构化工作记忆（上下文 Layer 2）

在三层上下文架构中作为「中间状态层」：
  Layer 1: UserInput  — 用户原始输入 + 意图
  Layer 2: Scratchpad — 步骤执行记录、结构化输出  ← 本模块
  Layer 3: Environment — Skill 元数据、工具、token 限制

核心机制：
- 不是简单的文本传递，而是维护一个结构化的中间状态字典
- 每个 Skill 执行后将结果写入 Scratchpad
- 后续步骤可读取【任意】前置步骤的结果，不只是上一步
- 支持错误恢复与重试记录
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional


class StepRecord:
    """单个执行步骤的记录"""

    def __init__(
        self,
        step: int,
        skill: str,
        sub_task: str,
    ):
        self.step = step
        self.skill = skill
        self.sub_task = sub_task
        self.status: str = "pending"  # pending | running | completed | failed
        self.output: str = ""
        self.error: Optional[str] = None
        self.retry_count: int = 0
        self.started_at: Optional[str] = None
        self.finished_at: Optional[str] = None

    def mark_running(self):
        self.status = "running"
        self.started_at = datetime.now().isoformat()

    def mark_completed(self, output: str):
        self.status = "completed"
        self.output = output
        self.finished_at = datetime.now().isoformat()

    def mark_failed(self, error: str):
        self.status = "failed"
        self.error = error
        self.finished_at = datetime.now().isoformat()

    def mark_retried(self):
        """标记为正在重试（状态回到 running，计数 +1）"""
        self.status = "running"
        self.retry_count += 1
        self.error = None
        self.started_at = datetime.now().isoformat()
        self.finished_at = None

    @property
    def is_done(self) -> bool:
        return self.status in ("completed", "failed")

    @property
    def is_success(self) -> bool:
        return self.status == "completed"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "step": self.step,
            "skill": self.skill,
            "sub_task": self.sub_task,
            "status": self.status,
            "output": self.output,
            "error": self.error,
            "retry_count": self.retry_count,
        }

    def __repr__(self):
        return f"<Step {self.step} [{self.status}] {self.skill}>"


class Scratchpad:
    """
    结构化工作记忆

    核心职责:
    1. 保存原始用户输入
    2. 按步骤记录每个 Skill 的执行状态和输出
    3. 提供结构化的上下文供后续步骤读取
    4. 支持错误恢复（重试记录）
    5. 最终综合输出
    """

    def __init__(self, user_input: str):
        self.user_input = user_input
        self.steps: List[StepRecord] = []
        self.final_output: Optional[str] = None
        self.created_at = datetime.now().isoformat()

    def add_step(self, skill: str, sub_task: str) -> StepRecord:
        """添加一个执行步骤"""
        step_num = len(self.steps) + 1
        record = StepRecord(step=step_num, skill=skill, sub_task=sub_task)
        self.steps.append(record)
        return record

    def get_step(self, step_num: int) -> Optional[StepRecord]:
        """获取指定步骤"""
        if 1 <= step_num <= len(self.steps):
            return self.steps[step_num - 1]
        return None

    def get_last_output(self) -> str:
        """获取最近一个成功步骤的输出"""
        for step in reversed(self.steps):
            if step.is_success:
                return step.output
        return ""

    def get_all_outputs(self) -> Dict[str, str]:
        """获取所有已完成步骤的输出（按 skill 名称和步骤编号双重索引）"""
        outputs = {}
        for step in self.steps:
            if step.is_success:
                outputs[step.skill] = step.output
                outputs[f"step_{step.step}"] = step.output
        return outputs

    def get_summary(self) -> str:
        """
        获取 Scratchpad 的状态摘要

        用途：
        - ReAct 重规划时传递给 Planner
        - 审计日志
        - 调试

        Returns:
            所有步骤的状态和输出摘要（每步输出截取前 100 字符）
        """
        lines = []
        for s in self.steps:
            output_preview = ""
            if s.output:
                output_preview = s.output[:100]
            elif s.error:
                output_preview = f"错误: {s.error[:80]}"
            lines.append(
                f"步骤 {s.step} ({s.skill}): [{s.status}] {s.sub_task} → {output_preview}"
            )
        return "\n".join(lines)

    @property
    def completed_steps(self) -> List[StepRecord]:
        return [s for s in self.steps if s.is_success]

    @property
    def failed_steps(self) -> List[StepRecord]:
        return [s for s in self.steps if s.status == "failed"]

    @property
    def all_done(self) -> bool:
        return all(s.is_done for s in self.steps)

    @property
    def success_count(self) -> int:
        return len(self.completed_steps)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "user_input": self.user_input,
            "steps": [s.to_dict() for s in self.steps],
            "final_output": self.final_output,
            "created_at": self.created_at,
        }

    def __repr__(self):
        done = sum(1 for s in self.steps if s.is_done)
        return f"<Scratchpad steps={len(self.steps)} done={done}>"
