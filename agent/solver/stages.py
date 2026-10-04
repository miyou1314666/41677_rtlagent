"""Structured handoffs for the competition runtime Skill stages."""

import hashlib
import json
from pathlib import Path
import re


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def catalog_snapshot(path: Path | tuple[Path, ...]) -> tuple[dict, dict]:
    """Freeze catalog sources once; preserve the existing single-file contract."""
    paths = path if isinstance(path, tuple) else (path,)
    if not paths:
        raise ValueError("At least one experience catalog is required")
    contents = [Path(source).read_bytes() for source in paths]
    values = [json.loads(data) for data in contents]
    for value in values:
        if not isinstance(value, dict) or not isinstance(value.get("lessons"), list):
            raise ValueError("Runtime knowledge catalog must contain a lessons array")
    value = {**values[0], "lessons": [item for source in values for item in source["lessons"]]}
    if len(paths) > 1:
        ids = [item.get("id") for item in value["lessons"] if isinstance(item, dict)]
        if len(ids) != len(set(ids)):
            raise ValueError("Experience catalog IDs must be unique across sources")
    # Length framing prevents ambiguous concatenation and binds every source,
    # including empty or currently ineligible catalogs, into the frozen identity.
    data = (contents[0] if len(contents) == 1 else
            b"fodex-experience-catalogs-v1\0" + b"".join(
                len(content).to_bytes(8, "big") + content for content in contents))
    promoted = [item for item in value["lessons"]
                if isinstance(item, dict) and item.get("trust_state") == "promoted"]
    digest = hashlib.sha256(data).hexdigest()
    return {**value, "lessons": promoted}, {
        "snapshot_id": f"sha256:{digest[:16]}",
        "catalog_hash": f"sha256:{digest}", "empty": not promoted,
        "promoted_entry_count": len(promoted),
    }


def _interface(prompt: str, interface: str) -> tuple[str | None, str, list[dict]]:
    source = interface if interface.strip() else prompt
    match = re.search(r"\bmodule\s+([A-Za-z_][A-Za-z0-9_$]*)\s*\((.*?)\)\s*[;.]", source, re.S)
    if not match:
        if interface.strip():
            declared = re.search(r"\bmodule\s+([A-Za-z_][A-Za-z0-9_$]*)\b", interface)
            return (declared.group(1) if declared else None,
                    "explicit" if declared else "missing", [])
        named = re.search(
            r"\b(?:module\s+named|(?:implement|design|write)\s+(?:a\s+)?module(?:\s+named)?)"
            r"\s+[`'\"]?([A-Za-z_][A-Za-z0-9_$]*)", prompt, re.I)
        return (named.group(1) if named else None,
                "inferred" if named else "missing", [])
    ports = []
    direction = None
    for item in match.group(2).split(","):
        item = item.strip()
        declared = re.match(r"(input|output|inout)\b", item)
        if declared:
            direction = declared.group(1)
            item = item[declared.end():].strip()
        if direction is None:
            return match.group(1), "explicit" if interface.strip() else "inferred", []
        signed = bool(re.search(r"\bsigned\b", item))
        item = re.sub(r"\b(?:wire|reg|logic|signed|unsigned)\b", " ", item).strip()
        width_match = re.match(r"(\[[^]]+\])", item)
        width = width_match.group(1) if width_match else "1"
        if width_match:
            item = item[width_match.end():].strip()
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", item):
            return match.group(1), "explicit" if interface.strip() else "inferred", []
        role = "clock" if item in ("clk", "clock") else "reset" if "reset" in item or item.startswith("rst") else "data"
        ports.append({"name": item, "direction": direction, "width": width,
                      "signed": signed, "role": role,
                      "basis": "explicit" if interface.strip() else "inferred"})
    return match.group(1), "explicit" if interface.strip() else "inferred", ports


_NEGATION_WORDS = {"no", "not", "without", "avoid", "avoids", "avoiding", "never",
                   "neither"}
