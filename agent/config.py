"""Manifest defaults and explicit environment overrides at startup boundaries."""

import json
import os
from pathlib import Path

from agent.context.guidance import DEFAULT_GUIDANCE_CONTEXT_CHARS
from agent.solver.runtime import Limits

MANIFEST_PATH = Path(__file__).resolve().parents[1] / "manifest.json"


def load_manifest() -> dict:
    """Read a fresh startup snapshot; never cache it or read it in the solve loop."""
    try:
        value = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            raise ValueError("manifest must be an object")
        for section in ("model", "context", "agent", "serving"):
            if not isinstance(value.get(section), dict):
                raise ValueError(f"manifest.{section} must be an object")
        return value
    except (OSError, ValueError) as exc:
        raise ValueError(f"Cannot load startup manifest: {exc}") from exc


def resolve_environment(environment=None, *, manifest: dict | None = None) -> dict[str, str]:
    """Explicit environment > checked-in manifest. Do not mutate either input."""
    declared = load_manifest() if manifest is None else manifest
    supplied = dict(os.environ if environment is None else environment)
    try:
        defaults = {
            "MODEL_NAME": declared["model"]["name"],
            "LLM_BASE_URL": f"http://127.0.0.1:{declared['serving']['port']}/v1",
            "AGENT_MAX_TOKENS": str(declared["context"]["max_output_tokens"]),
            "AGENT_MAX_ROUNDS": str(declared["agent"]["max_rounds"]),
            "AGENT_DEADLINE_S": str(declared["agent"]["deadline_s"]),
            "AGENT_SELFTEST": declared["agent"]["selftest"],
        }
    except (KeyError, TypeError) as exc:
        raise ValueError(f"Missing or invalid startup manifest field: {exc}") from exc
    # Keep the established MODEL_NAME > LLM_MODEL alias precedence.
    name = supplied.get("MODEL_NAME") or supplied.get("LLM_MODEL") or defaults["MODEL_NAME"]
    generation = declared.get("generation") or {}
    if not isinstance(generation, dict):
        raise ValueError("manifest.generation must be an object")
    kwargs = generation.get("chat_template_kwargs") or {}
    if not isinstance(kwargs, dict):
        raise ValueError("manifest.generation.chat_template_kwargs must be an object")
    if "enable_thinking" in kwargs:
        enabled = kwargs["enable_thinking"]
        if not isinstance(enabled, bool):
            raise ValueError("manifest enable_thinking must be a boolean")
        defaults["LLM_ENABLE_THINKING"] = "on" if enabled else "off"
    resolved = {**defaults, **supplied, "MODEL_NAME": name, "LLM_MODEL": name}
    if resolved["AGENT_SELFTEST"] not in ("off", "auto", "generate", "config"):
        raise ValueError("AGENT_SELFTEST must be off, auto, generate, or config")
    return resolved


def default_deadline_s(environment=None, *, manifest: dict | None = None) -> float:
    return float(resolve_environment(environment, manifest=manifest)["AGENT_DEADLINE_S"])


def http_max_deadline_s(environment=None, *, manifest: dict | None = None) -> float:
    resolved = resolve_environment(environment, manifest=manifest)
    return float(resolved.get("FODEX_MAX_DEADLINE_S", resolved["AGENT_DEADLINE_S"]))


def validate_official_environment(environment, *, manifest=None):
    """Official runs must share the baseline's manifest thinking settings."""
    declared = load_manifest() if manifest is None else manifest
    expected = ((declared.get("generation") or {}).get("chat_template_kwargs") or {}).get("enable_thinking")
    value = environment.get("LLM_ENABLE_THINKING", "").strip().lower()
    if value in ("1", "true", "yes", "on"):
        actual = True
    elif value in ("0", "false", "no", "off"):
        actual = False
    elif not value:
        actual = None
    else:
        raise ValueError("LLM_ENABLE_THINKING must be a boolean")
    if actual != expected:
        raise ValueError("Official agent and baseline thinking must match manifest.json; "
                         "change the manifest for both modes")
    if (actual is not None and environment.get("LLM_THINKING_FORMAT", "chat_template_kwargs")
            .strip().lower() != "chat_template_kwargs"):
        raise ValueError("Official runs must use manifest chat_template_kwargs thinking format")
    if any(environment.get(name) for name in (
            "LLM_THINKING_BUDGET", "AGENT_INITIAL_THINKING_BUDGET", "AGENT_REPAIR_THINKING_BUDGET")):
        raise ValueError("Official runs cannot override only the agent's thinking budget")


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
def limits_from_env(environment=None, *, manifest=None) -> Limits:
    declared = load_manifest() if manifest is None else manifest
    supplied = dict(os.environ if environment is None else environment)
    resolved = resolve_environment(supplied, manifest=declared)
    return Limits(rounds=int(resolved["AGENT_MAX_ROUNDS"]),
                  deadline_s=float(resolved["AGENT_DEADLINE_S"]),
                  reserve_s=float(supplied.get("AGENT_RESERVE_S", "5")),
                  verification_reserve_s=float(supplied.get("AGENT_VERIFICATION_RESERVE_S", "0")),
                  repair_compile_timeout_s=float(supplied.get("AGENT_REPAIR_COMPILE_TIMEOUT_S", "0")),
                  repair_other_timeout_s=float(supplied.get("AGENT_REPAIR_OTHER_TIMEOUT_S", "0")),
                  repair_verification_reserve_s=float(supplied.get("AGENT_REPAIR_VERIFICATION_RESERVE_S", "30")),
                  max_tokens=int(resolved["AGENT_MAX_TOKENS"]),
                  initial_thinking_budget=(int(supplied["AGENT_INITIAL_THINKING_BUDGET"])
                                           if "AGENT_INITIAL_THINKING_BUDGET" in supplied else None),
                  repair_thinking_budget=(int(supplied["AGENT_REPAIR_THINKING_BUDGET"])
                                          if "AGENT_REPAIR_THINKING_BUDGET" in supplied else None),
                  context_chars=int(supplied.get("AGENT_CONTEXT_CHARS", "60000")),
                  context_tokens=int(supplied.get("AGENT_CONTEXT_TOKENS", "60000")),
                  guidance_chars=int(supplied.get(
                      "AGENT_GUIDANCE_CHARS", str(DEFAULT_GUIDANCE_CONTEXT_CHARS))))


def skills_from_env() -> bool:
    """Resolve the runtime Skill mode once at startup."""
    # 默认开启 Skill；消融测试显式设置 AGENT_SKILLS=off，与测试台开关独立。
    # 环境变量优先于下方默认值；调整后重新启动 Agent 生效。
    value = os.environ.get("AGENT_SKILLS", "on").strip().lower()
    if value not in ("off", "on"):
        raise ValueError("AGENT_SKILLS must be off or on")
    return value == "on"
