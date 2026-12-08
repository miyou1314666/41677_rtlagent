"""Compact model-facing projection of an archived candidate observation."""

from __future__ import annotations

import hashlib
import json
import re
from types import MappingProxyType
from typing import TypeGuard

from agent.context.guidance import vivado_diagnostic_key


WARNING_REVIEW_GUIDANCE = MappingProxyType({
    "DiagCode(ConstantConversion)": (
        "Calculate the actual value after conversion to the destination width and signedness. "
        "Compare it with the specified value, range or encoding. Correct a mismatching constant, "
        "conversion or declaration; retain truncation and low-bit selection explicitly required by the specification."),
    "DiagCode(VectorLiteralOverflow)": (
        "Check whether the reported literal fits its declared width and calculate its value after truncation. "
        "Correct the constant or width to match the specified value. For a negative value, "
        "put unary minus before the complete "
        "sized literal, e.g. -8'sd8."),
    "DiagCode(BitwiseOpParentheses)": (
        "Check the flagged expression's evaluation order against the specification. "
        "Use parentheses to make the required grouping explicit, preserving the required operators and operands."),
    "DiagCode(CaseDup)": (
        "Check the duplicate case matches. Correct them according to the specification, "
        "preserving required branch behavior and priority. Check effective encodings and wildcard matching; "
        "do not delete a required branch or change its priority merely to remove duplication."),
    "DiagCode(CaseOutsideRange)": (
        "Compare the selector width with each item's effective value and the specified encoding. "
        "An out-of-range item is unreachable; correct a demonstrated encoding or selector mismatch, "
        "but do not delete a required branch or widen public ports merely to silence the warning."),
    "DiagCode(CaseTypeMismatch)": (
        "Compare the effective widths and signedness of the selector and case items. "
        "Check which values actually match, including zero and each required mode; correct only a "
        "specification mismatch. If the differing types implement the required mapping, keep them unchanged."),
    "DiagCode(ArithOpMismatch)": (
        "Compare both operands' effective widths, signedness and mathematical roles. "
        "Trace the result over the specified operand ranges, including boundary values. "
        "Keep intentionally mixed types unchanged when they implement the "
        "specified range and encoding; do not widen public ports merely to remove a warning."),
    "DiagCode(UnsignedArithShift)": (
        "Check the effective type of the left operand of >>>, including any slice, concatenation or cast. "
        "An unsigned operand shifts in zeros. Compare that behavior with the specified numeric interpretation "
        "and fill bits. If sign extension is required, correct the operand's interpretation at the shift "
        "while preserving its specified width and value; a signed destination alone does not make the "
        "operand signed. Keep intentional zero-fill unchanged. Do not make unrelated signals or public "
        "ports signed merely to silence the warning."),
    "DiagCode(WidthTruncate)": (
        "Count operand, concatenation and destination widths. Trace discarded high bits and "
        "each accepted field through successive updates to the required published output, "
        "including hold, cancel and restart conditions. Correct only demonstrated loss of "
        "required bits or fields. A result bounded to the destination range can be narrowed "
        "without loss; preserve the expression that establishes that bound. "
        "Keep intentional truncation unchanged; preserve required "
        "widths, reset, priority and timing, and do not widen public ports merely to silence the warning."),
    "DiagCode(UnassignedVariable)": (
        "Find the flagged variable's declaration, reads and intended assignments. "
        "If required behavior depends on it, implement that behavior with the specified reset and hold conditions. "
        "Do not add an arbitrary initializer or default value to silence the warning."),
    "DiagCode(UndrivenPort)": (
        "Use the specified output function to check the port and its internal drivers. "
        "Implement missing logic with the required reset, enable and output timing. "
        "Connect a constant only when the specification requires that value."),
})


WARNING_REVIEW_TASK = (
    "Check each flagged expression or declaration against Original specification. "
    "Change only a demonstrated mismatch and its necessary dependencies; keep unrelated RTL unchanged. "
    "Preserve specified widths, signs, bounds and timing. If the warnings do not violate required behavior, "
    "return Current source unchanged; do not edit merely to silence them."
)


def _unique_strings(values) -> list[str]:
    if not isinstance(values, list):
        return []
    result = []
    for value in values:
        if isinstance(value, str) and value and value not in result:
            result.append(value)
    return result


def _model_location(value, *, include_column: bool = False) -> dict | None:
    if not isinstance(value, dict):
        return None
    location = {}
    if isinstance(value.get("file"), str) and value["file"]:
        location["file"] = value["file"]
    line = value.get("line")
    if isinstance(line, int) and not isinstance(line, bool) and line > 0:
        location["line"] = line
        column = value.get("column")
        if include_column and type(column) is int and column > 0:
            location["column"] = column
    return location or None


def model_diagnostic_message(view: dict) -> str:
    """Remove diagnostic location directions, preserving quoted RTL and codes."""
    message = view.get("causal_message", view.get("message")) or ""
    location = _model_location(view.get("location")) or {}
    filename, line = location.get("file"), location.get("line")
    if filename and line:
        path = re.escape(filename)
        number = str(line)
        message = re.sub(r"\s*\[" + path + ":" + number + r"(?::\d+)?\](?=\s*$)", "", message)
        message = re.sub(r'File\s+"' + path + r'"\s+Line\s+' + number + r'\s*:\s*', "", message)
    # Human location hints are not source text. Quoted tokens/literals remain
    # unchanged, including bit widths, array indices and strings containing 'line'.
    message = re.sub(r'"(?:\\.|[^"\\])*"|\x27(?:\\.|[^\x27\\])*\x27|`[^`]*`|(?P<hint>\s+(?:at|from) line \d+\b)',
                     lambda match: "" if match.group("hint") else match[0], message)
    return message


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


