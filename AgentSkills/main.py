"""
健康体检分析 Agent — 入口脚本

启动方式:
    cd AgentSkills
    python main.py            # 交互模式
    python main.py --demo     # 运行内置体检报告 Demo

交互命令:
    /demo     — 运行内置体检报告示例
    /skills   — 查看已加载的 Skills
    /trace    — 查看上次执行追踪
    /audit    — 查看上次执行审计日志
    /quit     — 退出
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# 确保项目根目录在 Python 搜索路径中
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from loguru import logger

from config import LOG_LEVEL, SKILLS_DIR
from utils.model_client import get_llm
from utils.skill_registry import SkillRegistry
from agent.coordinator import AgentCoordinator
from dialogue.manager import DialogueManager


# ============================================================
# 内置 Demo 体检报告数据
# ============================================================
DEMO_REPORT = {
    "patient_name": "张三",
    "gender": "男",
    "age": 45,
    "exam_date": "2026-01-15",
    "height": 175,
    "weight": 82,
    "systolic_bp": 148,
    "diastolic_bp": 92,
    "heart_rate": 78,
    "lab_items": [
        {"name": "空腹血糖",     "value": 7.2,   "unit": "mmol/L"},
        {"name": "糖化血红蛋白", "value": 6.5,   "unit": "%"},
        {"name": "总胆固醇",     "value": 6.1,   "unit": "mmol/L"},
        {"name": "甘油三酯",     "value": 2.8,   "unit": "mmol/L"},
        {"name": "高密度脂蛋白", "value": 0.9,   "unit": "mmol/L"},
        {"name": "低密度脂蛋白", "value": 4.1,   "unit": "mmol/L"},
        {"name": "谷丙转氨酶",   "value": 52,    "unit": "U/L"},
        {"name": "谷草转氨酶",   "value": 38,    "unit": "U/L"},
        {"name": "血肌酐",       "value": 98,    "unit": "μmol/L"},
        {"name": "血尿酸",       "value": 520,   "unit": "μmol/L"},
        {"name": "尿素氮",       "value": 6.5,   "unit": "mmol/L"},
        {"name": "白细胞",       "value": 6.8,   "unit": "10⁹/L"},
        {"name": "血红蛋白",     "value": 145,   "unit": "g/L"},
        {"name": "血小板",       "value": 210,   "unit": "10⁹/L"},
        {"name": "促甲状腺激素", "value": 2.1,   "unit": "mIU/L"},
    ],
    "imaging_findings": [
        "肝脏B超：轻度脂肪肝",
        "心电图：窦性心律，正常心电图",
    ],
    "medical_history": ["高血压病史3年"],
    "family_history": ["父亲有糖尿病史"],
    "lifestyle": {
        "smoking": True,
        "alcohol": "经常",
        "exercise": "偶尔",
    },
}


def setup_logging(sink=sys.stderr, level: str = LOG_LEVEL) -> int:
    """配置 loguru 日志，返回 handler id（方便后续切换级别）"""
    logger.remove()
    handler_id = logger.add(
        sink,
        level=level,
        format="<green>{time:HH:mm:ss}</green> | <level>{level:<7}</level> | <cyan>{name}</cyan> — <level>{message}</level>",
    )
    return handler_id


def build_agent() -> tuple[AgentCoordinator, SkillRegistry]:
    """初始化 LLM、加载 Skills、创建 Coordinator"""
    skills_path = PROJECT_ROOT / SKILLS_DIR
    logger.info(f"Skills 目录: {skills_path}")

    registry = SkillRegistry(skills_dir=str(skills_path))
    logger.info(f"已加载 {registry.count} 个 Skill: {registry.names}")

    llm = get_llm()
    coordinator = AgentCoordinator(llm=llm, registry=registry)
    logger.info("Agent 协调器已就绪")

    return coordinator, registry


def run_demo(coordinator: AgentCoordinator):
    """运行内置体检报告 Demo（三 Skill 链式执行）"""
    print("\n" + "=" * 60)
    print("  体检报告分析 Demo")
    print("=" * 60)
    print(f"  受检者: {DEMO_REPORT['patient_name']}, "
          f"{DEMO_REPORT['gender']}, "
          f"{DEMO_REPORT['age']}岁")
    print("=" * 60 + "\n")

    user_input = (
        f"请帮我分析这份体检报告并给出健康建议：\n"
        f"{json.dumps(DEMO_REPORT, ensure_ascii=False, indent=2)}"
    )

    result = coordinator.handle(
        user_input=user_input,
        context={"raw_report": DEMO_REPORT},
    )

    print("\n" + "=" * 60)
    print("  分析结果")
    print("=" * 60)
    print(result["response"])
    print("=" * 60)
    print(f"  使用的 Skill: {result.get('skill_used')}")
    print(f"  执行成功: {result.get('success')}")
    print("=" * 60 + "\n")

    return result


def interactive_loop(coordinator: AgentCoordinator, registry: SkillRegistry):
    """交互式对话循环"""
    dm = DialogueManager()
    session = dm.create_session()

    # 进入交互后切换为 WARNING 级别，避免日志淹没用户界面
    logger.remove()
    logger.add(sys.stderr, level="WARNING",
               format="<level>{level:<7}</level> | <level>{message}</level>")

    sys.stderr.flush()
    print("\n" + "=" * 60, flush=True)
    print("  健康体检分析 Agent", flush=True)
    print("  输入体检数据或健康问题，输入 /help 查看命令", flush=True)
    print("  (启动日志已隐藏，输入 /verbose 可开启详细日志)", flush=True)
    print("=" * 60 + "\n", flush=True)

    verbose = False

    while True:
        try:
            sys.stderr.flush()
            user_input = input("你: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n再见！")
            break

        if not user_input:
            continue

        # ---- 内置命令 ----
        if user_input.startswith("/"):
            cmd = user_input.lower()

            if cmd in ("/quit", "/exit", "/q"):
                print("再见！")
                break

            elif cmd == "/demo":
                run_demo(coordinator)
                continue

            elif cmd == "/skills":
                print("\n已加载的 Skills:")
                for s in registry.list_skills():
                    print(f"  - {s['name']}: {s['description']}")
                    print(f"    触发词: {s['triggers']}")
                print()
                continue

            elif cmd == "/trace":
                trace = coordinator.get_trace()
                if trace:
                    print("\n执行追踪:")
                    print(json.dumps(trace, ensure_ascii=False, indent=2))
                else:
                    print("\n暂无执行记录")
                print()
                continue

            elif cmd == "/audit":
                audit = coordinator.get_last_audit(last_n=20)
                if audit:
                    print("\n审计日志 (最近 20 条):")
                    for entry in audit:
                        print(f"  [{entry['op']}] {entry['layer']}.{entry['key']} <- {entry['source']}")
                else:
                    print("\n暂无审计记录")
                print()
                continue

            elif cmd == "/verbose":
                verbose = not verbose
                logger.remove()
                lvl = "DEBUG" if verbose else "WARNING"
                logger.add(sys.stderr, level=lvl,
                           format="<green>{time:HH:mm:ss}</green> | <level>{level:<7}</level> | <cyan>{name}</cyan> — <level>{message}</level>")
                state = "开启" if verbose else "关闭"
                print(f"\n详细日志已{state}\n", flush=True)
                continue

            elif cmd in ("/help", "/h"):
                print("\n可用命令:")
                print("  /demo     运行内置体检报告分析示例")
                print("  /skills   查看已加载的 Skills")
                print("  /trace    查看上次执行追踪")
                print("  /audit    查看上次执行审计日志")
                print("  /verbose  切换详细日志")
                print("  /quit     退出")
                print()
                continue

            else:
                print(f"未知命令: {user_input}，输入 /help 查看帮助\n")
                continue

        # ---- 正常对话 ----
        session.add_user_message(user_input)
        history = session.get_history()

        result = coordinator.handle(
            user_input=user_input,
            history=history,
        )

        response = result["response"]
        session.add_assistant_message(response, skill_used=str(result.get("skill_used")))

        print(f"\nAgent: {response}\n", flush=True)


def main():
    setup_logging()

    coordinator, registry = build_agent()

    if "--demo" in sys.argv:
        run_demo(coordinator)
    else:
        interactive_loop(coordinator, registry)


if __name__ == "__main__":
    main()