_NEGATION_SCOPE_WORDS = {
    "a", "an", "the", "any", "all", "and", "or", "nor", "to", "be", "with",
    "clock", "clocked", "clocks", "reset", "resets", "state", "states", "cycle",
    "cycles", "latency", "latencies", "pipeline", "pipelined", "pipelining",
    "latch", "latches", "storage", "logic", "sequential", "combinational",
    "use", "uses", "using", "used", "infer", "infers", "inferred", "include",
    "includes", "included", "require", "requires", "required", "need", "needs",
    "needed", "have", "has", "having", "is", "are",
}


def _negated_feature_occurrence(text: str, start: int, end: int) -> bool:
    """Recognize bounded natural-language denial without masking later clauses."""
    prefix = text[:start]
    clause = re.split(r"[.;:!?]|\b(?:but|however|except|instead)\b", prefix)[-1]
    words = re.findall(r"[a-z]+(?:-[a-z]+)?", clause)
    for index in range(len(words) - 1, -1, -1):
        if words[index] not in _NEGATION_WORDS:
            continue
        intervening = words[index + 1:]
        if len(intervening) <= 12 and all(
                word in _NEGATION_SCOPE_WORDS for word in intervening):
            return True
        break
    if prefix.endswith("non-"):
        return True
    suffix = text[end:end + 80]
    return bool(re.match(
        r"\s*(?:-|\bis\s+|\bare\s+|\bshould\s+be\s+|\bmust\s+be\s+)"
        r"(?:not\s+)?(?:free|unused|unneeded|unnecessary|absent|not\s+required)\b",
        suffix))


def _has_affirmed_feature(text: str, *patterns: str) -> bool:
    return any(
        not _negated_feature_occurrence(text, match.start(), match.end())
        for pattern in patterns
        for match in re.finditer(pattern, text)
    )


def decompose_problem(prompt: str, interface: str) -> dict:
    """Conservative, traceable decomposition without inventing observable behavior."""
    top, basis, ports = _interface(prompt, interface)
    lowered = prompt.lower()
    sequential = _has_affirmed_feature(
        lowered, r"\bposedge\b", r"\bnegedge\b", r"\bclock(?:ed|ing)?\b",
        r"\breset\b", r"\balways_ff\b")
    combinational = _has_affirmed_feature(
        lowered, r"\bassign\b", r"\bcombinational(?:ly)?\b", r"\balways_comb\b",
        r"\btruth\s+table\b", r"\bbitwise\b", r"\blogical[- ](?:or|and)\b",
        r"\bcomputes?\b", r"\binverse\s*\(not\)")
    classification = "mixed" if sequential and combinational else "sequential" if sequential else "combinational" if combinational else "ambiguous"
    source_lines = [line.strip() for line in prompt.splitlines() if line.strip()]
    requirements = []
    for number, line in enumerate(source_lines[:100], 1):
        category = "interface" if re.search(r"\b(?:input|output|inout|module)\b", line, re.I) else "behavior"
        requirements.append({"id": f"R{number}", "category": category,
                             "requirement": line, "source": "problem",
                             "conditions": [], "dependencies": [], "status": "specified"})
    ambiguities = []
    status = "ready"
    if top is None:
        status = "blocked"
        ambiguities.append({"id": "A1", "severity": "blocking",
                            "issue": "The required top module cannot be determined",
                            "impact": "A compatible public module cannot be generated",
                            "assumption": None, "confidence": "high"})
    elif not interface.strip():
        status = "ready_with_assumptions"
        ambiguities.append({"id": "A1", "severity": "nonblocking",
                            "issue": "No separate explicit interface file was supplied",
                            "impact": "The public interface is inferred only from the problem text",
                            "assumption": "Use only module and port declarations stated in the problem",
                            "confidence": "medium"})
    features = [classification]
    if _has_affirmed_feature(lowered, r"\breset\b", r"\brst\b"):
        features.append("reset")
    if re.search(r"\b(?:counter|count)\b", lowered):
        features.append("counter")
    if _has_affirmed_feature(
            lowered, r"\bpipeline(?:d|s|ing)?\b", r"\blatenc(?:y|ies)\b"):
        features.append("pipeline")
    if re.search(r"\b(?:valid|ready)\b", lowered):
        features.append("handshake")
    if _has_affirmed_feature(lowered, r"\bbitwise\b"):
        features.append("vector_bitwise_logic")
    if _has_affirmed_feature(lowered, r"\blogical[- ](?:or|and)\b"):
        features.append("scalar_logical_logic")
    if _has_affirmed_feature(
            lowered, r"\bconcatenat\w*\b", r"\bupper\s+half\b",
            r"\blower\s+half\b", r"\bbit\s+packing\b"):
        features.append("vector_packing")
    latch_required = _has_affirmed_feature(
        lowered,
        r"\b(?:d|sr|jk|transparent|level[- ]sensitive)\s+latch(?:es)?\b",
        r"\b(?:implement|design|infer|require|use)\s+(?:a\s+)?"
        r"(?:transparent\s+)?latch(?:es)?\b")
    if latch_required:
        features.append("level_sensitive_storage")
    obligations = [{"requirement_ids": [item["id"]],
                    "observable": item["requirement"], "basis": ["problem"],
                    "scope": "interface" if item["category"] == "interface" else "behavioral"}
                   for item in requirements]
    return {"schema_version": 1, "status": status,
            "sources": {"problem": "present", "interface": "present" if interface.strip() else "absent",
                        "behavioral_evidence": []},
            "design_top": {"name": top, "basis": basis,
                           "source": "interface" if interface.strip() and top else "problem" if top else None},
            "ports": ports, "classification": classification,
            "behavioral_evidence": [], "requirements": requirements,
            "ambiguities": ambiguities, "retrieval_features": features,
            "verification_obligations": obligations}