def _vivado_excerpt(source: str, line: int, end_line: int | None = None) -> dict | None:
    """Use complete bound source lines; never truncate a statement mid-line."""
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", source)
    if type(line) is not int or not 0 < line <= len(lines):
        return None
    start, end = line - 1, end_line or line
    if not line <= end <= len(lines) or len("".join(lines[start:end])) > 600:
        return None
    if end_line is None:
        for _ in range(2):
            if start and len("".join(lines[start - 1:end])) <= 600:
                start -= 1
            if end < len(lines) and len("".join(lines[start:end + 1])) <= 600:
                end += 1
    return {"text": "".join(lines[start:end]), "line": start + 1, "end_line": end}


def _vivado_required_change(message: str, codes: list[str]) -> str | None:
    """Narrow directions for explicit tool diagnoses, not guessed root causes."""
    if "[Synth 8-3380]" in codes and "loop condition does not converge" in message.lower():
        return ("Make the reported loop terminate with synthesis-time bounds and step. "
                "If this loop scans storage with runtime limits, iterate over its declared index range and "
                "guard the body with the original limits. Preserve iteration order and update conditions; "
                "do not truncate required iterations or narrow the index so it wraps before termination.")
    if "[XSIM 43-4286]" in codes and "Undefined system function '$parity'" in message:
        return ("Replace $parity with a reduction XOR of the same operand; invert that result only "
                "if required by the specified parity convention. Preserve the operand width.")
    if "[VRFC 10-1219]" in codes and "part-select direction" in message.lower():
        return ("Make the part-select direction agree with the vector declaration. Preserve the specified "
                "bit mapping; reverse bit order explicitly if the required mapping is reversed.")
    if "[VRFC 10-9336]" in codes and "redeclaration of ansi port" in message.lower():
        return ("Keep one ANSI port declaration for the reported port. Remove its duplicate body "
                "declaration, retaining the direction, width, signedness and variable/net kind "
                "required by its assignments.")
    if "[VRFC 10-9364]" in codes and "second declaration" in message.lower() and "ignored" in message.lower():
        return ("Find both declarations of the reported name in the same scope. Keep one declaration "
                "with the type, width and signedness required by its uses. If they represent distinct "
                "objects, rename one and update its references instead.")
    if "[Synth 8-524]" in codes and "out of range" in message.lower():
        return ("Correct the reported index or range against the declared bounds and specified bit "
                "mapping. Preserve required bits and accesses; do not clamp indices or discard data "
                "merely to remove the error.")
    return None


def _vivado_warning_guidance(message: str, codes: list[str]) -> str | None:
    """Review directions for observed warnings; these do not require a repair."""
    lower = message.lower()
    if "[VRFC 10-3705]" in codes and "select index" in lower and "out of bounds" in lower:
        return ("Compare the reported index with the vector bounds and the required bit selection. "
                "If the selection is wrong, correct the index or declaration to match the specification; "
                "do not clamp the index merely to suppress the warning.")
    if "[VRFC 10-8497]" in codes and "literal value" in lower and "truncated to fit" in lower:
        return ("Check the literal's value after truncation against the required constant. If it differs, "
                "correct its width or representation and check the receiving expression's width. "
                "Keep truncation when the specification requires those low bits.")
    if "[VRFC 10-3248]" in codes and "data object" in lower and "already declared" in lower:
        return ("Compare the reported declaration with the earlier declaration in the same scope. "
                "Keep one declaration for one object; if two distinct objects were intended, "
                "give them distinct names and update their references.")
    if "[VRFC 10-10098]" in codes and "'parity' is not a built-in system function" in lower:
        return ("Check the reported $parity call. For a parity reduction, use XOR of the same operand; "
                "invert only when required by the specified parity convention.")
    return None


def vivado_feedback_groups(records: list[dict]) -> list[list[int]]:
    """Share identical explanations, retaining every bound location and note."""
    groups, seen = [], {}
    for index, record in enumerate(records):
        key = None
        if record.get("source_line") and not record.get("notes"):
            key = json.dumps({field: record.get(field) for field in (
                "stage", "severity", "message", "diagnostic_codes", "expected", "actual",
                "required_change", "review_guidance", "stage_summary")}, sort_keys=True)
        if key is not None and key in seen:
            groups[seen[key]].append(index)
        else:
            if key is not None:
                seen[key] = len(groups)
            groups.append([index])
    return groups


def _vivado_message(record: dict) -> str:
    message = record["message"]
    location = _model_location(record.get("location")) or {}
    path, line = location.get("file"), location.get("line")
    if path and line:
        path = re.escape(path)
        message = re.sub(r"\s*\[" + path + ":" + str(line)
                         + r"(?::\d+)?\](?=\s*$)", "", message)
        message = re.sub(r'File\s+"' + path + r'"\s+Line\s+' + str(line)
                         + r'\s*:\s*', "", message)
        message = re.sub(r'["\x27]' + path + r'["\x27]\s+Line\s+' + str(line)
                         + r'[.:]\s*', "", message)
    return message


def _vivado_stage_summary(record: dict) -> bool:
    message, codes = record["message"].lower(), record["diagnostic_codes"]
    return bool(
        ("[Synth 8-6156]" in codes and "failed synthesizing module" in message)
        or ("[VRFC 10-8530]" in codes and re.search(r"module\b.+ignored\b.*previous errors", message))
        or ("[XSIM 43-3322]" in codes and re.search(r"static elaboration\b.*failed", message))
        or ("[Common 17-69]" in codes and "command failed" in message))


