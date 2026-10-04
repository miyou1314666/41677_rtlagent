#!/usr/bin/env python3
"""Batch evaluation scheduler and statistics reporter for Fodex task sets.

Standard library only. This script never imports or modifies agent/, adapter/,
skill/ or baseline.py: it launches the given runner (run.sh / run_baseline.sh)
in isolated per-task output directories, collects artifacts and renders
Markdown / JSON reports.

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
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

LEVEL_COEFFICIENT = {"L0": 0.0, "L1": 0.2, "L2": 0.7, "L3": 1.0}
CAPABILITY_WEIGHT = 30.0
USAGE_STATUSES_INCOMPLETE = {"CANCELLED", "TIMEOUT", "ERROR", "UNCONFIRMED"}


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


def run_runner(runner: Path, task_dir: Path, out_dir: Path, log_path: Path,
               timeout: float) -> tuple[int | None, bool]:
    """Run one solve in its own process group; returns (exit_code, timed_out)."""
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [str(runner), str(task_dir), str(out_dir)],
            stdout=log, stderr=subprocess.STDOUT,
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


def parse_trace(trace_path: Path) -> dict:
    """Extract real LLM usage; unfinished or usage-less calls stay visibly unknown."""
    calls, cancellations, malformed, started = [], 0, 0, 0
    runtime_configuration = None
    for line in trace_path.read_text(encoding="utf-8", errors="replace").splitlines():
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
                "reasoning_tokens": event.get("reasoning_tokens"),
                "llm_elapsed_s": event.get("elapsed_s", event.get("sec")),
                "finish_reason": event.get("finish_reason", event.get("finish")),
                "context_manifest": (event.get("context_manifest")
                                     if isinstance(event.get("context_manifest"), dict)
                                     else None),
            })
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


def evaluate_task(task_dir: Path, work: Path, runner: Path, timeout: float) -> dict:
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
        exit_code, timed_out = run_runner(runner, task_dir, out_dir, task_work / "runner.log", timeout)
        evidence.update({"runner_exit_code": exit_code, "timed_out": timed_out})
    except Exception as exc:
        evidence.update({"runner_exit_code": None, "timed_out": False,
                         "runner_error": type(exc).__name__})
    evidence["wall_s"] = round(time.monotonic() - wall_started, 2)
    (task_work / "execution.json").write_text(json.dumps(evidence, ensure_ascii=False), encoding="utf-8")
    return collect_task(task_dir, work)


def _validated_context(manifest) -> tuple[int, int, dict[str, int]] | None:
    """Return totals from a complete, internally consistent context manifest."""
    if (not isinstance(manifest, dict) or manifest.get("schema_version") != 1
            or manifest.get("measurement") != "exact_rendered_message_content"):
        return None
    total_chars = manifest.get("total_chars")
    total_utf8_bytes = manifest.get("total_utf8_bytes")
    records = manifest.get("sections")
    if (not isinstance(total_chars, int) or isinstance(total_chars, bool)
            or total_chars < 0
            or not isinstance(total_utf8_bytes, int)
            or isinstance(total_utf8_bytes, bool) or total_utf8_bytes < 0
            or not isinstance(records, list)):
        return None
    measured_sections: dict[str, int] = {}
    measured_utf8_bytes = 0
    for record in records:
        if not isinstance(record, dict):
            return None
        section_name = record.get("name")
        chars = record.get("chars")
        utf8_bytes = record.get("utf8_bytes")
        if (not isinstance(section_name, str) or not section_name
                or not isinstance(chars, int) or isinstance(chars, bool) or chars < 0
                or not isinstance(utf8_bytes, int) or isinstance(utf8_bytes, bool)
                or utf8_bytes < chars or section_name in measured_sections):
            return None
        measured_sections[section_name] = chars
        measured_utf8_bytes += utf8_bytes
    if (sum(measured_sections.values()) != total_chars
            or measured_utf8_bytes != total_utf8_bytes):
        return None
    return total_chars, total_utf8_bytes, measured_sections


def _context_totals(calls: list[dict], unfinished: int) -> dict:
    """Aggregate only internally consistent prompt manifests."""
    known_chars = 0
    known_utf8_bytes = 0
    sections: dict[str, int] = {}
    valid = 0
    for call in calls:
        measured = _validated_context(call.get("context_manifest"))
        if measured is None:
            continue
        total_chars, total_utf8_bytes, measured_sections = measured
        valid += 1
        known_chars += total_chars
        known_utf8_bytes += total_utf8_bytes
        for section_name, chars in measured_sections.items():
            sections[section_name] = sections.get(section_name, 0) + chars
    missing = len(calls) - valid + unfinished
    return {
        "context_chars": None if missing else known_chars,
        "context_utf8_bytes": None if missing else known_utf8_bytes,
        "known_context_chars": known_chars,
        "known_context_utf8_bytes": known_utf8_bytes,
        "context_measurement_missing_calls": missing,
        "context_section_chars": dict(sorted(
            sections.items(), key=lambda item: (-item[1], item[0]))),
    }


def aggregate(records: list[dict], meta: dict) -> dict:
    statuses = ("GENERATED", "EMPTY", "CANCELLED", "TIMEOUT", "ERROR", "UNCONFIRMED")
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
    elapsed = [record.get("wall_s") or 0 for record in records]
    slowest_index = max(range(len(elapsed)), key=lambda i: elapsed[i]) if elapsed else None
    stop_reasons: dict[str, int] = {}
    for record in records:
        reason = record.get("stop_reason") or f"status_{str(record.get('status', '')).lower()}"
        stop_reasons[reason] = stop_reasons.get(reason, 0) + 1

    levels = {record["task_id"]: record.get("official_level") for record in records}
    coefficients = [LEVEL_COEFFICIENT.get(level) for level in levels.values()
                    if isinstance(level, str) and level in LEVEL_COEFFICIENT]
    score_complete = (coefficients and len(coefficients) == len(records) and not usage_incomplete
                      and all(record.get("status") == "GENERATED" for record in records))
    capability = round(CAPABILITY_WEIGHT * sum(coefficients) / len(coefficients), 2) if score_complete else None
    context = _context_totals(calls, unfinished)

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
        f"| rendered context chars / UTF-8 bytes (null = measurement incomplete) | {fmt(totals['context_chars'])} / {fmt(totals['context_utf8_bytes'])} |",
        f"| known-only context chars / missing-context calls | {totals['known_context_chars']} / {totals['context_measurement_missing_calls']} |",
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
        "| task | status | wall s | stop reason | context chars | tokens in/out | reasoning | solution B | sha256 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for record in summary["tasks"]:
        sha = str(record.get("solution_sha256") or "")[:12] or "-"
        lines.append(
            f"| {record['task_id']} | {fmt(record.get('status'))} | {fmt(record.get('wall_s'))} | "
            f"{fmt(record.get('stop_reason'))} | {fmt(_call_context_chars(record))} | "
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
            "| llm call | round | context chars | tokens in | tokens out | reasoning | llm s | finish |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for index, call in enumerate(record.get("llm_calls", []), 1):
            lines.append(
                f"| {index} | {fmt(call.get('round'))} | "
                f"{fmt((call.get('context_manifest') or {}).get('total_chars'))} | "
                f"{fmt(call.get('tokens_in'))} | "
                f"{fmt(call.get('tokens_out'))} | {fmt(call.get('reasoning_tokens'), '') or 'n/a'} | "
                f"{fmt(call.get('llm_elapsed_s'))} | {fmt(call.get('finish_reason'))} |")
        if not record.get("llm_calls"):
            lines.append("| - | - | - | - | - | - | - | no usage-bearing llm result |")
        log_path = Path(summary["output_dir"]) / record["task_id"] / "runner.log"
        if log_path.is_file():
            tail = log_path.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-5:]
            lines += ["", "runner.log tail:", "```", *(tail or ["(empty)"]), "```"]
        lines += ["", "</details>", ""]
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks-dir", type=Path, default=None)
    parser.add_argument("--runner", type=Path, default=Path("./run.sh"))
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--filter", default=None, help="regex on task directory name")
    parser.add_argument("--max-tasks", type=int, default=None)
    parser.add_argument("--timeout-per-task", type=float, default=420.0)
    parser.add_argument("--collect-only", action="store_true",
                        help="re-aggregate an existing output dir without launching solves")
    args = parser.parse_args()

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
    }

    if args.collect_only:
        if not output_dir.is_dir():
            raise SystemExit(f"output dir not found: {output_dir}")
        runner = ""
        tasks = [Path(entry["task_dir"]) for entry in
                 (json.loads((output_dir / "summary.json").read_text()).get("tasks", []))] \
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
    for index, task_dir in enumerate(tasks, 1):
        if args.collect_only:
            print(f"[{index}/{len(tasks)}] collect {task_dir.name} ... ", end="", flush=True)
            record = collect_task(task_dir, output_dir)
        else:
            print(f"[{index}/{len(tasks)}] {task_dir.name} ... ", end="", flush=True)
            try:
                record = evaluate_task(task_dir, output_dir, runner, args.timeout_per_task)
            except FileExistsError:
                record = {"task_id": task_dir.name, "task_dir": str(task_dir), "status": "ERROR",
                          "runner_error": "output_exists", "wall_s": None}
        records.append(record)
        print(f"{record['status']} ({fmt(record.get('wall_s'))}s, "
              f"tokens: {_call_tokens(record, 'tokens_in')}/{_call_tokens(record, 'tokens_out')}, "
              f"solution: {fmt(record.get('solution_bytes'))}B, "
              f"stop: {fmt(record.get('stop_reason'))})", flush=True)

    meta.setdefault("runner", str(runner))
    summary = aggregate(records, meta)
    (output_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                             encoding="utf-8")
    (output_dir / "report.md").write_text(render_markdown(summary), encoding="utf-8")
    totals = summary["totals"]
    print(f"[batch] done: generated {totals['generated']}/{totals['tasks']}, "
          f"tokens in/out={totals['tokens_in']}/{totals['tokens_out']} "
          f"(known-only {totals['known_tokens_in']}/{totals['known_tokens_out']}), "
          f"wall total={totals['wall_s_total']}s", flush=True)
    print(f"[batch] report: {output_dir / 'report.md'}", flush=True)
    return 0 if totals["error"] == 0 and totals["timeout"] == 0 and totals["unconfirmed"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
