"""Environment-backed startup settings for the competition entry point."""

import os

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


# 从环境变量解析求解预算（轮次、硬超时 deadline、退出缓冲 reserve、Token 限制）
def limits_from_env() -> Limits:
    return Limits(rounds=int(os.environ.get("AGENT_MAX_ROUNDS", "3")),
                  deadline_s=float(os.environ.get("AGENT_DEADLINE_S", "360")),
                  reserve_s=float(os.environ.get("AGENT_RESERVE_S", "5")),
                  max_tokens=int(os.environ.get("AGENT_MAX_TOKENS", "8192")),
                  context_chars=int(os.environ.get("AGENT_CONTEXT_CHARS", "60000")))