def design_guidance(problem: dict, catalog: dict, snapshot: dict, limit: int = 2) -> dict:
    features = set(problem.get("retrieval_features", []))
    problem_text = "\n".join(item.get("requirement", "")
                              for item in problem.get("requirements", [])).lower()
    selected = []
    rejected = {"wrong_kind_or_trust": 0, "precondition_mismatch": 0,
                "excluded_or_conflicting": 0, "outside_budget": 0}
    for lesson in catalog.get("lessons", []):
        if lesson.get("kind") != "design_pattern" or lesson.get("trust_state") != "promoted":
            rejected["wrong_kind_or_trust"] += 1
            continue
        required = set(lesson.get("preconditions", []))
        if not required.issubset(features):
            rejected["precondition_mismatch"] += 1
            continue
        avoid_when = [str(item).lower() for item in lesson.get("avoid_when", [])]
        if any(item in features or (item and item in problem_text) for item in avoid_when):
            rejected["excluded_or_conflicting"] += 1
            continue
        if len(selected) >= limit:
            rejected["outside_budget"] += 1
            continue
        selected.append({"guidance_id": f"DG{len(selected) + 1}",
                         "memory_ids": [lesson["id"]],
                         "applies_to_requirement_ids": [
                             item["id"] for item in problem.get("requirements", [])
                             if any(re.search(r"\b" + re.escape(str(term)) + r"\b",
                                              item.get("requirement", ""), re.I)
                                    for term in lesson.get("features", []) if term)],
                         "matched_features": sorted(features & set(lesson.get("features", []))),
                         "applicability": lesson.get("applicability", []),
                         "preconditions": lesson.get("preconditions", []),
                         "design_decision": lesson.get("design_decision", ""),
                         "rationale": lesson.get("rationale", ""),
                         "invariants": lesson.get("invariants", []),
                         "alternatives": lesson.get("alternatives", []),
                         "tradeoffs": lesson.get("tradeoffs", []),
                         "avoid_when": lesson.get("avoid_when", []),
                         "limitations": lesson.get("limitations", []),
                         "verification_scope": lesson.get("verification_scope", []),
                         "selection_basis": ["promoted entry with satisfied preconditions"]})
    return {"schema_version": 1, "status": "matched" if selected else "empty",
            "snapshot": snapshot, "query": {"features": sorted(features),
            "requirement_ids": [item["id"] for item in problem.get("requirements", [])],
            "ambiguity_ids": [item["id"] for item in problem.get("ambiguities", [])]},
            "limits": {"max_items": limit}, "guidance": selected,
            "rejection_summary": rejected, "failure": None}