def model_vivado_diagnostics(observation: dict, source: str) -> list[dict]:
    """Project native Vivado records without changing their outcome or ownership."""
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if observation.get("candidate_hash") != "sha256:" + digest:
        return []
    primary = model_observation_view(observation)
    diagnostic = observation.get("diagnostic") or {}
    stage_names = ("compile", "elaborate", "synthesize")
    primary_stage = primary.get("failed_stage")
    if primary_stage not in stage_names:
        primary_stage = diagnostic.get("stage")
    if primary_stage not in stage_names:
        stages = [item for item in observation.get("stages", [])
                  if isinstance(item, dict) and item.get("name") in stage_names]
        matches = [item["name"] for item in stages if diagnostic.get("source_ref")
                   and diagnostic["source_ref"] in (item.get("evidence_refs") or [])]
        if not matches:
            matches = [item["name"] for item in stages
                       if item.get("outcome") in ("failed", "unavailable", "unknown")]
        primary_stage = matches[0] if len(matches) == 1 else "unknown"

    def is_primary_record(record):
        if record.get("stage") != primary_stage:
            return False
        primary_lines, record_lines = diagnostic.get("log_lines"), record.get("log_lines")
        return (primary_lines[0] in record_lines if primary_lines and record_lines else
                _model_location(record.get("location"), include_column=True)
                == (_model_location(diagnostic.get("location"), include_column=True)
                    or primary.get("location"))
                and record.get("message") == primary.get("causal_message"))

    records = observation.get("vivado_diagnostics")
    if not records:
        if primary_stage not in stage_names:
            return []
        # Older archives carry candidate-owned issue records and one primary.
        records = [dict(diagnostic, diagnostic_codes=primary["diagnostic_codes"])]
        records.extend(item for item in observation.get("issues", [])
                       if isinstance(item, dict) and item.get("owner") == "candidate"
                       and item.get("kind") == "rtl_diagnostic")
        records = [dict(item, stage=primary_stage, message=item.get("summary"))
                   for item in records]
        for record in records:
            severity = re.match(r"\s*(CRITICAL WARNING|WARNING|ERROR|FATAL|NOTE):",
                                record.get("message") or "", re.I)
            record["severity"] = (severity[1].lower().replace(" ", "_") if severity else
                                  record.get("severity", "unknown"))
    if not isinstance(records, list):
        return []
    if (observation.get("outcome", observation.get("status")) != "passed"
            and primary.get("causal_message")
            and diagnostic.get("source_sha256") in (None, digest)
            and not any(isinstance(item, dict) and item.get("source_sha256") in (None, digest)
                        and is_primary_record(item) for item in records)):
        severity = re.match(r"\s*(CRITICAL WARNING|WARNING|ERROR|FATAL|NOTE):",
                            primary["causal_message"], re.I)
        records = [dict(diagnostic, stage=primary_stage, message=primary["causal_message"],
                        severity=severity[1].lower().replace(" ", "_") if severity else "unknown",
                        diagnostic_codes=primary["diagnostic_codes"]), *records]
    line_count = len(re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", source))

    def source_line(record, location):
        if (record.get("source_sha256") == digest and location and location.get("file")
                and 0 < location.get("line", 0) <= line_count):
            return location["line"]

    actionable = (primary.get("owner") == "candidate"
                  and observation.get("cause", {}).get("actionable") is True
                  and observation.get("outcome", observation.get("status")) == "failed")
    result, seen = [], {}
    for record in records:
        if (not isinstance(record, dict)
                or record.get("stage") not in (*stage_names, "unknown")
                or record.get("severity") not in ("error", "fatal", "critical_warning", "warning", "note", "unknown")
                or not isinstance(record.get("message"), str) or not record["message"].strip()
                or record.get("source_sha256") not in (None, digest)):
            continue
        bound = record.get("source_sha256") == digest
        location = _model_location(record.get("location"), include_column=True)
        codes = _unique_strings(record.get("diagnostic_codes"))
        message = _vivado_message(record)
        is_primary = is_primary_record(record)
        item = {"stage": record["stage"], "severity": record["severity"], "message": message,
                "diagnostic_codes": codes, "location": location, "notes": [], "excerpts": [],
                "required_change": None}
        if bound:
            item["experience_diagnostic_keys"] = [vivado_diagnostic_key(record)]
        if line := source_line(record, location):
            item["source_line"] = line
            if record["severity"] in ("warning", "critical_warning") and primary.get("owner") != "environment":
                if instruction := _vivado_warning_guidance(message, codes):
                    item["review_guidance"] = instruction
        for field in ("expected", "actual"):
            if isinstance(record.get(field), str):
                item[field] = record[field]
        for note in record.get("notes", []):
            if not isinstance(note, dict) or not isinstance(note.get("message"), str):
                continue
            note_location = _model_location(note.get("location"), include_column=True)
            item["notes"].append({"message": _vivado_message(note), "location": note_location})
            if line := source_line(note, note_location):
                item["notes"][-1]["source_line"] = line
            excerpt = None
            if note.get("source_sha256") == digest and note_location and note_location.get("file"):
                excerpt = _vivado_excerpt(source, note_location.get("line"))
                if excerpt and excerpt not in item["excerpts"]:
                    item["excerpts"].append(excerpt)
            if ("source_line" not in item["notes"][-1] and note_location
                    and note_location.get("file") and note_location.get("line")):
                item["notes"][-1]["reported_location"] = dict(
                    note_location, file=note_location["file"].replace("\\", "/").rsplit("/", 1)[-1])
        if bound and location and location.get("file"):
            if item.get("source_line") and actionable and (
                    record["severity"] in ("error", "fatal", "critical_warning")
                    or is_primary and record["severity"] == "unknown"):
                item["required_change"] = _vivado_required_change(message, codes)
            excerpt = _vivado_excerpt(source, location.get("line"))
            if excerpt:
                item["excerpts"].insert(0, excerpt)
                if actionable and (record["severity"] in ("error", "fatal", "critical_warning")
                                   or is_primary and record["severity"] == "unknown"):
                    view = dict(primary, failed_stage=record["stage"], causal_message=message,
                                diagnostic_codes=codes, location=location)
                    detail = diagnostic if is_primary else record
                    focus = model_repair_focus(dict(observation, diagnostic=detail), view, source)
                    if focus and focus["message"].startswith(message + "\n"):
                        item["notes"].append({"message": focus["message"][len(message) + 1:],
                                              "location": location, "source_line": location["line"]})
                    focused_excerpts = []
                    for text in (focus or {}).get("excerpts", []):
                        start = source.find(text)
                        if start < 0 or source.find(text, start + 1) >= 0:
                            continue
                        first = len(re.findall(r"\r\n|\r|\n", source[:start])) + 1
                        last = first + len(re.findall(r"\r\n|\r|\n", text.rstrip("\r\n")))
                        focused = _vivado_excerpt(source, first, last)
                        if focused and focused not in focused_excerpts:
                            focused_excerpts.append(focused)
                    if focused_excerpts:
                        item["excerpts"] = focused_excerpts + [text for text in item["excerpts"][1:]
                                                               if text not in focused_excerpts]
                    item["required_change"] = ((focus or {}).get("required_change")
                                               or _vivado_required_change(message, codes))
        if location and location.get("file") and location.get("line") and "source_line" not in item:
            item["reported_location"] = dict(
                location, file=location["file"].replace("\\", "/").rsplit("/", 1)[-1])
        identity = {k: v for k, v in item.items()
                    if k not in ("excerpts", "required_change", "reported_location", "source_line",
                                 "experience_diagnostic_keys")}
        identity["notes"] = [{k: v for k, v in note.items() if k not in ("reported_location", "source_line")}
                             for note in item["notes"]]
        key = json.dumps(identity, sort_keys=True, ensure_ascii=False)
        if key in seen:
            index = seen[key]
            was_primary, existing = result[index]
            experience_keys = list(dict.fromkeys([
                *existing.get("experience_diagnostic_keys", []),
                *item.get("experience_diagnostic_keys", [])]))
            if (bool(item.get("source_line")), bool(item["excerpts"]), bool(item["required_change"])) <= (
                    bool(existing.get("source_line")), bool(existing["excerpts"]), bool(existing["required_change"])):
                item = existing
            if experience_keys:
                item["experience_diagnostic_keys"] = experience_keys
            result[index] = (was_primary or is_primary, item)
        else:
            seen[key] = len(result)
            result.append((is_primary, item))
    blocking_stages = {item["stage"] for _, item in result
                       if item["severity"] in ("error", "fatal", "critical_warning")
                       and not _vivado_stage_summary(item)}
    for _, item in result:
        if item["stage"] in blocking_stages and _vivado_stage_summary(item):
            item.update(stage_summary=True, excerpts=[], required_change=None)
    # Keep tool order within severity; promote the actual primary only by exact evidence.
    result.sort(key=lambda pair: (
        bool(pair[1].get("stage_summary")),
        not pair[0],
        {"error": 0, "fatal": 0, "critical_warning": 1, "warning": 2, "note": 3, "unknown": 4}[pair[1]["severity"]]))
    return [item for _, item in result]


def model_duplicate_view(feedback: dict, observation: dict, source: str) -> dict:
    """Bind a rejected duplicate to the failed parent actually being repaired.

    Runtime identifies the archived match; this projection cannot infer that an
    older candidate has the latest parent's diagnostic.
    """
    if not isinstance(feedback, dict) or not isinstance(observation, dict):
        raise ValueError("Duplicate feedback requires a candidate observation")
    fields = ("parent_attempt_id", "parent_candidate_hash", "repeated_attempt_id",
              "repeated_candidate_hash", "observation_ref")
    if any(not isinstance(feedback.get(key), str) or not feedback[key] for key in fields):
        raise ValueError("Duplicate feedback requires complete candidate identities")
    for key in ("parent_attempt_id", "repeated_attempt_id"):
        if not re.fullmatch(r"attempt_[0-9]{3}", feedback[key]):
            raise ValueError("Duplicate feedback has an invalid attempt identity")
    for key in ("parent_candidate_hash", "repeated_candidate_hash"):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", feedback[key]):
            raise ValueError("Duplicate feedback has an invalid candidate hash")
    cause = observation.get("cause") or {}
    digest = "sha256:" + hashlib.sha256(source.encode("utf-8")).hexdigest()
    if (feedback["parent_attempt_id"] != observation.get("attempt_id")
            or feedback["parent_candidate_hash"] != digest
            or observation.get("candidate_hash") != digest
            or feedback["observation_ref"] != observation.get("archive_ref")
            or observation.get("outcome", observation.get("status")) != "failed"
            or cause.get("owner") != "candidate"
            or cause.get("actionable") is not True or cause.get("retryable") is not True):
        raise ValueError("Duplicate feedback does not identify the actionable failed parent")
    same_parent = feedback["repeated_attempt_id"] == feedback["parent_attempt_id"]
    if (same_parent != (feedback["repeated_candidate_hash"] == digest)
            or feedback["repeated_attempt_id"] > feedback["parent_attempt_id"]):
        raise ValueError("Duplicate feedback has inconsistent historical identity")
    return {"same_parent": same_parent,
            "parent_attempt_id": feedback["parent_attempt_id"],
            "repeated_attempt_id": feedback["repeated_attempt_id"]}


def model_slang_warnings(observation: dict, source: str) -> list[dict]:
    """Project source-bound advisory diagnostics without changing repair routing."""
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if observation.get("candidate_hash") != "sha256:" + digest:
        return []
    warnings, seen = [], set()
    for gate in observation.get("gates", observation.get("source_diagnostics", [])):
        evidence = gate.get("evidence") or {}
        if evidence.get("tool") != "pyslang" or evidence.get("source_sha256") != digest:
            continue
        for record in evidence.get("diagnostics", []):
            if record.get("severity") != "warning":
                continue
            identity = json.dumps(record, sort_keys=True)
            if record.get("offset") is not None and identity in seen:
                continue
            seen.add(identity)
            warnings.append({**record, "source_sha256": digest})
    return warnings


def _slang_source_spans(record: dict, source: str) -> list[tuple[int, int]]:
    """Locate plain native output bound to this source; keep its code and pointers."""
    native = record.get("compiler_diagnostic", "")
    header = record.get("severity", "error") + ": " + record.get("message", "") + "\n"
    offset = record.get("offset")
    if (not source
            or record.get("source_sha256") != hashlib.sha256(source.encode()).hexdigest()
            or type(offset) is not int or not 0 <= offset < len(source)
            or not native.startswith(header)):
        return []
    body = re.split(r"\r\n|\r|\n", native[len(header):])
    # Notes, fix-its and unfamiliar output stay atomic, including their code.
    lines = list(re.finditer(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", source))
    source_lines = {line.group().rstrip("\r\n") for line in lines}
    if (not body or not any("^" in line for line in body)
            or re.search(r"(?m)^\s*(?:note|warning|error|fatal error):", native[len(header):])
            or any(
            line.strip() and line not in source_lines and not re.fullmatch(r"[ \t~^]+", line)
            for line in body)):
        return []
    spans = []
    # Precomputed excerpts include surrounding context, not just diagnostic code.
    # Share only the compiler's locations; declarations are supplemented separately.
    positions = [(offset, offset + 1)] + [
        (span["start"], span["end"]) for span in record.get("ranges", [])
        if type(span.get("start")) is int and type(span.get("end")) is int
        and 0 <= span["start"] < span["end"] <= len(source)]
    for start, end in positions:
        first = next(line for line in lines if line.start() <= start < line.end())
        last = next(line for line in lines if line.start() <= end - 1 < line.end())
        spans.append((first.start(), last.start() + len(last.group().rstrip("\r\n"))))
    covered_lines = {line for start, end in spans
                     for line in re.split(r"\r\n|\r|\n", source[start:end])}
    if any(line.strip() and not re.fullmatch(r"[ \t~^]+", line) and line not in covered_lines
           for line in body):
        return []
    return sorted(set(spans))


def _slang_line_references(record: dict, source: str) -> str:
    """Reference only character offsets bound to this exact candidate source."""
    if record.get("source_sha256") != hashlib.sha256(source.encode()).hexdigest():
        return ""
    lines = list(re.finditer(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", source))

    def position(offset: int) -> tuple[int, int]:
        return next((index, offset - line.start() + 1)
                    for index, line in enumerate(lines, 1)
                    if line.start() <= offset < line.end())

    references = []
    offset = record.get("offset")
    if type(offset) is int and 0 <= offset < len(source):
        line, column = position(offset)
        references.append(f"line {line}, column {column}")
    for span in record.get("ranges", []):
        if not _valid_span(span, source):
            continue
        first, last = position(span["start"]), position(span["end"] - 1)
        if first == last:
            reference = f"line {first[0]}, column {first[1]}"
        elif first[0] == last[0]:
            reference = f"line {first[0]}, columns {first[1]}-{last[1]}"
        else:
            reference = f"lines {first[0]}-{last[0]}"
        if reference not in references:
            references.append(reference)
    parts = ["Current source: " + "; ".join(references) + "."] if references else []
    declaration = record.get("declaration_offset")
    if type(declaration) is int and 0 <= declaration < len(source):
        line, column = position(declaration)
        parts.append(f"Declaration: line {line}, column {column}.")
    return "\n".join(parts)


def slang_feedback_groups(errors: list[dict], *, source: str = "") -> list[list[int]]:
    """Share exact messages with source coverage or proven references to one net.

    Indices refer to the complete archived repair_errors list. This is display
    compression, not root-cause classification or evidence that an edit is safe.
    """
    groups, by_identity = [], {}
    for index, error in enumerate(errors):
        native = error.get("compiler_diagnostic", "")
        declaration = error.get("declaration_offset")
        name = error.get("identifier")
        # The worker resolves AssignToNet through the compiler's lexical scope.
        # Do not parse arbitrary native notes: any extra diagnostic stays atomic.
        can_group = (error.get("code") == "DiagCode(AssignToNet)"
                     and type(declaration) is int and declaration >= 0
                     and isinstance(name, str) and bool(name)
                     and bool(error.get("source_sha256"))
                     and bool(native) and native.startswith("error: " + error["message"] + "\n")
                     and not re.search(r"(?m)^\s*(?:note|warning|error|fatal error):", native.split("\n", 1)[1]))
        key = (error.get("source_sha256"), error.get("code"), declaration, name,
               error.get("message"), json.dumps(error.get("arguments"), sort_keys=True),
               error.get("required_change")) if can_group else None
        if error.get("severity") == "warning":
            header = "warning: " + error.get("message", "") + "\n"
            # Share only the exact native heading; retain every source excerpt.
            # Notes and unknown locations remain atomic.
            body = native[len(header):] if native.startswith(header) else ""
            if (body.strip() and type(error.get("offset")) is int
                    and error["offset"] >= 0 and error.get("source_sha256")
                    and not error.get("required_change")
                    and not re.search(r"(?m)^\s*(?:note|warning|error|fatal error):", body)):
                key = ("warning", error["source_sha256"], error.get("code"),
                       error.get("message"),
                       json.dumps(error.get("arguments"), sort_keys=True),
                       error.get("required_change"))
        if key is None and _slang_source_spans(error, source):
            key = ("message", error["source_sha256"], error.get("severity", "error"),
                   error.get("code"), error.get("message"),
                   json.dumps(error.get("arguments"), sort_keys=True), error.get("required_change"))
        if key is not None and key in by_identity:
            groups[by_identity[key]].append(index)
        else:
            if key is not None:
                by_identity[key] = len(groups)
            groups.append([index])
    return groups


def slang_feedback_text(errors: list[dict], groups: list[list[int]] | None = None, *,
                        source: str = "", regions: list | None = None,
                        compact: bool = False, line_references: bool = False) -> str:
    """Render diagnostic groups without implying common causality."""
    own_regions = bool(source) and regions is None
    if own_regions:
        regions = []
    messages, edits = [], {}
    groups = slang_feedback_groups(errors, source=source) if groups is None else groups
    for members in groups:
        index = members[0] + 1
        error = errors[members[0]]
        label = "Warning" if error.get("severity") == "warning" else "Error"
        code = error["code"]
        if code.startswith("DiagCode(") and code.endswith(")"):
            code = code[9:-1]
        heading = f"### {label} {', '.join(str(i + 1) for i in members)}: {code}"
        compiler_text = error.get("compiler_diagnostic")
        same_net = (error.get("code") == "DiagCode(AssignToNet)" and error.get("identifier")
                    and type(error.get("declaration_offset")) is int
                    and all(errors[m].get("declaration_offset") == error["declaration_offset"]
                            and errors[m].get("identifier") == error["identifier"] for m in members))
        spans = [_slang_source_spans(errors[member], source) for member in members]
        if line_references:
            references = [_slang_line_references(errors[member], source) for member in members]
            if all(references) and all(span or not errors[member].get("compiler_diagnostic")
                                       for member, span in zip(members, spans)):
                messages.append(heading)
                messages.append(error["message"])
                messages.extend(f"{label} {member + 1}: {reference}"
                                for member, reference in zip(members, references))
                if same_net:
                    messages.append(f"Declared net: {error['identifier']}.")
            else:
                # Retain native notes and existing grouping when source mapping is incomplete.
                messages.append(slang_feedback_text(errors, [members], compact=compact))
                for member, reference in zip(members, references):
                    if reference:
                        messages.append(f"{label} {member + 1}: {reference}")
                continue
            for member in members:
                if instruction := errors[member].get("required_change"):
                    edits.setdefault(instruction, []).append(member + 1)
            continue
        if regions is not None and all(spans):
            labels = [f"{label} {member + 1}" for member in members]
            messages.append(heading + "\n" + error["message"] if compact else
                            f"{', '.join(labels)} [{error['code']}]: {error['message']}")
            for member, member_label, member_spans in zip(members, labels, spans):
                body = errors[member]["compiler_diagnostic"].split("\n", 1)[1]
                regions.append((min(start for start, _ in member_spans),
                                max(end for _, end in member_spans), member_label, body))
            if same_net:
                messages.append(f"{len(members)} occurrences refer to the same declared net "
                                f"'{error['identifier']}'." if len(members) > 1 else
                                f"Declared net: {error['identifier']}.")
            if error.get("required_change"):
                edits.setdefault(error["required_change"], []).extend(member + 1 for member in members)
            continue
        if len(members) > 1 and ((label == "Error" and not same_net)
                                or (label == "Warning" and error.get("required_change"))):
            messages.extend(slang_feedback_text(errors, [[member]], compact=compact) for member in members)
            continue
        if len(members) > 1:
            messages.append(heading + "\n" + error["message"] if compact else
                            f"{label}s {', '.join(str(i + 1) for i in members)} "
                            f"[{error['code']}]: {error['message']}")
            for member in members:
                body = errors[member]["compiler_diagnostic"].split("\n", 1)[1]
                messages.append(f"{label} {member + 1}:\n{body}")
            if same_net:
                messages.append(f"{len(members)} occurrences refer to the same declared net "
                                f"'{error['identifier']}'.")
            if error.get("required_change"):
                edits.setdefault(error["required_change"], []).extend(member + 1 for member in members)
            continue
        if compiler_text:
            messages.append(heading + "\n" + compiler_text if compact else
                            f"{label} {index} [{error['code']}], compiler output:\n{compiler_text}")
        else:
            messages.append(heading + "\n" + error["message"] if compact else
                            f"{label} {index} [{error['code']}]: {error['message']}")
        if error.get("required_change"):
            edits.setdefault(error["required_change"], []).append(index)
    for instruction, indices in edits.items():
        messages.append("Required edit for errors " + ", ".join(map(str, indices)) + ": " + instruction)
    text = ("\n" if compact else "\n\n").join(messages)
    if own_regions and regions:
        text += "\n\nShared compiler source excerpts:\n" + slang_shared_excerpts(regions, source)
    return text


def slang_feedback_excerpts(errors: list[dict], source: str,
                            groups: list[list[int]], *, shared_regions: list | None = None
                            ) -> list[tuple[list[int], str]]:
    """Project already validated spans for displayed groups, using their error IDs."""
    regions = []
    for members in groups:
        for index in members:
            error = errors[index]
            for span in error.get("source_spans", []):
                declaration = error.get("declaration_offset")
                # Native output already carries the error and note code. Only
                # the separately resolved declaration needs an extra excerpt.
                if error.get("compiler_diagnostic") and not (
                        type(declaration) is int
                        and span["start"] <= declaration < span["end"]):
                    continue
                regions.append((span["start"], span["end"], members[0] + 1))
    if shared_regions is not None:
        shared_regions.extend((start, end, f"Error {index}", "") for start, end, index in regions)
        return []
    return _merge_source_regions(regions, source)


def _merge_source_regions(regions: list, source: str) -> list:
    """Merge source intervals, keeping all diagnostic references attached."""
    merged = []
    for start, end, index in sorted(set(regions)):
        if (merged and (start < merged[-1][1]
                        or (start <= merged[-1][1] + 1
                            and source[merged[-1][1]:start] in ("", "\n")
                            and max(end, merged[-1][1]) - merged[-1][0] <= 600))):
            merged[-1][1] = max(end, merged[-1][1])
            merged[-1][2].add(index)
        else:
            merged.append([start, end, {index}])
    return [(sorted(indices), source[start:end]) for start, end, indices in merged]


def _slang_excerpt_blocks(regions: list, source: str) -> list:
    # Keep compiler code and pointers together. Share only identical native blocks
    # at the same source interval; declarations still use ordinary span merging.
    native, declarations = {}, []
    for start, end, label, body in regions:
        if body:
            native.setdefault((start, end, body), []).append(label)
        else:
            declarations.append((start, end, label))
    blocks = [(list(dict.fromkeys(labels)), "```text\n" + body + "\n```\n")
              for (_, _, body), labels in native.items()]
    blocks.extend(
        (labels, "see Current source.\n" if text.strip() == source.strip() else
        "```verilog\n" + text + ("" if text.endswith("\n") else "\n") + "```\n")
        for labels, text in _merge_source_regions(declarations, source))
    return blocks


def slang_shared_excerpts(regions: list, source: str) -> str:
    return "\n".join(", ".join(labels) + ":\n" + text
                     for labels, text in _slang_excerpt_blocks(regions, source))


def slang_feedback_sections(errors: list[dict], warnings: list[dict], *, source: str,
                            error_groups: list[list[int]], include_declarations: bool,
                            warning_review: bool, line_references: bool = False,
                            error_experience: list[tuple[list[int], str]] | None = None) -> tuple[str, str]:
    """Keep each diagnostic group beside its evidence; share identical evidence once."""
    blocks, regions, edits, guides = [], [], {}, {}
    for label, records, groups in (
            ("Error", errors, error_groups),
            ("Warning", warnings, slang_feedback_groups(warnings, source=source))):
        # Required edits are attached once, with all affected visible IDs.
        plain_records = [{k: v for k, v in record.items() if k != "required_change"}
                         for record in records]
        for group in groups:
            ids = [f"{label} {i + 1}" for i in group]
            text = slang_feedback_text(plain_records, [group], source=source, regions=regions,
                                       compact=True, line_references=line_references)
            if label == "Warning" and warning_review:
                code = records[group[0]]["code"]
                guides.setdefault(code, []).extend(ids)
            blocks.append((label, ids, [text]))
            for i in group:
                if instruction := records[i].get("required_change"):
                    edits.setdefault(instruction, []).append(f"{label} {i + 1}")
    if include_declarations and not line_references:
        slang_feedback_excerpts(errors, source, error_groups, shared_regions=regions)
    # Put shared evidence at its first diagnostic, naming every related ID.
    attachments = _slang_excerpt_blocks(regions, source)
    attachments.extend((ids, "Required edit: " + instruction)
                       for instruction, ids in edits.items())
    attachments.extend((ids, f"Review guidance ({code[9:-1]}): {WARNING_REVIEW_GUIDANCE[code]}")
                       for code, ids in guides.items())
    visible_errors = {i for group in error_groups for i in group}
    for indices, text in error_experience or []:
        ids = [f"Error {i + 1}" for i in indices if i in visible_errors]
        if ids:
            attachments.append((ids, "Repair experience:\n" + text))
    for ids, text in attachments:
        for _, group_ids, parts in blocks:
            if set(ids).intersection(group_ids):
                parts.append(("" if ids == group_ids else ", ".join(ids) + ":\n") + text.rstrip())
                break
    return tuple("\n\n".join("\n".join(parts) for kind, _, parts in blocks if kind == label)
                 for label in ("Error", "Warning"))


def model_repair_focus(observation: dict, view: dict, source: str) -> dict | None:
    """Locate repair evidence only when both records identify this exact source.

    Tool offsets are character offsets into the unmodified source. Compiler line
    locations are usable only after the tool has bound them to its staged RTL.
    This projection neither parses RTL nor guesses a replacement or insertion.
    """
    digest = hashlib.sha256(source.encode("utf-8")).hexdigest()
    if (view.get("owner") != "candidate"
            or observation.get("cause", {}).get("actionable") is not True
            or observation.get("outcome", observation.get("status")) != "failed"
            or observation.get("candidate_hash") != "sha256:" + digest):
        return None
    if view.get("failed_stage") == "static":
        gate = next((item for item in observation.get("gates", [])
                     if isinstance(item, dict) and item.get("status") == "failed"), {})
        evidence = gate.get("evidence") or {}
        if (isinstance(evidence, dict)
                and evidence.get("diagnostic_code") == "FODEX-STATIC-SLANG-001"
                and evidence.get("source_sha256") == digest
                and gate.get("summary") == view.get("causal_message")):
            errors = evidence.get("repair_errors")
            if isinstance(errors, list) and errors:
                for error in errors:
                    if (not isinstance(error, dict) or error.get("source_sha256") != digest
                            or not isinstance(error.get("code"), str)
                            or not isinstance(error.get("message"), str)):
                        return None
                    excerpts = (_detail_excerpts(error, source, digest)
                                if error.get("source_spans") else [])
                    if excerpts is None:
                        return None
                # Older repair records omit arguments/ranges; recover them from
                # the same archived native diagnostic without mutating evidence.
                native_records = {
                    (d.get("code"), d.get("offset"), d.get("message"), d.get("compiler_diagnostic")): d
                    for d in evidence.get("diagnostics", []) if isinstance(d, dict)}
                errors = [{**native_records.get((e.get("code"), e.get("offset"), e.get("message"),
                                                e.get("compiler_diagnostic")), {}), **e} for e in errors]
                snippets = slang_feedback_excerpts(errors, source, slang_feedback_groups(errors))
                return {"message": slang_feedback_text(errors),
                        "excerpts": [text for _, text in snippets],
                        "required_change": (
                            "Resolve every listed slang compiler error in Current source.\n"
                            "- Use the reported source locations and compiler notes to locate each fault. "
                            "Apply any attached Required edit and update affected references.\n"
                            "- Preserve the functionality, module interface, widths, clock events, reset behavior "
                            "and output timing required by Original specification; leave unrelated code unchanged."),
                        "slang_errors": errors,
                        "excerpt_errors": [indices for indices, _ in snippets]}
            excerpts = _detail_excerpts(evidence, source, digest)
            message, compiler_code = evidence.get("error_message"), evidence.get("compiler_code")
            if (excerpts is not None and len(excerpts) == 1
                    and isinstance(message, str) and message
                    and isinstance(compiler_code, str) and compiler_code
                    and gate["summary"] == f"pyslang {compiler_code}: {message}"
                    + "\nCode excerpt:\n" + excerpts[0]):
                return {"message": message, "excerpts": excerpts,
                        "required_change": None}
        return None
    if view.get("failed_stage") not in ("compile", "elaborate", "synthesize"):
        return None
    diagnostic = observation.get("diagnostic") or {}
    if diagnostic.get("source_sha256") != digest:
        return None
    location = view.get("location") or {}
    line = location.get("line")
    lines = re.findall(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", source)
    if (not isinstance(line, int) or isinstance(line, bool) or not 0 < line <= len(lines)
            or not location.get("file")):
        return None
    message = model_diagnostic_message(view)
    # Existing slang evidence already travels with this Vivado observation.
    # Only compiler-bound declarations and a uniquely located header are shown.
    line_start = sum(len(item) for item in lines[:line - 1])
    loop_matches = []
    for gate in observation.get("source_diagnostics", []):
        evidence = gate.get("evidence", {}) if isinstance(gate, dict) else {}
        if (evidence.get("tool") != "pyslang" or evidence.get("source_sha256") != digest
                or gate.get("status") != "passed"):
            continue
        contexts = evidence.get("loop_contexts", [])
        for context in contexts if isinstance(contexts, list) else []:
            if not isinstance(context, dict):
                continue
            header, declaration = context.get("header_span"), context.get("declaration_span")
            if (not _valid_span(header, source) or not _valid_span(declaration, source)
                    or any(span["end"] - span["start"] > 600 for span in (header, declaration))
                    or not header["start"] < line_start + len(lines[line - 1])
                    or not header["end"] > line_start):
                continue
            if context not in loop_matches:
                loop_matches.append(context)
    if len(loop_matches) == 1:
        context = loop_matches[0]
        instruction = context.get("termination_instruction")
        action = None
        if ((re.search(r"\bloop limit\b.*\bexceeded\b", message, re.I)
             or ("[Synth 8-3380]" in view.get("diagnostic_codes", [])
                 and "loop condition does not converge" in message.lower()))
                and isinstance(instruction, str) and 0 < len(instruction) <= 600):
            action = instruction
        return {"message": message,
                "excerpts": [source[span["start"]:span["end"]] for span in
                             (context["declaration_span"], context["header_span"])],
                "required_change": action}
    detail = diagnostic.get("repair_detail")
    if isinstance(detail, dict) and detail.get("kind") == "module_scope_assignment":
        excerpts = _detail_excerpts(detail, source, digest)
        statement = detail.get("statement_span")
        error, action = detail.get("error_message"), detail.get("required_change")
        line_start = sum(len(item) for item in lines[:line - 1])
        if (excerpts is not None and _valid_span(statement, source)
                and statement["start"] < line_start + len(lines[line - 1])
                and statement["end"] > line_start
                and any(span["start"] <= statement["start"] < statement["end"] <= span["end"]
                        for span in detail["source_spans"])
                and isinstance(error, str) and error and isinstance(action, str) and action):
            return {"message": message + "\n" + error, "excerpts": excerpts,
                    "required_change": action}
    # Whole lines only; an overlong line stays available in Current source.
    start, end = line - 1, line
    if len(lines[start]) > 600:
        return None
    # Include preceding closers even when a blank line/comment precedes the error.
    for neighbor in range(4):
        if start > 0 and len("".join(lines[start - 1:end])) <= 600:
            start -= 1
        if neighbor < 2 and end < len(lines) and len("".join(lines[start:end + 1])) <= 600:
            end += 1
    return {"message": message, "excerpts": ["".join(lines[start:end])],
            "required_change": None}


def _detail_excerpts(evidence: dict, source: str, digest: str) -> list[str] | None:
    if evidence.get("source_sha256") != digest:
        return None
    spans, excerpts = evidence.get("source_spans"), evidence.get("excerpts")
    if (not isinstance(spans, list) or not isinstance(excerpts, list)
            or not 0 < len(spans) == len(excerpts) <= 2):
        return None
    for span, excerpt in zip(spans, excerpts):
        if (not _valid_span(span, source) or source[span["start"]:span["end"]] != excerpt
                or len(excerpt) > 600):
            return None
    return excerpts


def _valid_span(span: object, source: str) -> TypeGuard[dict]:
    return (isinstance(span, dict)
            and type(span.get("start")) is int and type(span.get("end")) is int
            and 0 <= span["start"] < span["end"] <= len(source))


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


def _slang_error_codes(observation: dict) -> set[str] | None:
    """Read source-bound compiler types, without comparing rendered snippets."""
    gate = next((item for item in observation.get("gates", [])
                 if isinstance(item, dict) and item.get("status") == "failed"), {})
    evidence = gate.get("evidence") or {}
    if (not isinstance(evidence, dict)
            or evidence.get("diagnostic_code") != "FODEX-STATIC-SLANG-001"
            or not isinstance(evidence.get("source_sha256"), str)
            or observation.get("candidate_hash") != "sha256:" + evidence["source_sha256"]):
        return None
    errors = evidence.get("repair_errors")
    if not isinstance(errors, list) or not errors:
        return None
    if any(not isinstance(error, dict) or not isinstance(error.get("code"), str)
           or not error["code"] or error.get("source_sha256") != evidence["source_sha256"]
           for error in errors):
        return None
    return {error["code"] for error in errors}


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
            or previous.get("purpose") != current.get("purpose")):
        return "indeterminate"
    old, new = model_observation_view(previous), model_observation_view(current)
    old_stage, new_stage = old["failed_stage"], new["failed_stage"]
    if old_stage not in ("static", "compile", "elaborate", "synthesize") or new_stage not in (
            "static", "compile", "elaborate", "synthesize"):
        return "indeterminate"
    if (old_stage == new_stage == "static"
            and "FODEX-STATIC-SLANG-001" in old["diagnostic_codes"]
            and "FODEX-STATIC-SLANG-001" in new["diagnostic_codes"]):
        old_codes, new_codes = _slang_error_codes(previous), _slang_error_codes(current)
        if old_codes is None or new_codes is None:
            return "indeterminate"
        return "same_diagnostic_kind" if old_codes & new_codes else "unmatched_diagnostics"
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
    summary = model_diagnostic_message(view)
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
