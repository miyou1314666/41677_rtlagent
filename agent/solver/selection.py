"""Deterministic fallback ranking; verification acceptance stays with the runtime."""

import hashlib
import json


def known_candidate_failure(static: dict, observation: dict) -> bool:
    """Keep candidate faults even when an execution fault is the primary cause."""
    return (static.get("status") == "failed"
            or observation.get("outcome") == "failed"
            or any(issue.get("owner") == "candidate"
                   for issue in observation.get("issues", [])))


def plan_matches_observation(plan: dict, observation: dict) -> bool:
    payload = {key: value for key, value in plan.items() if key != "plan_id"}
    digest = hashlib.sha256(json.dumps(
        payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return bool(plan and plan.get("plan_id") == observation.get("plan_id") == "sha256:" + digest[:16]
                and plan.get("attempt_id") == observation.get("attempt_id")
                and plan.get("candidate_hash") == observation.get("candidate_hash"))


def complete_plan_stages(report: dict, plan: dict) -> bool:
    """The same full-stage gate used for ordinary and recovered publication."""
    stages = report.get("stages", [])
    return bool(plan.get("stages") and [stage.get("name") for stage in stages] == plan["stages"]
                and all(stage.get("success") is True and stage.get("returncode") == 0
                        and not stage.get("timed_out") and not stage.get("cleanup_error")
                        for stage in stages))


def retained_plan_passed(static: dict, observation: dict, report: dict, plan: dict) -> bool:
    """Report input identity and integrity must already be checked by the caller."""
    return bool(static.get("status") == "passed" and observation.get("outcome") == "passed"
                and not known_candidate_failure(static, observation)
                and observation.get("purpose") != "interface_diagnostics"
                and plan.get("purpose") != "interface_diagnostics"
                and report.get("success") is True and plan_matches_observation(plan, observation)
                and complete_plan_stages(report, plan))


def fallback_rank(number: int, static: dict, observation: dict,
                  report: dict, plan: dict) -> tuple[int, int, int]:
    """Rank complete snapshots by eligibility, bound stage progress, then recency.

    The caller validates snapshot/observation/report integrity and supplies a
    report only when its inputs match the candidate. Passing the full plan is
    deliberately not inferred here: the existing verified-selection gate owns it.
    """
    clean_static = (static.get("status") == "passed"
                    and not known_candidate_failure(static, observation))
    progress = 0
    # A plan ID binds the ordered stages as well as the candidate identity.
    bound = bool(report) and plan_matches_observation(plan, observation)
    if bound:
        for expected, stage in zip(plan.get("stages", []), report.get("stages", [])):
            if (stage.get("name") != expected or stage.get("success") is not True
                    or stage.get("returncode") != 0 or stage.get("timed_out")
                    or stage.get("cleanup_error")):
                break
            if expected in {"compile", "elaborate", "simulate", "synthesize"}:
                progress += 1
    return int(clean_static), progress, number
