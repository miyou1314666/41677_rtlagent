"""Compact model-facing projection of an archived candidate observation."""

from __future__ import annotations

import json
import re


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
        # A stage-wide union can attach unrelated codes to this message/location.
        # Legacy observations bind their diagnostic to the sole failed stage.
        matching_stages = [item for item in failed_stages
                           if (diagnostic.get("stage") and item.get("name") == diagnostic["stage"])
                           or (diagnostic.get("source_ref") and diagnostic["source_ref"]
                               in (item.get("evidence_refs") or []))]
        selected = matching_stages or failed_stages
        stage = selected[0] if len(selected) == 1 else {}
        failed_stage = stage.get("name") or "unknown"
        diagnostic_codes = _unique_strings(
            diagnostic.get("diagnostic_codes", stage.get("diagnostic_codes", [])))
        causal_message = diagnostic.get("summary")
        location = diagnostic.get("location")
        expected = diagnostic.get("expected")
        actual = diagnostic.get("actual")
        requirement_ids = _unique_strings(diagnostic.get("requirement_ids", []))
    elif failed_gates:
        gate = failed_gates[0]
        failed_stage = "static"
        diagnostic_codes = _unique_strings([gate.get("diagnostic_code")])
        causal_message = gate.get("summary")
        location = gate.get("location")
        expected = gate.get("expected")
        actual = gate.get("actual")
        requirement_ids = _unique_strings(gate.get("requirement_ids", []))
    else:
        failed_stage = None
        diagnostic_codes = _unique_strings(diagnostic.get("diagnostic_codes", []))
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
        "causal_message": causal_message,
        "location": _model_location(location),
        "expected": expected,
        "actual": actual,
        "requirement_ids": requirement_ids,
    }


def model_additional_diagnostics(observation: dict, primary: dict) -> list[dict]:
    """Project candidate-owned issues without changing the primary diagnosis.

    The solver already binds this observation to the archived source. Ownership
    comes from the tool's issue records; this view does not reclassify log text.
    """
    cause = observation.get("cause")
    if (primary.get("owner") != "candidate" or not isinstance(cause, dict)
            or cause.get("actionable") is not True
            or observation.get("outcome", observation.get("status")) != "failed"):
        return []
    if primary.get("failed_stage") == "static":
        issues = [{**gate, "owner": "candidate", "kind": "rtl_diagnostic",
                   "diagnostic_codes": _unique_strings([gate.get("diagnostic_code")])}
                  for gate in observation.get("gates", [])
                  if isinstance(gate, dict) and gate.get("status") == "failed"]
    elif primary.get("failed_stage") in ("compile", "elaborate", "synthesize"):
        issues = observation.get("issues")
    else:
        return []
    if not isinstance(issues, list):
        return []
    main = {"message": primary.get("causal_message"),
            "diagnostic_codes": primary.get("diagnostic_codes", []),
            "location": primary.get("location"),
            "expected": primary.get("expected"), "actual": primary.get("actual")}
    seen = {json.dumps(main, ensure_ascii=False, sort_keys=True)}
    result = []
    for issue in issues:
        if (not isinstance(issue, dict) or issue.get("owner") != "candidate"
                or issue.get("kind") != "rtl_diagnostic"):
            continue
        summary = issue.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            continue
        view = {"message": summary,
                "diagnostic_codes": _unique_strings(issue.get("diagnostic_codes")),
                "location": _model_location(issue.get("location")),
                "expected": issue.get("expected") if isinstance(issue.get("expected"), str) else None,
                "actual": issue.get("actual") if isinstance(issue.get("actual"), str) else None}
        key = json.dumps(view, ensure_ascii=False, sort_keys=True)
        if key in seen:
            continue
        seen.add(key)
        result.append(view)
    return result


def _diagnostic_identity(view: dict) -> tuple | None:
    """Compare reported diagnostics, not inferred root causes or source identity."""
    message = view.get("causal_message", view.get("message"))
    if not isinstance(message, str) or not message.strip():
        return None
    # Remove only an explicitly bound Vivado location suffix. Keep identifiers,
    # literals, widths and punctuation, including quoted whitespace, unchanged.
    location = view.get("location") or {}
    filename = location.get("file")
    if filename:
        message = re.sub(r"\s*\[" + re.escape(filename) + r":\d+(?::\d+)?\](?=\s*$)",
                         "", message)
    source_name = filename.replace("\\", "/").rsplit("/", 1)[-1] if filename else None
    return (tuple(sorted(view.get("diagnostic_codes") or [])), message.strip(), source_name,
            view.get("expected"), view.get("actual"))


