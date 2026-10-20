"""Stage-to-Skill routes used by the explicit solver loop.

In-solve stage keys reuse SolveState.phase; result_field reuses each handoff's
status or outcome. Runtime owns execution, candidate identity and deadlines.
Only generation and repair send Skill instructions to the model.
"""

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


WARNING_REVIEW_CODES = frozenset({
    "DiagCode(ConstantConversion)", "DiagCode(BitwiseOpParentheses)",
    "DiagCode(CaseDup)", "DiagCode(UnassignedVariable)", "DiagCode(UndrivenPort)",
})


@dataclass(frozen=True)
class StageRoute:
    skill: str
    execution: str
    result_field: str | None
    transitions: Mapping[str | None, str]
    fallback: str = "candidate_selection"

    def __post_init__(self):
        object.__setattr__(self, "transitions", MappingProxyType(dict(self.transitions)))


# Each row uses the same fields. No function names are resolved dynamically:
# Runtime keeps calling the existing stage functions and injected tools.
ROUTES = MappingProxyType({
    "solving_workflow": StageRoute(
        "rtl-solving-workflow", "host", None, {None: "initialized"}),
    "initialized": StageRoute(
        "rtl-run-initialization", "host", "status", {"ready": "problem_decomposition"}),
    "problem_decomposition": StageRoute(
        "rtl-problem-decomposition", "host", "status",
        {"ready": "design_memory_retrieval", "ready_with_assumptions": "design_memory_retrieval"}),
    "design_memory_retrieval": StageRoute(
        "rtl-design-memory-retrieval", "host", "status",
        {status: "candidate_generation" for status in ("matched", "empty", "skipped")}),
    "candidate_generation": StageRoute(
        "rtl-candidate-generation", "model", "status", {"generated": "static_check"}),
    "static_check": StageRoute(
        "rtl-static-check", "host", "status",
        {"passed": "vivado_verification", "failed": "error_memory_retrieval"}),
    "vivado_verification": StageRoute(
        "rtl-vivado-verification", "host", "outcome",
        {"passed": "candidate_selection", "failed": "error_memory_retrieval"}),
    "error_memory_retrieval": StageRoute(
        "rtl-error-memory-retrieval", "host", "status",
        {"matched": "candidate_repair", "empty": "candidate_repair"}),
    "candidate_repair": StageRoute(
        "rtl-candidate-repair", "model", "status", {"repaired": "static_check"}),
    "candidate_selection": StageRoute(
        "rtl-candidate-selection", "host", "status",
        {"published": "experience_extraction", "published_empty": "complete"},
        fallback="complete"),
    "experience_extraction": StageRoute(
        "rtl-experience-extraction", "host", "status",
        {status: "complete" for status in ("extracted", "empty", "failed", "skipped")},
        fallback="complete"),
    # Registered for the independent curator, never dispatched by a solve.
    "experience_promotion": StageRoute(
        "rtl-experience-promotion", "external", "status", {}, fallback="complete"),
})


def can_repair(observation: dict, *, round_number: int, round_limit: int,
               remaining_s: float) -> bool:
    """Apply the existing code-error, attempt and time gates together."""
    cause = observation.get("cause", {})
    if (observation.get("outcome") == "passed"
            and observation.get("warning_review_codes")):
        return round_number < round_limit and remaining_s > 0
    return bool(observation.get("outcome", observation.get("status")) == "failed"
                and cause.get("owner") == "candidate"
                and cause.get("actionable") and cause.get("retryable")
                and round_number < round_limit and remaining_s > 0)


def next_stage(stage: str, result: dict | None = None, *, round_number: int = 0,
               round_limit: int = 0, remaining_s: float = 0, skills_enabled: bool = True) -> str:
    """Read the declared result field and select a route without changing state."""
    route = ROUTES[stage]
    if route.execution == "external":
        raise ValueError("Experience promotion runs outside the solve loop")
    result = result if result is not None else {}
    value = result.get(route.result_field) if route.result_field else None
    target = route.transitions.get(value, route.fallback)
    if (stage == "vivado_verification" and value == "passed"
            and result.get("warning_review_codes")
            and round_number < round_limit and remaining_s > 0):
        target = "candidate_repair"
    if (stage == "static_check" and value == "unknown"
            and result.get("eligible_for_diagnostics") is True):
        target = "vivado_verification"
    if target != "complete":
        if target not in ROUTES:
            raise ValueError(f"Unknown route target from {stage} to {target}")
        if ROUTES[target].execution == "external":
            raise ValueError(f"Route from {stage} to {target} leaves the solve loop")
    if target == "error_memory_retrieval" and not can_repair(
            result, round_number=round_number, round_limit=round_limit, remaining_s=remaining_s):
        return "candidate_selection"
    if not skills_enabled:
        # 跳过经验检索和提取，继续复用生成、检查、修复与发布流程。
        target = {"design_memory_retrieval": "candidate_generation",
                  "error_memory_retrieval": "candidate_repair",
                  "experience_extraction": "complete"}.get(target, target)
    return target
