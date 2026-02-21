"""
Agent 执行器
负责实际运行 Skill 或默认对话链
"""

from __future__ import annotations

import importlib.util
from typing import Any, Dict, List, Optional

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.prompts import ChatPromptTemplate
from loguru import logger

from utils.skill_loader import Skill


class SkillExecutionResult:
    """Skill 执行结果"""

    def __init__(
        self,
        success: bool,
        output: str,
        skill_name: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        self.success = success
        self.output = output
        self.skill_name = skill_name
        self.metadata = metadata or {}

    def __repr__(self):
        status = "成功" if self.success else "失败"
        return f"<SkillResult [{status}] skill={self.skill_name}>"


class AgentExecutor:
    """
    Agent 执行器

    职责:
    1. 使用 Skill 的 prompt 模板构造提示并调用 LLM
    2. 如果 Skill 有自定义 executor，则调用它
    3. 提供默认对话链兜底
    """

    def __init__(self, llm: BaseChatModel):
        self.llm = llm

    def run_skill(
        self,
        skill: Skill,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        history: Optional[List[Dict]] = None,
    ) -> SkillExecutionResult:
        """
        执行指定的 Skill

        Args:
            skill: 要执行的 Skill 对象
            user_input: 用户输入
            context: 额外上下文
            history: 对话历史

        Returns:
            SkillExecutionResult 执行结果
        """
        logger.info(f"开始执行 Skill: {skill.name}")

        try:
            # 优先使用自定义 executor
            if skill.has_executor:
                return self._run_custom_executor(skill, user_input, context)

            # 否则使用 prompt 模板 + LLM
            if skill.prompt_template:
                return self._run_with_template(skill, user_input, context, history)

            # 兜底：直接调用 LLM
            return self._run_direct(skill, user_input)

        except Exception as e:
            logger.error(f"Skill {skill.name} 执行失败: {e}")
            return SkillExecutionResult(
                success=False,
                output=f"Skill 执行出错: {str(e)}",
                skill_name=skill.name,
                metadata={"error": str(e)},
            )

    def _run_with_template(
        self,
        skill: Skill,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
        history: Optional[List[Dict]] = None,
    ) -> SkillExecutionResult:
        """使用 Skill 的 prompt 模板执行"""
        template = skill.prompt_template

        # 构造变量映射
        variables = {
            "text": user_input,
            "input": user_input,
            "user_input": user_input,
        }
        if context:
            variables.update(context)

        # 尝试用 LangChain 模板格式化
        try:
            prompt = ChatPromptTemplate.from_template(template)
            messages = prompt.format_messages(**variables)
        except KeyError:
            # 如果模板变量不匹配，做简单字符串替换
            formatted = template
            for k, v in variables.items():
                formatted = formatted.replace("{" + k + "}", str(v))
            messages = [HumanMessage(content=formatted)]

        # 如果有对话历史，在前面加入
        if history:
            history_messages = []
            for msg in history[-10:]:  # 最近 10 条
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if role == "user":
                    history_messages.append(HumanMessage(content=content))
                elif role == "assistant":
                    history_messages.append(AIMessage(content=content))
                elif role == "system":
                    history_messages.append(SystemMessage(content=content))
            messages = history_messages + messages

        response = self.llm.invoke(messages)
        output = response.content

        logger.info(f"Skill {skill.name} 模板执行完成，输出长度: {len(output)}")
        return SkillExecutionResult(
            success=True,
            output=output,
            skill_name=skill.name,
            metadata={"method": "template"},
        )

    def _run_custom_executor(
        self,
        skill: Skill,
        user_input: str,
        context: Optional[Dict[str, Any]] = None,
    ) -> SkillExecutionResult:
        """运行 Skill 的自定义 executor.py"""
        executor_path = skill.path / "executor.py"
        logger.info(f"使用自定义执行器: {executor_path}")

        # 动态导入 executor 模块
        spec = importlib.util.spec_from_file_location(
            f"skill_executor_{skill.name}", str(executor_path)
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        # 调用约定: executor.py 必须实现 execute(llm, user_input, context) 函数
        if hasattr(module, "execute"):
            result = module.execute(
                llm=self.llm,
                user_input=user_input,
                context=context or {},
            )
            output = result if isinstance(result, str) else str(result)
            return SkillExecutionResult(
                success=True,
                output=output,
                skill_name=skill.name,
                metadata={"method": "custom_executor"},
            )
        else:
            raise AttributeError(
                f"Skill {skill.name} 的 executor.py 缺少 execute() 函数"
            )

    def _run_direct(
        self, skill: Skill, user_input: str
    ) -> SkillExecutionResult:
        """直接调用 LLM（无模板时的兜底方案）"""
        system_msg = f"你现在扮演一个专业的 {skill.metadata.description} 助手。请根据用户输入提供帮助。"
        messages = [
            SystemMessage(content=system_msg),
            HumanMessage(content=user_input),
        ]
        response = self.llm.invoke(messages)
        return SkillExecutionResult(
            success=True,
            output=response.content,
            skill_name=skill.name,
            metadata={"method": "direct"},
        )

    def run_default_chain(
        self,
        user_input: str,
        history: Optional[List[Dict]] = None,
        system_prompt: Optional[str] = None,
    ) -> str:
        """
        默认对话链：未匹配到 Skill 时使用

        Args:
            user_input: 用户输入
            history: 对话历史
            system_prompt: 自定义系统提示

        Returns:
            LLM 生成的回复文本
        """
        _system = system_prompt or "你是一个友好、专业的 AI 助手。请用清晰、准确的方式回答用户的问题。"

        messages = [SystemMessage(content=_system)]

        if history:
            for msg in history[-10:]:
                role = msg.get("role", "user")
                content = msg.get("content", "")
                if role == "user":
                    messages.append(HumanMessage(content=content))
                elif role == "assistant":
                    messages.append(AIMessage(content=content))

        messages.append(HumanMessage(content=user_input))

        response = self.llm.invoke(messages)
        return response.content