def compare_repair_progress(previous: dict, current: dict) -> str:
    """Describe observed diagnostic/stage changes without controlling the loop.

    Absence from a bounded log does not prove a blocker was fixed. Stage changes
    require explicit passing evidence, never merely the order of stage names.
    """
    for observation in (previous, current):
        cause = observation.get("cause") or {}
        if (observation.get("outcome", observation.get("status")) != "failed"
                or cause.get("owner") != "candidate" or cause.get("actionable") is not True
                or observation.get("execution_state", "completed") != "completed"):
            return "indeterminate"
    producer = previous.get("producer") or {}
    if (not producer.get("tool") or not producer.get("version")
            or producer.get("version") == "unknown" or producer != current.get("producer")
            or previous.get("purpose") != current.get("purpose")
            or (previous.get("scope") or {}).get("testbench_origin")
            != (current.get("scope") or {}).get("testbench_origin")):
        return "indeterminate"
    old, new = model_observation_view(previous), model_observation_view(current)
    old_stage, new_stage = old["failed_stage"], new["failed_stage"]
    if old_stage not in ("static", "compile", "elaborate", "synthesize") or new_stage not in (
            "static", "compile", "elaborate", "synthesize"):
        return "indeterminate"
    old_key, new_key = _diagnostic_identity(old), _diagnostic_identity(new)
    if old_key is None or new_key is None:
        return "indeterminate"
    if old_stage == new_stage:
        diagnostics = [new, *model_additional_diagnostics(current, new)]
        if any(_diagnostic_identity(item) == old_key for item in diagnostics):
            return "same_blocker"
        return "changed_blocker"

    # Compare executed prefixes, excluding no stages and assuming no fixed order.
    # The earlier failure must now explicitly pass (or vice versa).
    def reached_after(passed_observation, failed_observation, stage):
        passed = passed_observation.get("stages", [])
        failed = failed_observation.get("stages", [])
        names = [item.get("name") for item in failed]
        return bool(names and names[-1] == stage and len(passed) > len(failed)
                    and [item.get("name") for item in passed[:len(failed)]] == names
                    and passed[-1].get("outcome") == "failed"
                    and failed[-1].get("outcome") == "failed"
                    and all(item.get("outcome") == "passed" for item in passed[:-1])
                    and all(item.get("outcome") == "passed" for item in failed[:-1]))

    if reached_after(current, previous, old_stage):
        return "advanced"
    if reached_after(previous, current, new_stage):
        return "regressed"
    return "indeterminate"


def _bounded_change_summary(change: str, line: int | None) -> str:
    """Keep complete nearby diff hunks within the existing history budget."""
    limit = 1200
    if len(change) <= limit or not isinstance(line, int) or isinstance(line, bool) or line <= 0:
        return change[:limit]
    matches = list(re.finditer(r"(?m)^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@[^\n]*\n", change))
    if not matches:
        return change[:limit]
    header = change[:matches[0].start()]
    hunks = [change[match.start():matches[index + 1].start() if index + 1 < len(matches)
                    else len(change)] for index, match in enumerate(matches)]

    def distance(index):
        match = matches[index]
        start = int(match[1])
        end = start + max(int(match[2] or 1), 1) - 1
        return max(start - line, line - end, 0)

    selected = []
    size = len(header)
    for index in sorted(range(len(hunks)), key=distance):
        if size + len(hunks[index]) <= limit:
            selected.append(index)
            size += len(hunks[index])
    if not selected:
        return change[:limit]
    return header + "".join(hunks[index] for index in sorted(selected))


def model_previous_repair_view(attempt: dict, observation: dict, *,
                               current_observation: dict | None = None) -> dict | None:
    """Project only the immediate parent's diagnosis and the actual repair diff."""
    repair = attempt.get("repair") or {}
    if (attempt.get("parent_attempt_id") != observation.get("attempt_id")
            or not repair.get("observation_ref")
            or repair["observation_ref"] != observation.get("archive_ref")):
        raise ValueError("Previous repair does not identify its parent observation")
    view = model_observation_view(observation)
    cause = observation.get("cause", {})
    change = repair.get("change_summary")
    summary = view["causal_message"]
    if (view["owner"] != "candidate" or not cause.get("actionable")
            or not view["failed_stage"] or not summary
            or not isinstance(change, str) or not change):
        return None
    line = None
    if current_observation is not None:
        current = model_observation_view(current_observation)
        if current["attempt_id"] != attempt["attempt_id"]:
            raise ValueError("Current observation does not identify the repaired candidate")
        if current["owner"] == "candidate" and current["location"]:
            line = current["location"].get("line")
    bounded_change = _bounded_change_summary(change, line)
    return {
        "from_attempt_id": view["attempt_id"],
        "to_attempt_id": attempt["attempt_id"],
        "previous_failed_stage": view["failed_stage"],
        "progress": (compare_repair_progress(observation, current_observation)
                     if current_observation is not None else "indeterminate"),
        "previous_diagnostic": summary[:600],
        "previous_diagnostic_truncated": len(summary) > 600,
        "change_summary": bounded_change,
        "change_summary_truncated": bool(
            repair.get("change_summary_truncated") or bounded_change != change),
    }
