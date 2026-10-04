"""Compact model-facing projection of an archived candidate observation."""

from __future__ import annotations


def _unique_strings(values) -> list[str]:
    if not isinstance(values, list):
        return []
    result = []
    for value in values:
        if isinstance(value, str) and value and value not in result:
            result.append(value)
    return result


def _model_location(value) -> dict | None:
    if not isinstance(value, dict):
        return None
    location = {}
    if isinstance(value.get("file"), str) and value["file"]:
        location["file"] = value["file"]
    line = value.get("line")
    if isinstance(line, int) and not isinstance(line, bool) and line > 0:
        location["line"] = line
    return location or None


def model_observation_view(observation: dict) -> dict:
    """Keep only the causal repair evidence needed by the model."""
    if not isinstance(observation, dict):
        raise ValueError("candidate observation must be an object")

    cause = observation.get("cause")
    cause = cause if isinstance(cause, dict) else {}
    diagnostic = observation.get("diagnostic")
    diagnostic = diagnostic if isinstance(diagnostic, dict) else {}
    failed_stages = [
        item for item in observation.get("stages", [])
        if isinstance(item, dict) and item.get("outcome") == "failed"
    ] if isinstance(observation.get("stages", []), list) else []
    failed_gates = [
        item for item in observation.get("gates", [])
        if isinstance(item, dict) and item.get("status") == "failed"
    ] if isinstance(observation.get("gates", []), list) else []

    if failed_stages:
        failed_stage = next((item.get("name") for item in failed_stages
                             if isinstance(item.get("name"), str)
                             and item.get("name")), "unknown")
        diagnostic_codes = _unique_strings([
            code for item in failed_stages
            for code in (item.get("diagnostic_codes", [])
                         if isinstance(item.get("diagnostic_codes", []), list) else [])
        ])
        causal_message = diagnostic.get("summary")
        location = diagnostic.get("location")
        expected = diagnostic.get("expected")
        actual = diagnostic.get("actual")
        requirement_ids = _unique_strings(diagnostic.get("requirement_ids", []))
    elif failed_gates:
        failed_stage = "static"
        diagnostic_codes = _unique_strings([
            item.get("diagnostic_code") for item in failed_gates
        ])
        causal_message = next((item.get("summary") for item in failed_gates
                               if isinstance(item.get("summary"), str)
                               and item.get("summary")), None)
        location = next((item.get("location") for item in failed_gates
                         if item.get("location")), None)
        expected = None
        actual = None
        requirement_ids = _unique_strings([
            requirement_id for item in failed_gates
            for requirement_id in (item.get("requirement_ids", [])
                                   if isinstance(item.get("requirement_ids", []), list)
                                   else [])
        ])
    else:
        failed_stage = None
        diagnostic_codes = []
        causal_message = diagnostic.get("summary")
        location = diagnostic.get("location")
        expected = diagnostic.get("expected")
        actual = diagnostic.get("actual")
        requirement_ids = _unique_strings(diagnostic.get("requirement_ids", []))

    if not isinstance(causal_message, str):
        causal_message = None
    attempt_id = observation.get("attempt_id")
    owner = cause.get("owner")
    return {
        "attempt_id": attempt_id if isinstance(attempt_id, str) else None,
        "failed_stage": failed_stage,
        "owner": owner if isinstance(owner, str) else None,
        "diagnostic_codes": diagnostic_codes,
        "causal_message": causal_message[:2000] if causal_message else None,
        "location": _model_location(location),
        "expected": expected,
        "actual": actual,
        "requirement_ids": requirement_ids,
    }
