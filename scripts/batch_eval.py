#!/usr/bin/env python3
"""Batch evaluation scheduler and statistics reporter for Fodex task sets.

Standard library only. This script never imports or modifies agent/, adapter/,
skill/ or baseline.py: it launches the given runner (run.sh / run_baseline.sh)
in isolated per-task output directories, collects artifacts and renders
Markdown / JSON reports. Each agent child writes its completed run-local
candidates to the versioned review directory; after the batch finishes this
script re-imports the batch as an idempotent completeness check. Callers may
explicitly select a different persistent review root.

Honesty rules (enforced by tests/unit/test_batch_eval.py):
- an existing task directory is never deleted or reused silently;
- unknown token usage stays null instead of being reported as zero;
- official_level is trusted only when the declared solution hash matches the
  bytes actually produced, and score hints stay null without complete evidence.

Example:
    export LLM_BASE_URL=... MODEL_NAME=... AMD_API_KEY=...
    python3 -B scripts/batch_eval.py --tasks-dir /tmp/rtlagent2026/tasks
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from pathlib import Path

if not __package__:
    repository = str(Path(__file__).resolve().parents[1])
    environment = dict(os.environ)
    inherited = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        repository + (os.pathsep + inherited if inherited else ""))
    os.execve(sys.executable, [
        sys.executable, "-B", "-m", "scripts.batch_eval", *sys.argv[1:]
    ], environment)

if __package__:
    from scripts.artifact_io import atomic_write_text
    from agent.run.experience_review import (CandidateStoreError, DEFAULT_REVIEW_ROOT,
                                             collect_batch_candidates)
else:  # Keep the documented ``python scripts/batch_eval.py`` entry point.
    from artifact_io import atomic_write_text
    from agent.run.experience_review import (CandidateStoreError, DEFAULT_REVIEW_ROOT,
                                             collect_batch_candidates)

LEVEL_COEFFICIENT = {"L0": 0.0, "L1": 0.2, "L2": 0.7, "L3": 1.0}
CAPABILITY_WEIGHT = 30.0
USAGE_STATUSES_INCOMPLETE = {"CANCELLED", "TIMEOUT", "ERROR", "UNCONFIRMED"}
TOKEN_ESTIMATOR = "utf8_bytes_plus_128_per_rendered_message"
TOKEN_ENVELOPE_ALLOWANCE_PER_MESSAGE = 128


def discover_tasks(tasks_dir: Path, pattern: str | None, max_tasks: int | None) -> list[Path]:
    if not tasks_dir.is_dir():
        raise SystemExit(f"tasks dir not found: {tasks_dir}")
    regex = re.compile(pattern) if pattern else None
    tasks = []
    for entry in sorted(p for p in tasks_dir.iterdir() if p.is_dir()):
        if not (entry / "prompt.txt").is_file():
            continue
        if regex and not regex.search(entry.name):
            continue
        tasks.append(entry)
    if max_tasks is not None:
        tasks = tasks[:max_tasks]
    if not tasks:
        raise SystemExit("no matching task directories with prompt.txt")
    return tasks


def fresh_dir(path: Path) -> Path:
    """Refuse to touch an existing directory; batch evidence is never deleted."""
    if path.exists():
        raise FileExistsError(f"refusing to reuse or delete existing dir: {path}")
    path.mkdir(parents=True)
    return path


def tail_lines(path: Path, count: int, *, max_bytes: int = 32_768) -> tuple[list[str], bool]:
    """Read a bounded suffix of a potentially large runner log."""
    if count <= 0 or max_bytes <= 0:
        raise ValueError("count and max_bytes must be positive")
    with path.open("rb") as stream:
        stream.seek(0, os.SEEK_END)
        size = stream.tell()
        start = max(0, size - max_bytes)
        stream.seek(start)
        data = stream.read()
    return data.decode("utf-8", errors="replace").strip().splitlines()[-count:], start > 0


def run_runner(runner: Path, task_dir: Path, out_dir: Path, log_path: Path,
               timeout: float, environment: dict[str, str] | None = None
               ) -> tuple[int | None, bool]:
    """Run one solve in its own process group; returns (exit_code, timed_out)."""
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [str(runner), str(task_dir), str(out_dir)],
            stdout=log, stderr=subprocess.STDOUT,
            env=environment,
            start_new_session=True)
        try:
            process.communicate(timeout=timeout)
            return process.returncode, False
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
            return process.returncode, True


def _text_lines(path: Path):
    with path.open(encoding="utf-8", errors="replace") as stream:
        yield from stream


def parse_trace(trace_path: Path) -> dict:
    """Extract real LLM usage; unfinished or usage-less calls stay visibly unknown."""
    calls, cancellations, malformed, started = [], 0, 0, 0
    runtime_configuration = None
    for line in _text_lines(trace_path):
        line = line.strip()
        if not line:
            continue
        try:
            event = json.loads(line)
        except ValueError:
            malformed += 1
            continue
        if not isinstance(event, dict):
            malformed += 1
            continue
        tool = event.get("tool")
        name = event.get("event")
        if tool == "agent" and name == "started":
            runtime_configuration = {
                key: event.get(key) for key in (
                    "model", "limits", "skills_enabled", "selftest_mode",
                    "allow_unverified", "verifier_identity", "workflow_skill")
                if key in event
            }
        elif tool == "llm" and name in ("started", "request"):
            started += 1
        elif tool == "llm" and name in (None, "result"):
            calls.append({
                "round": event.get("round"),
                "tokens_in": event.get("tokens_in"),
                "tokens_out": event.get("tokens_out"),
                "cached_tokens_in": event.get("cached_tokens_in"),
                "cache_write_tokens_in": event.get("cache_write_tokens_in"),
                "reasoning_tokens": event.get("reasoning_tokens"),
                "model": event.get("model"),
                "stage": event.get("stage"),
                "llm_elapsed_s": event.get("elapsed_s", event.get("sec")),
                "finish_reason": event.get("finish_reason", event.get("finish")),
                "context_manifest": (event.get("context_manifest")
                                     if isinstance(event.get("context_manifest"), dict)
                                     else None),
            })
        elif tool == "extract_rtl" and name == "result":
            for call in reversed(calls):
                if (call.get("round") == event.get("round")
                        and "candidate_response" not in call):
                    call["candidate_response"] = {
                        "repair": event.get("repair"),
                        "format": event.get("response_format"),
                        "response_chars": event.get("response_chars"),
                        "candidate_chars": event.get("candidate_chars"),
                        "patch_hunks": event.get("patch_hunks"),
                        "accepted": event.get("rc") == 0,
                    }
                    break
        elif tool == "agent" and name == "cancelled":
            cancellations += 1
    return {"llm_calls": calls, "cancellations": cancellations,
            "llm_unfinished": max(started - len(calls), 0), "malformed_lines": malformed,
            "runtime_configuration": runtime_configuration}


def classify(exit_code: int | None, timed_out: bool, result: dict, solution: dict) -> str:
    """A nonzero or missing exit code is never hidden by stop_reason or output."""
    if timed_out:
        return "TIMEOUT"
    if exit_code not in (0, None):
        return "ERROR"
    if result.get("runner_error"):
        return "ERROR"
    if exit_code is None:
        return "UNCONFIRMED"
    if result.get("cleanup_error"):
        return "ERROR"
    if result.get("stop_reason") == "cancelled" or result.get("cancellations"):
        return "CANCELLED"
    return "GENERATED" if solution.get("solution_nonempty") else "EMPTY"


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def execution_evidence(task_id: str, work: Path) -> tuple[dict, str | None]:
    execution = _read_json(work / task_id / "execution.json")
    if isinstance(execution, dict):
        return execution, "execution.json"
    summary = _read_json(work / "summary.json")
    if isinstance(summary, dict):
        for record in summary.get("tasks", []):
            if isinstance(record, dict) and record.get("task_id") == task_id:
                evidence = {key: record.get(key) for key in
                            ("wall_s", "runner_exit_code", "timed_out", "cleanup_error")}
                return evidence, "legacy_summary"
    return {}, None


def collect_task(task_path: Path, work: Path) -> dict:
    """Rebuild one task record from persisted evidence only (re-runnable)."""
    task_id = task_path.name
    record: dict = {"task_id": task_id, "task_dir": str(task_path)}
    evidence, source = execution_evidence(task_id, work)
    record["wall_s"] = evidence.get("wall_s")
    record["runner_exit_code"] = evidence.get("runner_exit_code")
    record["timed_out"] = bool(evidence.get("timed_out"))
    if evidence.get("cleanup_error"):
        record["cleanup_error"] = evidence["cleanup_error"]
    if evidence.get("runner_error"):
        record["runner_error"] = evidence["runner_error"]
    if source:
        record["execution_source"] = source

    out_dir = work / task_id / "out"
    solution_path = out_dir / "solution.v"
    if solution_path.is_file():
        raw = solution_path.read_bytes()
        record["solution_bytes"] = len(raw)
        record["solution_nonempty"] = bool(raw.strip())
        record["solution_sha256"] = hashlib.sha256(raw).hexdigest()
    else:
        record["solution_bytes"] = None
        record["solution_nonempty"] = False
        record["solution_sha256"] = None

    result_path = out_dir / "solve-result.json"
    broken_result = False
    if result_path.is_file():
        raw = _read_json(result_path)
        if not isinstance(raw, dict):
            broken_result = True
            record["solve_result_error"] = "unparseable solve-result.json"
        else:
            record["stop_reason"] = raw.get("stop_reason")
            record["agent_elapsed_s"] = raw.get("elapsed_s")
            record["verification"] = raw.get("verification")
            declared = raw.get("solution_sha256")
            # An official level is trusted only when the hash matches actual bytes.
            if raw.get("official_level") is not None and declared == record["solution_sha256"]:
                record["official_level"] = raw["official_level"]
            else:
                record["official_level"] = raw.get("official_level") if declared == record["solution_sha256"] else None
                if raw.get("official_level") is not None and declared != record["solution_sha256"]:
                    record["official_level_mismatch"] = True
            if record["stop_reason"] is None:
                record["stop_reason"] = raw.get("stop_reason")

    trace_path = out_dir / "trace.jsonl"
    if trace_path.is_file():
        record.update(parse_trace(trace_path))

    if broken_result:
        record["status"] = "ERROR"
    else:
        record["status"] = classify(record["runner_exit_code"], record["timed_out"], record, record)
    return record


def evaluate_task(task_dir: Path, work: Path, runner: Path, timeout: float,
                  environment: dict[str, str] | None = None) -> dict:
    """Run one task; a launch failure is recorded, never aborts the batch."""
    task_work = work / task_dir.name
    if (task_work / "execution.json").is_file() or (task_work / "out").exists():
        raise FileExistsError(f"refusing to reuse or delete existing dir: {task_work}")
    fresh_dir(task_work)
    out_dir = task_work / "out"
    out_dir.mkdir()
    started_at = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    wall_started = time.monotonic()
    evidence: dict = {"task_id": task_dir.name, "task_dir": str(task_dir),
                      "runner": str(runner), "started_at": started_at}
    try:
        exit_code, timed_out = run_runner(
            runner, task_dir, out_dir, task_work / "runner.log", timeout, environment)
        evidence.update({"runner_exit_code": exit_code, "timed_out": timed_out})
    except Exception as exc:
        evidence.update({"runner_exit_code": None, "timed_out": False,
                         "runner_error": type(exc).__name__})
    evidence["wall_s"] = round(time.monotonic() - wall_started, 2)
    atomic_write_text(task_work / "execution.json", json.dumps(evidence, ensure_ascii=False))
    return collect_task(task_dir, work)


def _validated_context(manifest) -> tuple[
        int, int, dict[str, int], int | None, dict | None] | None:
    """Return totals from a complete, internally consistent context manifest."""
    if (not isinstance(manifest, dict) or manifest.get("schema_version") != 1
            or manifest.get("measurement") != "exact_rendered_message_content"):
        return None
    total_chars = manifest.get("total_chars")
    total_utf8_bytes = manifest.get("total_utf8_bytes")
    estimated_input_tokens = manifest.get("estimated_input_tokens")
    records = manifest.get("sections")
    if (not isinstance(total_chars, int) or isinstance(total_chars, bool)
            or total_chars < 0
            or not isinstance(total_utf8_bytes, int)
            or isinstance(total_utf8_bytes, bool) or total_utf8_bytes < 0
            or (estimated_input_tokens is not None
                and (not isinstance(estimated_input_tokens, int)
                     or isinstance(estimated_input_tokens, bool)
                     or estimated_input_tokens < total_utf8_bytes))
            or not isinstance(records, list)):
        return None
    measured_sections: dict[str, int] = {}
    measured_utf8_bytes = 0
    measured_roles: set[str] = set()
    for record in records:
        if not isinstance(record, dict):
            return None
        section_name = record.get("name")
        chars = record.get("chars")
        utf8_bytes = record.get("utf8_bytes")
        role = record.get("role")
        if (not isinstance(section_name, str) or not section_name
                or not isinstance(chars, int) or isinstance(chars, bool) or chars < 0
                or not isinstance(utf8_bytes, int) or isinstance(utf8_bytes, bool)
                or utf8_bytes < chars or section_name in measured_sections):
            return None
        if estimated_input_tokens is not None:
            if role not in ("system", "user"):
                return None
            measured_roles.add(role)
        measured_sections[section_name] = chars
        measured_utf8_bytes += utf8_bytes
    if (sum(measured_sections.values()) != total_chars
            or measured_utf8_bytes != total_utf8_bytes):
        return None
    if (estimated_input_tokens is not None
            and (manifest.get("token_estimator") != TOKEN_ESTIMATOR
                 or estimated_input_tokens != total_utf8_bytes
                 + TOKEN_ENVELOPE_ALLOWANCE_PER_MESSAGE * len(measured_roles))):
        return None
    prefix = manifest.get("reusable_prefix")
    if prefix is not None:
        if not isinstance(prefix, dict):
            return None
        section_count = prefix.get("section_count")
        section_names = prefix.get("section_names")
        message_count = prefix.get("message_count")
        chars = prefix.get("chars")
        utf8_bytes = prefix.get("utf8_bytes")
        estimated_tokens = prefix.get("estimated_input_tokens")
        digest = prefix.get("sha256")
        if (not isinstance(section_count, int) or isinstance(section_count, bool)
                or not 1 <= section_count <= len(records)
                or section_names != [item.get("name") for item in records[:section_count]]
                or not isinstance(message_count, int) or isinstance(message_count, bool)
                or message_count < 1
                or not isinstance(chars, int) or isinstance(chars, bool)
                or chars != sum(item.get("chars") for item in records[:section_count])
                or not isinstance(utf8_bytes, int) or isinstance(utf8_bytes, bool)
                or utf8_bytes != sum(
                    item.get("utf8_bytes") for item in records[:section_count])
                or not isinstance(estimated_tokens, int)
                or isinstance(estimated_tokens, bool)
                or estimated_tokens != utf8_bytes
                + TOKEN_ENVELOPE_ALLOWANCE_PER_MESSAGE * message_count
                or not isinstance(digest, str)
                or re.fullmatch(r"sha256:[0-9a-f]{64}", digest) is None):
            return None
        prefix_roles = {item.get("role") for item in records[:section_count]}
        if None in prefix_roles or message_count != len(prefix_roles):
            return None
    return (total_chars, total_utf8_bytes, measured_sections,
            estimated_input_tokens, prefix)


def _context_totals(calls: list[dict], unfinished: int) -> dict:
    """Aggregate only internally consistent prompt manifests."""
    known_chars = 0
    known_utf8_bytes = 0
    known_estimated_input_tokens = 0
    sections: dict[str, int] = {}
    valid = 0
    estimates = 0
    reported_input_exceeds_estimate = 0
    known_reusable_prefix_estimated_tokens = 0
    reusable_prefix_calls = 0
    repeated_prefix_calls = 0
    repeated_prefix_estimated_tokens = 0
    seen_prefixes: set[tuple[str | None, str]] = set()
    for call in calls:
        measured = _validated_context(call.get("context_manifest"))
        if measured is None:
            continue
        (total_chars, total_utf8_bytes, measured_sections,
         estimated_input_tokens, prefix) = measured
        valid += 1
        known_chars += total_chars
        known_utf8_bytes += total_utf8_bytes
        if estimated_input_tokens is not None:
            estimates += 1
            known_estimated_input_tokens += estimated_input_tokens
            reported_tokens_in = call.get("tokens_in")
            if (isinstance(reported_tokens_in, int)
                    and not isinstance(reported_tokens_in, bool)
                    and reported_tokens_in > estimated_input_tokens):
                reported_input_exceeds_estimate += 1
        for section_name, chars in measured_sections.items():
            sections[section_name] = sections.get(section_name, 0) + chars
        if prefix is not None:
            reusable_prefix_calls += 1
            prefix_estimate = prefix["estimated_input_tokens"]
            known_reusable_prefix_estimated_tokens += prefix_estimate
            model = call.get("model")
            if isinstance(model, str) and model:
                identity = (model, prefix["sha256"])
                if identity in seen_prefixes:
                    repeated_prefix_calls += 1
                    repeated_prefix_estimated_tokens += prefix_estimate
                else:
                    seen_prefixes.add(identity)
    missing = len(calls) - valid + unfinished
    estimate_missing = len(calls) - estimates + unfinished
    return {
        "context_chars": None if missing else known_chars,
        "context_utf8_bytes": None if missing else known_utf8_bytes,
        "known_context_chars": known_chars,
        "known_context_utf8_bytes": known_utf8_bytes,
        "context_measurement_missing_calls": missing,
        "estimated_input_tokens": (
            None if estimate_missing else known_estimated_input_tokens),
        "known_estimated_input_tokens": known_estimated_input_tokens,
        "estimated_input_missing_calls": estimate_missing,
        "reported_input_exceeds_estimate_calls": reported_input_exceeds_estimate,
        "reusable_prefix_calls": reusable_prefix_calls,
        "reusable_prefix_missing_calls": len(calls) - reusable_prefix_calls + unfinished,
        "known_reusable_prefix_estimated_tokens": (
            known_reusable_prefix_estimated_tokens),
        "structurally_repeated_prefix_calls": repeated_prefix_calls,
        "structurally_repeated_prefix_estimated_tokens": (
            repeated_prefix_estimated_tokens),
        "context_section_chars": dict(sorted(
            sections.items(), key=lambda item: (-item[1], item[0]))),
    }


def aggregate(records: list[dict], meta: dict) -> dict:
    calls = [call for record in records for call in record.get("llm_calls", [])]
    known_in = sum(call.get("tokens_in") or 0 for call in calls if call.get("tokens_in") is not None)
    known_out = sum(call.get("tokens_out") or 0 for call in calls if call.get("tokens_out") is not None)
    known_reasoning = sum(call.get("reasoning_tokens") or 0 for call in calls
                          if call.get("reasoning_tokens") is not None)
    usage_missing = sum(1 for call in calls if call.get("tokens_out") is None
                        or call.get("tokens_in") is None)
    unfinished = sum(record.get("llm_unfinished") or 0 for record in records)
    cancellations = sum(record.get("cancellations") or 0 for record in records)
    usage_incomplete = (usage_missing > 0 or unfinished > 0
                        or any(record.get("status") in USAGE_STATUSES_INCOMPLETE for record in records))
    tokens_in = None if usage_incomplete else known_in
    tokens_out = None if usage_incomplete else known_out
    def valid_usage_count(value):
        return isinstance(value, int) and not isinstance(value, bool) and value >= 0

    cached_missing = sum(
        1 for call in calls if not valid_usage_count(call.get("cached_tokens_in")))
    cache_write_missing = sum(
        1 for call in calls
        if not valid_usage_count(call.get("cache_write_tokens_in")))
    known_cached = sum(call["cached_tokens_in"] for call in calls
                       if valid_usage_count(call.get("cached_tokens_in")))
    known_cache_write = sum(call["cache_write_tokens_in"] for call in calls
                            if valid_usage_count(call.get("cache_write_tokens_in")))
    cache_measurement_incomplete = (
        cached_missing > 0 or unfinished > 0
        or any(record.get("status") in USAGE_STATUSES_INCOMPLETE for record in records))
    cache_write_measurement_incomplete = (
        cache_write_missing > 0 or unfinished > 0
        or any(record.get("status") in USAGE_STATUSES_INCOMPLETE for record in records))
    cached_tokens_in = None if cache_measurement_incomplete else known_cached
    cache_write_tokens_in = (
        None if cache_write_measurement_incomplete else known_cache_write)
    cache_hit_rate = (round(cached_tokens_in / tokens_in, 4)
                      if cached_tokens_in is not None and tokens_in else None)
    elapsed = [record.get("wall_s") or 0 for record in records]
    slowest_index = max(range(len(elapsed)), key=lambda i: elapsed[i]) if elapsed else None
    stop_reasons: dict[str, int] = {}
    for record in records:
        reason = record.get("stop_reason") or f"status_{str(record.get('status', '')).lower()}"
        stop_reasons[reason] = stop_reasons.get(reason, 0) + 1

    levels = {record["task_id"]: record.get("official_level") for record in records}
    # 有明确等级才取对应分值；有题目缺少等级时，下面会把总评分标为不完整。
    coefficients = [LEVEL_COEFFICIENT[level] for level in levels.values()
                    if isinstance(level, str) and level in LEVEL_COEFFICIENT]
    score_complete = (coefficients and len(coefficients) == len(records) and not usage_incomplete
                      and all(record.get("status") == "GENERATED" for record in records))
    capability = round(CAPABILITY_WEIGHT * sum(coefficients) / len(coefficients), 2) if score_complete else None
    context = _context_totals(calls, unfinished)
    repair_responses = [
        call["candidate_response"] for call in calls
        if isinstance(call.get("candidate_response"), dict)
        and call["candidate_response"].get("repair") is True
    ]
    patch_responses = [item for item in repair_responses
                       if item.get("accepted") and item.get("format") == "unified_diff"]
    patch_response_chars = sum(
        item["response_chars"] for item in patch_responses
        if isinstance(item.get("response_chars"), int)
        and not isinstance(item.get("response_chars"), bool))
    patch_candidate_chars = sum(
        item["candidate_chars"] for item in patch_responses
        if isinstance(item.get("candidate_chars"), int)
        and not isinstance(item.get("candidate_chars"), bool))

    totals = {
        "tasks": len(records),
        "generated": sum(record.get("status") == "GENERATED" for record in records),
        "empty": sum(record.get("status") == "EMPTY" for record in records),
        "cancelled": sum(record.get("status") == "CANCELLED" for record in records),
        "timeout": sum(record.get("status") == "TIMEOUT" for record in records),
        "error": sum(record.get("status") == "ERROR" for record in records),
        "unconfirmed": sum(record.get("status") == "UNCONFIRMED" for record in records),
        "wall_s_total": round(sum(elapsed), 2) if records else None,
        "wall_s_mean": round(sum(elapsed) / len(elapsed), 2) if records else None,
        "wall_s_max": round(max(elapsed), 2) if elapsed else None,
        "slowest_task": records[slowest_index]["task_id"] if slowest_index is not None else None,
        "llm_calls": len(calls),
        "llm_unfinished": unfinished,
        "cancellations": cancellations,
        "tokens_in": tokens_in,
        "tokens_out": tokens_out,
        "tokens_reasoning": None if usage_incomplete else known_reasoning,
        "known_tokens_in": known_in,
        "known_tokens_out": known_out,
        "usage_missing_calls": usage_missing,
        "cached_tokens_in": cached_tokens_in,
        "cache_write_tokens_in": cache_write_tokens_in,
        "known_cached_tokens_in": known_cached,
        "known_cache_write_tokens_in": known_cache_write,
        "cache_usage_missing_calls": cached_missing + unfinished,
        "cache_write_usage_missing_calls": cache_write_missing + unfinished,
        "cache_hit_rate": cache_hit_rate,
        "repair_response_calls": len(repair_responses),
        "patch_repair_calls": len(patch_responses),
        "full_rtl_repair_calls": sum(
            bool(item.get("accepted") and item.get("format") == "full_rtl")
            for item in repair_responses),
        "invalid_repair_response_calls": sum(
            item.get("accepted") is False for item in repair_responses),
        "patch_response_chars": patch_response_chars,
        "patch_reconstructed_candidate_chars": patch_candidate_chars,
        "patch_reconstructed_chars_avoided": sum(
            max(item["candidate_chars"] - item["response_chars"], 0)
            for item in patch_responses
            if isinstance(item.get("candidate_chars"), int)
            and not isinstance(item.get("candidate_chars"), bool)
            and isinstance(item.get("response_chars"), int)
            and not isinstance(item.get("response_chars"), bool)),
        **context,
        "stop_reasons": stop_reasons,
    }
    return {
        **meta,
        "totals": totals,
        "score_hint": {
            "levels": levels,
            "coefficient_mean": (round(sum(coefficients) / len(coefficients), 4)
                                 if score_complete else None),
            "capability_points": capability,
            "note": "hint only; official grading requires the contest judge (L1=0.2, L2=0.7, L3=1.0)",
        },
        "tasks": records,
    }


def fmt(value, suffix=""):
    return "-" if value is None else (f"{value}{suffix}" if not isinstance(value, float)
                                      else f"{round(value, 3)}{suffix}")


def _call_tokens(record: dict, key: str):
    values = [call.get(key) for call in record.get("llm_calls", [])]
    if any(value is None for value in values):
        return None
    return sum(values or [0])


def _call_context_chars(record: dict):
    values = []
    for call in record.get("llm_calls", []):
        measured = _validated_context(call.get("context_manifest"))
        values.append(measured[0] if measured is not None else None)
    if any(value is None for value in values):
        return None
    return sum(values or [0])


def _call_estimated_input_tokens(record: dict):
    values = []
    for call in record.get("llm_calls", []):
        measured = _validated_context(call.get("context_manifest"))
        values.append(measured[3] if measured is not None else None)
    if any(value is None for value in values):
        return None
    return sum(values or [0])


def render_markdown(summary: dict) -> str:
    totals = summary["totals"]
    def token_display(key):
        return fmt(totals.get(key))
    lines = [
        "# Fodex Batch Evaluation Report",
        "",
        f"- Generated: {summary['generated_at']}",
        f"- Runner: `{summary['runner']}`",
        f"- Tasks dir: `{summary['tasks_dir']}`  Filter: `{fmt(summary.get('filter'))}`",
        f"- Model: `{fmt(summary.get('model'))}`  Selftest: `{fmt(summary.get('selftest'))}`",
        "",
        "## Overview",
        "",
        "| metric | value |",
        "| --- | --- |",
        f"| tasks / generated (non-empty solution) | {totals['tasks']} / {totals['generated']} |",
        f"| empty / cancelled / timeout / error / unconfirmed | {totals['empty']} / {totals['cancelled']} / {totals['timeout']} / {totals['error']} / {totals['unconfirmed']} |",
        f"| wall total / mean / max (s) | {fmt(totals['wall_s_total'])} / {fmt(totals['wall_s_mean'])} / {fmt(totals['wall_s_max'])} ({fmt(totals['slowest_task'])}) |",
        f"| tokens in / out (null = usage incomplete) | {token_display('tokens_in')} / {token_display('tokens_out')} |",
        f"| known-only tokens out / missing-usage calls / unfinished calls | {totals['known_tokens_out']} / {totals['usage_missing_calls']} / {totals['llm_unfinished']} |",
        f"| cached / cache-write input tokens (null = provider omitted) | {fmt(totals['cached_tokens_in'])} / {fmt(totals['cache_write_tokens_in'])} |",
        f"| known cached input / cache-hit rate | {totals['known_cached_tokens_in']} / {fmt(totals['cache_hit_rate'])} |",
        f"| repair responses: patch / full / invalid | {totals['patch_repair_calls']} / {totals['full_rtl_repair_calls']} / {totals['invalid_repair_response_calls']} |",
        f"| accepted patch response / reconstructed chars / avoided | {totals['patch_response_chars']} / {totals['patch_reconstructed_candidate_chars']} / {totals['patch_reconstructed_chars_avoided']} |",
        f"| rendered context chars / UTF-8 bytes (null = measurement incomplete) | {fmt(totals['context_chars'])} / {fmt(totals['context_utf8_bytes'])} |",
        f"| known-only context chars / missing-context calls | {totals['known_context_chars']} / {totals['context_measurement_missing_calls']} |",
        f"| conservative estimated input tokens / missing estimates | {fmt(totals['estimated_input_tokens'])} / {totals['estimated_input_missing_calls']} |",
        f"| known estimated input tokens / reported input above estimate | {totals['known_estimated_input_tokens']} / {totals['reported_input_exceeds_estimate_calls']} |",
        f"| reusable / structurally repeated prefix calls | {totals['reusable_prefix_calls']} / {totals['structurally_repeated_prefix_calls']} |",
        f"| structurally repeated prefix estimated tokens | {totals['structurally_repeated_prefix_estimated_tokens']} |",
        f"| llm calls | {totals['llm_calls']} |",
        f"| stop reasons | {json.dumps(totals['stop_reasons'], ensure_ascii=False)} |",
        "",
        "> Generated means a non-empty solution was produced. It is not an",
        "> official grade: L1/L2/L3 come only from the contest judge, and the",
        "> capability hint stays null until every task has a trustworthy level.",
        "",
        "## Context sections",
        "",
        "| section | rendered chars |",
        "| --- | ---: |",
        *([f"| {name} | {chars} |" for name, chars in
           totals.get("context_section_chars", {}).items()]
          or ["| - | no valid context manifests |"]),
        "",
        "## Per-task results",
        "",
        "| task | status | wall s | stop reason | context chars / est. input | tokens in/out | reasoning | solution B | sha256 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for record in summary["tasks"]:
        sha = str(record.get("solution_sha256") or "")[:12] or "-"
        lines.append(
            f"| {record['task_id']} | {fmt(record.get('status'))} | {fmt(record.get('wall_s'))} | "
            f"{fmt(record.get('stop_reason'))} | {fmt(_call_context_chars(record))} / "
            f"{fmt(_call_estimated_input_tokens(record))} | "
            f"{_call_tokens(record, 'tokens_in')}/{_call_tokens(record, 'tokens_out')} | "
            f"{fmt(record.get('reasoning_tokens'), '') if record.get('reasoning_tokens') is not None else 'n/a'} | "
            f"{fmt(record.get('solution_bytes'))} | {sha} |")
    lines += ["", "## Per-task details", ""]
    for record in summary["tasks"]:
        lines += [
            f"<details><summary><code>{record['task_id']}</code> — {fmt(record.get('status'))}</summary>",
            "",
            "```json",
            json.dumps({k: v for k, v in record.items() if k != "llm_calls"},
                       ensure_ascii=False, indent=2),
            "```",
            "",
            "| llm call | round | stage / response | context chars | est. input | tokens in | cached/write | tokens out | reasoning | llm s | finish |",
            "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for index, call in enumerate(record.get("llm_calls", []), 1):
            lines.append(
                f"| {index} | {fmt(call.get('round'))} | "
                f"{fmt(call.get('stage'))} / {fmt((call.get('candidate_response') or {}).get('format'))} | "
                f"{fmt((call.get('context_manifest') or {}).get('total_chars'))} | "
                f"{fmt((call.get('context_manifest') or {}).get('estimated_input_tokens'))} | "
                f"{fmt(call.get('tokens_in'))} | "
                f"{fmt(call.get('cached_tokens_in'))}/{fmt(call.get('cache_write_tokens_in'))} | "
                f"{fmt(call.get('tokens_out'))} | {fmt(call.get('reasoning_tokens'), '') or 'n/a'} | "
                f"{fmt(call.get('llm_elapsed_s'))} | {fmt(call.get('finish_reason'))} |")
        if not record.get("llm_calls"):
            lines.append("| - | - | - | - | - | - | - | - | - | - | no usage-bearing llm result |")
        log_path = Path(summary["output_dir"]) / record["task_id"] / "runner.log"
        if log_path.is_file():
            tail, truncated = tail_lines(log_path, 5)
            if truncated:
                tail.insert(0, "[earlier log content omitted]")
            lines += ["", "runner.log tail:", "```", *(tail or ["(empty)"]), "```"]
        lines += ["", "</details>", ""]
    collection = summary.get("experience_candidate_collection")
    if collection is not None:
        counts = collection.get("counts", {}) if isinstance(collection, dict) else {}
        lines += [
            "## Experience candidate collection",
            "",
            f"- Status: `{fmt(collection.get('status'))}`",
            f"- Catalog: `{fmt(collection.get('candidate_catalog_ref'))}`",
            f"- Discovered / added candidates: "
            f"{fmt(counts.get('candidates_discovered'))} / {fmt(counts.get('candidates_added'))}",
            f"- Catalog design / error candidates: "
            f"{fmt(counts.get('design_pattern'))} / {fmt(counts.get('error_lesson'))}",
            "",
            "Candidate collection does not review or promote any entry.",
            "",
        ]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--tasks-dir", type=Path, default=None)
    parser.add_argument("--runner", type=Path, default=Path("./run.sh"))
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--filter", default=None, help="regex on task directory name")
    parser.add_argument("--max-tasks", type=int, default=None)
    parser.add_argument("--timeout-per-task", type=float, default=420.0)
    parser.add_argument("--collect-only", action="store_true",
                        help="re-aggregate an existing output dir without launching solves")
    configured_review_root = os.environ.get("FODEX_EXPERIENCE_REVIEW_ROOT")
    parser.add_argument(
        "--experience-review-root", type=Path,
        default=(Path(configured_review_root)
                 if configured_review_root else DEFAULT_REVIEW_ROOT),
        help=("persistent candidate-review directory; defaults to "
              "FODEX_EXPERIENCE_REVIEW_ROOT when set, otherwise "
              "<repository>/experience-review"))
    args = parser.parse_args(argv)

    if args.output_dir:
        output_dir = args.output_dir
    else:
        output_dir = Path(f"/tmp/fodex_eval_{time.strftime('%Y%m%d_%H%M%S')}")
    meta = {
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "runner": "", "tasks_dir": str(args.tasks_dir) if args.tasks_dir else None,
        "output_dir": str(output_dir),
        "filter": args.filter, "max_tasks": args.max_tasks,
        "timeout_per_task_s": args.timeout_per_task,
        "model": os.environ.get("MODEL_NAME"),
        "llm_base_url": os.environ.get("LLM_BASE_URL"),
        "selftest": os.environ.get("AGENT_SELFTEST"),
        "experience_review_root": (str(args.experience_review_root)
                                   if args.experience_review_root else None),
    }

    if args.collect_only:
        # 这里只汇总已经保存的结果，不重新跑题；读取文件时使用保存它的 UTF-8 编码。
        if not output_dir.is_dir():
            raise SystemExit(f"output dir not found: {output_dir}")
        runner = None
        tasks = [Path(entry["task_dir"]) for entry in
                 (json.loads((output_dir / "summary.json").read_text(encoding="utf-8")).get("tasks", []))] \
            if (output_dir / "summary.json").is_file() else \
            [path.parent for path in output_dir.glob("*/execution.json")]
    else:
        runner = args.runner.resolve()
        if not runner.is_file():
            raise SystemExit(f"runner not found: {runner}")
        meta["runner"] = str(runner)
        if not args.tasks_dir:
            raise SystemExit("--tasks-dir is required unless --collect-only")
        tasks = discover_tasks(args.tasks_dir, args.filter, args.max_tasks)
        output_dir.mkdir(parents=True, exist_ok=True)
        print(f"[batch] {len(tasks)} task(s) -> {output_dir} (runner={runner.name}, "
              f"timeout={args.timeout_per_task}s, model={os.environ.get('MODEL_NAME', '?')})", flush=True)

    records = []
    runner_environment = dict(os.environ)
    runner_environment["FODEX_EXPERIENCE_REVIEW_ROOT"] = str(
        Path(args.experience_review_root).expanduser().resolve())
    for index, task_dir in enumerate(tasks, 1):
        if args.collect_only:
            print(f"[{index}/{len(tasks)}] collect {task_dir.name} ... ", end="", flush=True)
            record = collect_task(task_dir, output_dir)
        else:
            print(f"[{index}/{len(tasks)}] {task_dir.name} ... ", end="", flush=True)
            try:
                assert runner is not None  # 执行分支已在前面解析运行入口。
                record = evaluate_task(
                    task_dir, output_dir, runner, args.timeout_per_task,
                    runner_environment)
            except FileExistsError:
                record = {"task_id": task_dir.name, "task_dir": str(task_dir), "status": "ERROR",
                          "runner_error": "output_exists", "wall_s": None}
        records.append(record)
        print(f"{record['status']} ({fmt(record.get('wall_s'))}s, "
              f"tokens: {_call_tokens(record, 'tokens_in')}/{_call_tokens(record, 'tokens_out')}, "
              f"solution: {fmt(record.get('solution_bytes'))}B, "
              f"stop: {fmt(record.get('stop_reason'))})", flush=True)

    meta.setdefault("runner", str(runner) if runner is not None else "")
    summary = aggregate(records, meta)
    collection_failed = False
    if args.experience_review_root is not None:
        try:
            collection = collect_batch_candidates(output_dir, args.experience_review_root)
            print(
                f"[batch] candidates: {collection['status']} "
                f"({collection['counts']['candidates_added']} added, "
                f"catalog={collection['candidate_catalog_ref']})",
                flush=True)
        except (CandidateStoreError, OSError, TypeError) as exc:
            collection_failed = True
            collection = {
                "schema_version": 1,
                "status": "blocked",
                "candidate_catalog_ref": str(
                    Path(args.experience_review_root).expanduser().resolve()
                    / "candidates.json"),
                "counts": {},
                "error": type(exc).__name__,
                "message": str(exc),
            }
            print(
                f"[batch] candidate collection blocked: {type(exc).__name__}: {exc}",
                file=sys.stderr, flush=True)
        summary["experience_candidate_collection"] = collection
    atomic_write_text(output_dir / "summary.json",
                      json.dumps(summary, ensure_ascii=False, indent=2))
    atomic_write_text(output_dir / "report.md", render_markdown(summary))
    totals = summary["totals"]
    print(f"[batch] done: generated {totals['generated']}/{totals['tasks']}, "
          f"tokens in/out={totals['tokens_in']}/{totals['tokens_out']} "
          f"(known-only {totals['known_tokens_in']}/{totals['known_tokens_out']}), "
          f"wall total={totals['wall_s_total']}s", flush=True)
    print(f"[batch] report: {output_dir / 'report.md'}", flush=True)
    return 0 if (not collection_failed and totals["error"] == 0
                 and totals["timeout"] == 0 and totals["unconfirmed"] == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
