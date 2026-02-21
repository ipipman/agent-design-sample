"""
Agent 协调器 — 系统的核心调度中心

重构后的上下文驱动架构：

    用户输入
       ↓
    创建 AgentContext（三层上下文）
       ↓
    Planner → 写入 Layer1.intent + Layer1.plan_steps
       ↓
    逐步执行:
      ctx.build_step_input(n) → Executor → ctx.complete_step(n)
       ↓
    错误恢复 (ReAct 重规划, 使用 scratchpad.get_summary())
       ↓
    Synthesizer (读取 Layer1 + Layer2)
       ↓
    返回给用户 + 审计日志

设计原则:
1. 模块化 — 三层分离，各组件只操作自己需要的层
2. 结构化 — 所有状态通过 AgentContext 的 typed 方法读写
3. 渐进式更新 — 每步执行后增量写入 Scratchpad
4. 可审计 — 所有操作自动记录到 audit_log
5. 可控大小 — build_step_input() 内置 token 预算控制
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from langchain_core.language_models import BaseChatModel
from loguru import logger

from .context import AgentContext
from .planner import AgentPlanner
from .executor import AgentExecutor
from .synthesizer import Synthesizer
from config import CONTEXT_TOKEN_BUDGET, MAX_RETRY_PER_STEP
from utils.skill_registry import SkillRegistry


class AgentCoordinator:
    """
    Agent 协调器

    整合 Planner + Executor + AgentContext + Synthesizer
    所有执行状态通过 AgentContext 管理（不再直接操作 Scratchpad）
    """

    def __init__(
        self,
        llm: BaseChatModel,
        registry: SkillRegistry,
        use_llm_routing: bool = True,
    ):
        self.llm = llm
        self.registry = registry
        self.use_llm_routing = use_llm_routing

        self.planner = AgentPlanner(llm=llm, registry=registry)
        self.executor = AgentExecutor(llm=llm)
        self.synthesizer = Synthesizer(llm=llm)

        # 执行追踪（轻量级，用于 /trace 命令）
        self._trace: List[Dict[str, Any]] = []
        # 最近一次执行的 AgentContext（用于 /audit 命令）
        self._last_context: Optional[AgentContext] = None

    def handle(
        self,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        history: Optional[List[Dict]] = None,
        force_skill: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        处理用户输入的主入口

        Returns:
            {
                "response": 最终回答,
                "skill_used": 使用的 Skill（字符串或列表）,
                "plan": 执行计划,
                "context": AgentContext 快照 (dict),
                "success": 是否成功,
            }
        """
        logger.info(f"收到用户输入: {user_input[:100]}...")

        # ==============================
        # 阶段 0: 创建 AgentContext
        # ==============================
        ctx = AgentContext(
            user_input=user_input,
            token_budget=CONTEXT_TOKEN_BUDGET,
        )

        # 写入环境信息 (Layer 3)
        skill_descs = {s["name"]: s["description"] for s in self.registry.list_skills()}
        ctx.set_skill_descriptions(skill_descs, source="coordinator")

        # 如果有额外上下文，写入约束
        if context:
            for k, v in context.items():
                ctx.set_constraint(k, v, source="user")

        # ==============================
        # 阶段 1: 规划 (Planner) → 写入 Layer 1
        # ==============================
        if force_skill and force_skill in self.registry:
            plan = {
                "action": "invoke_skill",
                "intent": f"强制使用 {force_skill}",
                "steps": [{"skill": force_skill, "sub_task": user_input, "confidence": 1.0}],
                "skill_name": force_skill,
                "reasoning": f"强制使用: {force_skill}",
            }
        else:
            plan = self.planner.plan(user_input, use_llm=self.use_llm_routing)

        # 写入意图和步骤到 Layer 1
        ctx.set_intent(plan.get("intent", plan.get("reasoning", "")), source="planner")
        ctx.set_plan_steps(plan.get("steps", []), source="planner")

        logger.info(f"执行计划: {plan}")
        self._trace.append({"phase": "planning", "plan": plan})
        self._last_context = ctx

        action = plan.get("action", "default_chain")
        steps = plan.get("steps", [])

        # ==============================
        # 阶段 2: 执行
        # ==============================

        # --- 多 Skill 链式执行 ---
        if action == "invoke_skills" and len(steps) > 1:
            return self._execute_chain(
                ctx=ctx,
                steps=steps,
                history=history,
                plan=plan,
                context=context,
            )

        # --- 单 Skill 执行 ---
        if action == "invoke_skill" and steps:
            skill_name = steps[0].get("skill") or plan.get("skill_name")
            sub_task = steps[0].get("sub_task", user_input)
            skill = self.registry.get(skill_name) if skill_name else None
            if skill:
                # 使用 AgentContext 构建精准输入
                skill_input = ctx.build_single_skill_input(sub_task=sub_task, reader="coordinator")
                result = self.executor.run_skill(
                    skill=skill,
                    user_input=skill_input,
                    context=context,
                    history=history,
                )
                self._trace.append({"phase": "execution", "skill": skill.name, "result": repr(result)})
                return {
                    "response": result.output,
                    "skill_used": skill.name,
                    "plan": plan,
                    "context": ctx.to_dict(),
                    "success": result.success,
                }

        # --- 默认对话链 ---
        response_text = self.executor.run_default_chain(user_input=user_input, history=history)
        self._trace.append({"phase": "execution", "method": "default_chain"})
        return {
            "response": response_text,
            "skill_used": None,
            "plan": plan,
            "context": ctx.to_dict(),
            "success": True,
        }

    def _execute_chain(
        self,
        ctx: AgentContext,
        steps: List[Dict[str, Any]],
        history: Optional[List[Dict]],
        plan: Dict[str, Any],
        context: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        多 Skill 链式执行（核心方法）

        流程:
        1. 将所有步骤注册到 AgentContext (Layer 2)
        2. 逐步执行：
           - ctx.build_step_input(n) 构建当前步骤的精准输入
           - Executor 执行 Skill，传入 chain_context 供结构化数据传递
           - ctx.complete_step(n) / ctx.fail_step(n) 写回结果
        3. 步骤失败时尝试错误恢复
        4. Synthesizer 综合最终回答

        Args:
            context: 外部传入的初始上下文（如 raw_data），
                     会在链式执行过程中逐步积累各 Skill 的结构化输出
        """
        # 1. 注册所有步骤到 Layer 2 (带审计)
        for step_info in steps:
            ctx.add_step(
                skill=step_info["skill"],
                sub_task=step_info.get("sub_task", ""),
                source="planner",
            )

        # 链式共享上下文：各 Skill 的 executor 可通过此 dict 传递结构化数据
        # 例如 parse_report 写入 context["parsed"]，assess_risk 读取它
        chain_context = dict(context) if context else {}

        skills_used = []

        # 2. 逐步执行
        for i, step_record in enumerate(ctx.scratchpad.steps):
            skill = self.registry.get(step_record.skill)
            if not skill:
                ctx.fail_step(step_record.step, f"Skill '{step_record.skill}' 不存在", source="coordinator")
                logger.warning(f"步骤 {step_record.step}: Skill 未找到")
                continue

            step_record.mark_running()
            logger.info(
                f"步骤 {step_record.step}/{len(ctx.scratchpad.steps)}: "
                f"执行 {skill.name} — {step_record.sub_task}"
            )

            # ★ 核心改变：每一步都通过 AgentContext 构建输入
            # 不再区分「第一步用原始输入 / 后续用 Scratchpad」
            step_input = ctx.build_step_input(step_record.step, reader="coordinator")

            # 执行 Skill（只有第一步传 history，避免重复）
            # chain_context 在各 Skill 间传递结构化数据（如 diagnosis → attribution）
            result = self.executor.run_skill(
                skill=skill,
                user_input=step_input,
                context=chain_context,
                history=history if i == 0 else None,
            )

            if result.success:
                ctx.complete_step(step_record.step, result.output, source=f"skill:{skill.name}")
                skills_used.append(skill.name)
                self._trace.append({
                    "phase": f"chain_step_{step_record.step}",
                    "skill": skill.name,
                    "status": "completed",
                })
            else:
                ctx.fail_step(step_record.step, result.output, source=f"skill:{skill.name}")
                self._trace.append({
                    "phase": f"chain_step_{step_record.step}",
                    "skill": skill.name,
                    "status": "failed",
                    "error": result.output,
                })

                # ====== 错误恢复 (ReAct) ======
                if step_record.retry_count < MAX_RETRY_PER_STEP:
                    recovered = self._try_recover(ctx, step_record)
                    if recovered:
                        skills_used.append(skill.name)
                        self._trace.append({
                            "phase": f"chain_step_{step_record.step}",
                            "skill": skill.name,
                            "status": "recovered",
                            "retry_count": step_record.retry_count,
                        })
                        continue

                logger.warning(f"步骤 {step_record.step} 最终失败，继续后续步骤")

        # 3. 综合最终回答 (Synthesizer)
        pad = ctx.scratchpad
        if pad.success_count > 0:
            if len(pad.completed_steps) == 1:
                final_response = pad.completed_steps[0].output
            else:
                logger.info("调用 Synthesizer 综合最终回答...")
                final_response = self.synthesizer.synthesize(pad)
                self._trace.append({"phase": "synthesis"})
        else:
            final_response = "抱歉，所有执行步骤均失败。请尝试简化您的请求。"

        pad.final_output = final_response

        return {
            "response": final_response,
            "skill_used": skills_used,
            "plan": plan,
            "context": ctx.to_dict(),
            "success": pad.success_count > 0,
        }

    def _try_recover(
        self,
        ctx: AgentContext,
        failed_step,
    ) -> bool:
        """
        错误恢复：使用 ReAct 重规划

        使用 scratchpad.get_summary() 而不是手动拼字符串
        """
        logger.info(f"尝试错误恢复: 步骤 {failed_step.step} ({failed_step.skill})")
        failed_step.mark_retried()

        try:
            # 使用 Scratchpad 的结构化摘要
            scratchpad_summary = ctx.scratchpad.get_summary()

            replan_result = self.planner.replan(
                user_input=ctx.user_input.raw_input,
                scratchpad_summary=scratchpad_summary,
                issue=f"步骤 {failed_step.step} ({failed_step.skill}) 执行失败: {failed_step.error}",
            )

            action = replan_result.get("action", "abort")

            if action == "retry":
                skill = self.registry.get(failed_step.skill)
                if skill:
                    # 重试时也通过 AgentContext 构建输入
                    retry_input = ctx.build_step_input(failed_step.step, reader="recovery")
                    result = self.executor.run_skill(skill=skill, user_input=retry_input)
                    if result.success:
                        ctx.complete_step(
                            failed_step.step, result.output,
                            source=f"recovery:{skill.name}",
                        )
                        logger.info(f"步骤 {failed_step.step} 重试成功")
                        return True

            elif action == "continue":
                logger.info("重规划决定跳过失败步骤继续执行")
                return False

        except Exception as e:
            logger.error(f"错误恢复失败: {e}")

        return False

    # ----------------------------------------------------------
    # 追踪 & 审计
    # ----------------------------------------------------------
    def get_trace(self) -> List[Dict[str, Any]]:
        """获取执行追踪"""
        return list(self._trace)

    def get_last_audit(self, last_n: Optional[int] = None) -> List[Dict[str, Any]]:
        """获取最近一次执行的审计日志"""
        if self._last_context:
            return self._last_context.get_audit_log(last_n)
        return []

    def get_last_audit_summary(self) -> Dict[str, int]:
        """获取最近一次执行的审计统计"""
        if self._last_context:
            return self._last_context.get_audit_summary()
        return {}

    def clear_trace(self) -> None:
        self._trace.clear()

    def __repr__(self):
        return f"<AgentCoordinator skills={self.registry.count} llm_routing={self.use_llm_routing}>"