def static_observation(attempt_id: str, candidate_hash: str, standalone, interface_result) -> dict:
    results = (("source_support", standalone), ("interface", interface_result))
    gates = []
    statuses = []
    for name, result in results:
        if result is None:
            continue
        statuses.append(result.status)
        gates.append({"name": name, "status": result.status,
                      "diagnostic_code": None, "summary": result.summary,
                      "source_ref": attempt_id, "location": None,
                      "requirement_ids": []})
    status = "failed" if "failed" in statuses else "unavailable" if "unavailable" in statuses else "unknown" if "unknown" in statuses else "passed"
    owner = "candidate" if status == "failed" else "tool" if status in ("unknown", "unavailable") else "none"
    retryable = status == "failed" and any(getattr(result, "retryable", False) for _, result in results if result)
    return {"schema_version": 1, "attempt_id": attempt_id,
            "candidate_hash": f"sha256:{candidate_hash}", "status": status,
            "eligible_for_vivado": status == "passed",
            "cause": {"owner": owner, "kind": "static_" + status,
                      "retryable": retryable, "actionable": retryable},
            "gates": gates,
            "scope": {"established": ["source_support", "public_interface"] if status == "passed" else [],
                      "not_established": ["functional_behavior", "vivado_compile", "simulation", "synthesis"]},
            "evidence_refs": []}


