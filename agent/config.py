"""Environment-backed startup settings for the competition entry point."""

import os

from agent.context.guidance import DEFAULT_GUIDANCE_CONTEXT_CHARS
from agent.solver.runtime import Limits


def boolean_from_env(name: str, default: bool = False) -> bool:
    value = os.environ.get(name)
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be a boolean")


# 从环境变量解析求解预算（轮次、超时、输出 Token 与字符/保守输入 Token 限制）
def limits_from_env() -> Limits:
    return Limits(rounds=int(os.environ.get("AGENT_MAX_ROUNDS", "3")),
                  deadline_s=float(os.environ.get("AGENT_DEADLINE_S", "360")),
                  reserve_s=float(os.environ.get("AGENT_RESERVE_S", "5")),
                  verification_reserve_s=float(os.environ.get("AGENT_VERIFICATION_RESERVE_S", "0")),
                  repair_compile_timeout_s=float(os.environ.get("AGENT_REPAIR_COMPILE_TIMEOUT_S", "0")),
                  repair_other_timeout_s=float(os.environ.get("AGENT_REPAIR_OTHER_TIMEOUT_S", "0")),
                  repair_verification_reserve_s=float(os.environ.get("AGENT_REPAIR_VERIFICATION_RESERVE_S", "30")),
                  max_tokens=int(os.environ.get("AGENT_MAX_TOKENS", "8192")),
                  initial_thinking_budget=(int(os.environ["AGENT_INITIAL_THINKING_BUDGET"])
                                           if "AGENT_INITIAL_THINKING_BUDGET" in os.environ else None),
                  repair_thinking_budget=(int(os.environ["AGENT_REPAIR_THINKING_BUDGET"])
                                          if "AGENT_REPAIR_THINKING_BUDGET" in os.environ else None),
                  context_chars=int(os.environ.get("AGENT_CONTEXT_CHARS", "60000")),
                  context_tokens=int(os.environ.get("AGENT_CONTEXT_TOKENS", "60000")),
                  guidance_chars=int(os.environ.get(
                      "AGENT_GUIDANCE_CHARS", str(DEFAULT_GUIDANCE_CONTEXT_CHARS))))


def skills_from_env() -> bool:
    """Resolve the runtime Skill mode once at startup."""
    # 默认开启 Skill；消融测试显式设置 AGENT_SKILLS=off，与测试台开关独立。
    # 环境变量优先于下方默认值；调整后重新启动 Agent 生效。
    value = os.environ.get("AGENT_SKILLS", "on").strip().lower()
    if value not in ("off", "on"):
        raise ValueError("AGENT_SKILLS must be off or on")
    return value == "on"
