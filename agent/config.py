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
    # Accept a legacy off value from old launchers, but never silently run a
    # different workflow when an old configuration requests the removed feature.
    if supplied.pop("AGENT_SELFTEST", "off") != "off":
        raise ValueError("AGENT_SELFTEST has been removed; remove the self-test setting")
    try:
        defaults = {
            "MODEL_NAME": declared["model"]["name"],
            "LLM_BASE_URL": f"http://127.0.0.1:{declared['serving']['port']}/v1",
            "AGENT_MAX_TOKENS": str(declared["context"]["max_output_tokens"]),
            "AGENT_MAX_ROUNDS": str(declared["agent"]["max_rounds"]),
            "AGENT_DEADLINE_S": str(declared["agent"]["deadline_s"]),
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
    if (declared.get("generation") or {}).get("thinking_budget") is not None or any(environment.get(name) for name in (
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
    budget = declared['agent'].get('budget', {})
    if not isinstance(budget, dict):
        raise ValueError('manifest.agent.budget must be an object')
    dynamic = supplied.get('AGENT_DYNAMIC_BUDGET', str(budget.get('dynamic_budget', False))).lower()
    if dynamic not in ('true', 'false', 'on', 'off', '1', '0'):
        raise ValueError('AGENT_DYNAMIC_BUDGET must be a boolean')
    dynamic = dynamic in ('true', 'on', '1')
    # Scale only manifest defaults for shorter requests. Do not freeze these
    # defaults into the service environment before the request deadline is known.
    scale = min(float(resolved['AGENT_DEADLINE_S']) / float(declared['agent']['deadline_s']), 1)

    def setting(name, field, fallback, *, seconds=False):
        default = budget.get(field, fallback)
        if seconds and field in budget and not dynamic:
            default = float(default) * scale
        return float(supplied.get(name, default))

    return Limits(rounds=int(resolved["AGENT_MAX_ROUNDS"]),
                  dynamic_budget=dynamic,
                  initial_output_tokens=int(supplied.get('AGENT_INITIAL_OUTPUT_TOKENS', budget.get('initial_output_tokens', 8192))),
                  repair_output_growth=setting('AGENT_REPAIR_OUTPUT_GROWTH', 'repair_output_growth', 1.25),
                  repair_output_margin=int(supplied.get('AGENT_REPAIR_OUTPUT_MARGIN', budget.get('repair_output_margin', 512))),
                  deadline_s=float(resolved["AGENT_DEADLINE_S"]),
                  reserve_s=float(supplied.get("AGENT_RESERVE_S", "5")),
                  initial_timeout_s=setting('AGENT_INITIAL_TIMEOUT_S', 'initial_timeout_s', 0, seconds=True),
                  verification_reserve_s=setting('AGENT_VERIFICATION_RESERVE_S', 'verification_reserve_s', 0, seconds=True),
                  verification_timeout_s=setting('AGENT_VERIFICATION_TIMEOUT_S', 'verification_timeout_s', 0, seconds=True),
                  repair_compile_timeout_s=setting('AGENT_REPAIR_COMPILE_TIMEOUT_S', 'repair_compile_timeout_s', 0, seconds=True),
                  repair_other_timeout_s=setting('AGENT_REPAIR_OTHER_TIMEOUT_S', 'repair_other_timeout_s', 0, seconds=True),
                  repair_verification_reserve_s=setting('AGENT_REPAIR_VERIFICATION_RESERVE_S', 'repair_verification_reserve_s', 30, seconds=True),
                  decode_tokens_per_s=setting('AGENT_DECODE_TOKENS_PER_S', 'decode_tokens_per_s', 0),
                  prefill_allowance_s=setting('AGENT_PREFILL_ALLOWANCE_S', 'prefill_allowance_s', 0, seconds=True),
                  model_context_tokens=int(supplied.get('AGENT_MODEL_CONTEXT_TOKENS', declared['context']['max_model_len'])),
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
    # 默认开启 Skill；消融测试显式设置 AGENT_SKILLS=off。
    # 环境变量优先于下方默认值；调整后重新启动 Agent 生效。
    value = os.environ.get("AGENT_SKILLS", "on").strip().lower()
    if value not in ("off", "on"):
        raise ValueError("AGENT_SKILLS must be off or on")
    return value == "on"