def verification_observation(attempt_id: str, candidate_hash: str, result,
                             *, plan_id: str | None = None) -> dict:
    report = result.evidence.get("report") or {}
    diagnostic = result.summary or report.get("error", "")
    # Process metadata remains reliable when tool output is empty or truncated.
    records = report.get("stages", [])
    stopped = any(item.get("timed_out") for item in records)
    cleanup_failed = any(item.get("cleanup_error") for item in records)
    deadline_messages = {"wall clock timeout", "total verification wall clock timeout",
                         "verification deadline exhausted"}
    stopped = stopped or any(text.strip().lower() in deadline_messages
                             for text in (diagnostic, report.get("error", "")))
    if result.status == "passed":
        owner = "none"
    elif stopped:
        owner = "cancellation"
    elif cleanup_failed:
        owner = "environment"
    elif result.status == "unknown" and diagnostic.startswith("Frozen testbench needs review;"):
        owner = "testbench"
    elif result.status == "failed":
        owner = "candidate"
    elif result.status == "unavailable":
        owner = "license" if re.search(
            r"\blicense (?:checkout (?:failed|denied)|expired|missing)\b"
            r"|\bflexnet licensing error\b|\bunable to obtain a license\b"
            r"|\ba valid license was not found\b", diagnostic, re.I) else "environment"
    else:
        owner = "internal"
    actionable = owner == "candidate" and bool(result.retryable)
    diagnostic_codes = sorted(set(re.findall(
        r"\[[A-Za-z][A-Za-z0-9_ ]*\d+-\d+\]", diagnostic)))
    stages = []
    for item in report.get("stages", []):
        outcome = "passed" if item.get("success") else "unavailable" if item.get("timed_out") or item.get("cleanup_error") else "failed"
        stages.append({"name": item.get("name"), "outcome": outcome,
                       "diagnostic_codes": diagnostic_codes if outcome == "failed" else [],
                       "stable_phrases": [],
                       "duration": item.get("duration_seconds", item.get("elapsed_s")),
                       "evidence_refs": [item.get("log")] if item.get("log") else []})
    established = []
    if result.status == "passed":
        established = [name for name in ("compile", "elaborate", "simulate", "synthesize")
                       if any(stage.get("name") == name and stage.get("success") for stage in report.get("stages", []))]
    if plan_id is None:
        plan = {"top": report.get("top"), "part": report.get("part"),
                "stages": [item.get("name") for item in report.get("stages", [])],
                "testbench_origin": result.evidence.get("testbench_origin", "absent")}
        plan_id = "sha256:" + hashlib.sha256(json.dumps(
            plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
    return {"schema_version": 1, "attempt_id": attempt_id,
            "candidate_hash": f"sha256:{candidate_hash}",
            "plan_id": plan_id, "outcome": result.status,
            "cause": {"owner": owner, "kind": f"{owner}_{result.status}",
                      "retryable": actionable, "actionable": actionable},
            "stages": stages,
            "diagnostic": {"summary": diagnostic[:2000], "source_ref": None,
                           "location": None, "requirement_ids": [],
                           "expected": None, "actual": None},
            "scope": {"established": established,
                      "not_established": [item for item in ("functional_behavior", "timing_closure", "bitstream", "hardware")
                                          if item not in established],
                      "testbench_origin": result.evidence.get("testbench_origin", "absent"),
                      "coverage_status": result.evidence.get("coverage", "absent"),
                      "timing_closure": report.get("timing_closure", "not_verified"),
                      "bitstream_ready": bool(report.get("bitstream_ready", False))},
            "artifact_manifest_ref": result.evidence.get("result_file")}


def error_guidance(observation: dict, problem: dict, catalog: dict,
                   snapshot: dict, limit: int = 2) -> dict:
    cause = observation.get("cause", {})
    diagnostic = observation.get("diagnostic", {}).get("summary", "")
    if not diagnostic:
        diagnostic = "\n".join(gate.get("summary", "")
                               for gate in observation.get("gates", [])
                               if gate.get("status") == "failed")
    if cause.get("owner") != "candidate" or not cause.get("actionable"):
        return {"schema_version": 1, "status": "skipped",
                "attempt_id": observation.get("attempt_id"), "observation_ref": None,
                "snapshot": snapshot, "query": {}, "limits": {"max_items": limit},
                "guidance": [], "rejection_summary": {}, "failure": None}
    selected = []
    rejected = {"wrong_kind_or_trust": 0, "diagnostic_mismatch": 0,
                "counterindicated_or_conflicting": 0, "outside_budget": 0}
    for lesson in catalog.get("lessons", []):
        if lesson.get("kind") != "error_lesson" or lesson.get("trust_state") != "promoted":
            rejected["wrong_kind_or_trust"] += 1
            continue
        phrases = [*lesson.get("diagnostic_codes", []), *lesson.get("stable_phrases", [])]
        matched = [phrase for phrase in phrases if len(phrase) >= 8 and phrase.lower() in diagnostic.lower()]
        if not matched:
            rejected["diagnostic_mismatch"] += 1
            continue
        counterindications = [str(item).lower()
                              for item in lesson.get("counterindications", [])]
        features = {str(item).lower() for item in problem.get("retrieval_features", [])}
        if any(item in features or (item and item in diagnostic.lower())
               for item in counterindications):
            rejected["counterindicated_or_conflicting"] += 1
            continue
        if len(selected) >= limit:
            rejected["outside_budget"] += 1
            continue
        selected.append({"guidance_id": f"EG{len(selected) + 1}",
                         "memory_ids": [lesson["id"]], "match_basis": matched,
                         "supported_cause": lesson.get("cause", ""),
                         "corrective_actions": lesson.get("actions", []),
                         "applicability": lesson.get("applicability", []),
                         "counterindications": lesson.get("counterindications", []),
                         "preserve_requirement_ids": [item["id"] for item in problem.get("requirements", [])],
                         "limitations": lesson.get("limitations", []),
                         "verification_scope": lesson.get("verification_scope", [])})
    return {"schema_version": 1, "status": "matched" if selected else "empty",
            "attempt_id": observation.get("attempt_id"), "observation_ref": None,
            "snapshot": snapshot,
            "query": {"stage": next((item.get("name") for item in observation.get("stages", [])
                                       if item.get("outcome") == "failed"), "static"),
                      "diagnostic_codes": sorted({code for item in observation.get("stages", [])
                                                   if item.get("outcome") == "failed"
                                                   for code in item.get("diagnostic_codes", [])}),
                      "stable_phrases": [diagnostic[:200]],
                      "features": problem.get("retrieval_features", []),
                      "requirement_ids": [item["id"] for item in problem.get("requirements", [])]},
            "limits": {"max_items": limit}, "guidance": selected,
            "rejection_summary": rejected, "failure": None}


def extract_experience(problem: dict, attempts: list[dict], observations: dict[int, dict],
                       selected_number: int | None, selected_verified: bool,
                       retrieved_memory_ids: list[str]) -> list[dict]:
    """Extract one narrow sanitized repair lesson only from a complete evidence chain."""
    if not selected_number or not selected_verified:
        return []
    child = attempts[selected_number - 1]
    parent_id = child.get("parent_attempt_id")
    repair = child.get("repair") or {}
    if not parent_id or not re.fullmatch(r"attempt_\d{3}", parent_id):
        return []
    parent_number = int(parent_id.rsplit("_", 1)[1])
    if parent_number < 1 or parent_number > len(attempts):
        return []
    parent = attempts[parent_number - 1]
    failure = observations.get(parent_number, {})
    success = observations.get(selected_number, {})
    if (failure.get("outcome") != "failed"
            or failure.get("cause", {}).get("owner") != "candidate"
            or not failure.get("cause", {}).get("actionable")
            or success.get("outcome") != "passed"
            or not failure.get("archive_ref") or not success.get("archive_ref")):
        return []
    change_summary = repair.get("change_summary", "")
    changed_lines = [line for line in change_summary.splitlines()
                     if line.startswith(("+", "-")) and not line.startswith(("+++", "---"))]
    if not changed_lines or len(changed_lines) > 20 or repair.get("change_summary_truncated"):
        return []
    codes = sorted({code for stage in failure.get("stages", [])
                    for code in stage.get("diagnostic_codes", [])})
    if not codes:
        return []
    failed_stage = next((stage.get("name") for stage in failure.get("stages", [])
                         if stage.get("outcome") == "failed"), "verification")
    identity = hashlib.sha256((parent["candidate_hash"] + child["candidate_hash"]
                               + "|".join(codes)).encode()).hexdigest()[:16]
    return [{
        "candidate_id": "exp_" + identity,
        "kind": "error_lesson", "trust_state": "candidate",
        "claim": (f"A candidate-owned {failed_stage} rejection with diagnostic code "
                  f"{', '.join(codes)} was followed by a focused RTL change and a fresh "
                  "pass of the configured verification plan."),
        "applicability": sorted(set(problem.get("retrieval_features", []))),
        "preconditions": ["same stable diagnostic code", "candidate-owned failure",
                          "focused RTL-only change"],
        "invariants_or_actions": ["Preserve the public interface and unaffected requirements",
                                  "Use the retained diagnostic location to bound the source change",
                                  "Rerun the complete configured verification plan"],
        "counterindications_or_avoid_when": [
            "failure is owned by the testbench, tool, environment, license or cancellation",
            "repair changes checks or the public interface"],
        "limitations": ["Candidate wording is not promoted knowledge",
                        "Evidence supports only the recorded verification scope"],
        "evidence": {
            "source_hashes": ["sha256:" + parent["candidate_hash"],
                              "sha256:" + child["candidate_hash"]],
            "attempt_ids": [parent["attempt_id"], child["attempt_id"]],
            "observation_refs": [failure.get("archive_ref"), success.get("archive_ref")],
            "verification_scope": success.get("scope", {}).get("established", []),
        },
        "retrieved_memory_ids": list(dict.fromkeys(retrieved_memory_ids)),
    }]
