#!/usr/bin/env python3
"""Batch evaluation scheduler and statistics reporter for Fodex task sets.

This script reuses startup configuration and evidence helpers without executing
the solving loop. It never modifies agent/, adapter/, skill/ or baseline.py:
it launches the given runner (run.sh / run_baseline.sh)
in isolated per-task output directories, collects artifacts and renders
Markdown / JSON reports. Each agent child writes its completed run-local
candidates to the versioned review directory; after the batch finishes this
script re-imports the batch as an idempotent completeness check. Callers may
explicitly select a different persistent review root.

Honesty rules (enforced by tests/unit/test_batch_eval.py):
- an existing task directory is never deleted or reused silently;
- unknown token usage stays null instead of being reported as zero;
- official_level is trusted only when the declared solution hash matches the
  bytes actually produced, and official-formula scores stay null without
  complete hash-bound judge evidence;
- strict Skill comparisons hash the task set and every frozen control before
  execution, then accept L-levels only for hash-bound initial/final candidates.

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

from agent import config as runtime_config
from agent.models.chat import ChatClient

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
JUDGE_EXCLUSIONS = {"LICENSE_ERROR", "PART_NOT_LICENSED", "FIXTURE_ERROR"}
USAGE_STATUSES_INCOMPLETE = {"CANCELLED", "TIMEOUT", "ERROR", "UNCONFIRMED"}
TOKEN_ESTIMATOR = "utf8_bytes_plus_128_per_rendered_message"
TOKEN_ENVELOPE_ALLOWANCE_PER_MESSAGE = 128
EXPERIMENT_SCHEMA_VERSION = 1


def _sha256_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def _optional_sha256_file(path: Path) -> str | None:
    try:
        return _sha256_file(path)
    except OSError:
        return None


def _canonical_hash(value) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return _sha256_bytes(encoded)


def _configured(environment: dict[str, str], name: str, default: str) -> str:
    value = environment.get(name)
    return default if value is None or not value.strip() else value.strip()


def _optional_boolean_setting(environment: dict[str, str], name: str) -> bool | None:
    value = _configured(environment, name, "").lower()
    if not value:
        return None
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be a boolean")


def _skill_tree_identity(repository: Path) -> dict:
    """Fingerprint runtime knowledge without importing the competition solver."""
    root = repository / "skill"
    files = []
    if root.is_dir():
        for path in sorted(item for item in root.rglob("*")
                           if item.is_file() and item.suffix.lower() in (".md", ".json")):
            files.append({
                "path": path.relative_to(repository).as_posix(),
                "sha256": _sha256_file(path),
            })
    return {"file_count": len(files), "content_sha256": _canonical_hash(files)}


def _implementation_identity(repository: Path) -> str:
    files = []
    for relative in ("agent", "adapter", "serve"):
        root = repository / relative
        if not root.is_dir():
            continue
        for path in sorted(item for item in root.rglob("*.py") if item.is_file()):
            files.append({
                "path": path.relative_to(repository).as_posix(),
                "sha256": _sha256_file(path),
            })
    for name in ("run.sh", "manifest.json", "scripts/batch_eval.py"):
        path = repository / name
        if path.is_file():
            files.append({"path": name, "sha256": _sha256_file(path)})
    return _canonical_hash(files)


def default_runner_timeout(environment=None) -> float:
    """Allow child startup/cleanup without shortening its own solve deadline."""
    return runtime_config.default_deadline_s(environment) + 30


def build_experiment_contract(tasks: list[Path], runner: Path, timeout: float,
                              environment: dict[str, str], *,
                              strict: bool = False) -> dict:
    """Freeze all inputs that must be equal across a Skill A/B experiment."""
    required = (
        "AGENT_SKILLS", "AGENT_MAX_ROUNDS",
        "AGENT_DEADLINE_S", "AGENT_RESERVE_S", "AGENT_MAX_TOKENS",
        "AGENT_CONTEXT_CHARS", "AGENT_CONTEXT_TOKENS", "AGENT_GUIDANCE_CHARS",
        "FODEX_VIVADO_BACKEND", "FODEX_REQUIRED_VIVADO_VERSION",
        "FODEX_TARGET_PART", "FODEX_MODEL_SERVICE_VERSION", "LLM_BASE_URL",
        "LLM_BACKEND", "LLM_ENABLE_THINKING", "LLM_THINKING_FORMAT",
    )
    if strict:
        missing = [name for name in required if not environment.get(name, "").strip()]
        if not (environment.get("MODEL_NAME") or environment.get("LLM_MODEL")):
            missing.append("MODEL_NAME|LLM_MODEL")
        vivado_backend = environment.get("FODEX_VIVADO_BACKEND", "").strip()
        if vivado_backend == "native" and not (
                environment.get("FODEX_VIVADO_ROOT")
                or environment.get("XILINX_VIVADO")):
            missing.append("FODEX_VIVADO_ROOT|XILINX_VIVADO")
        if vivado_backend == "windows" and not environment.get(
                "FODEX_WINDOWS_VIVADO_ROOT", "").strip():
            missing.append("FODEX_WINDOWS_VIVADO_ROOT")
        if missing:
            raise ValueError(
                "strict experiment requires explicit settings: " + ", ".join(missing))
    manifest = runtime_config.load_manifest()
    environment = runtime_config.resolve_environment(environment, manifest=manifest)
    limits = runtime_config.limits_from_env(environment, manifest=manifest)
    model = ChatClient.from_env(environment=environment, generation=manifest.get('generation'))
    skill_mode = _configured(environment, "AGENT_SKILLS", "on").lower()
    if skill_mode not in ("off", "on"):
        raise ValueError("AGENT_SKILLS must be off or on")
    enable_thinking = _optional_boolean_setting(environment, "LLM_ENABLE_THINKING")
    thinking_format = _configured(
        environment, "LLM_THINKING_FORMAT", "chat_template_kwargs").lower()
    if thinking_format not in ("chat_template_kwargs", "top_level"):
        raise ValueError(
            "LLM_THINKING_FORMAT must be chat_template_kwargs or top_level")
    repository = Path(__file__).resolve().parents[1]
    task_records = []
    for task in tasks:
        prompt = task / "prompt.txt"
        interface = task / "interface.txt"
        record = {
            "task_id": task.name,
            "prompt_sha256": _sha256_file(prompt),
            "interface_sha256": _sha256_file(interface) if interface.is_file() else None,
        }
        record["task_sha256"] = _canonical_hash(record)
        task_records.append(record)
    task_records.sort(key=lambda item: item["task_id"])
    endpoint = environment.get("LLM_BASE_URL", "")
    skill_identity = _skill_tree_identity(repository)
    contract = {
        "schema_version": EXPERIMENT_SCHEMA_VERSION,
        "tasks": {
            "count": len(task_records),
            "set_sha256": _canonical_hash(task_records),
            "items": task_records,
        },
        "model": {
            "name": environment.get("MODEL_NAME") or environment.get("LLM_MODEL"),
            "service_version": environment.get("FODEX_MODEL_SERVICE_VERSION"),
            "backend": _configured(environment, "LLM_BACKEND", "openai"),
            "endpoint_sha256": _sha256_bytes(endpoint.encode("utf-8")) if endpoint else None,
            "temperature": model.temperature,
            "top_p": model.top_p,
            "top_k": model.top_k,
            "min_p": model.min_p,
            "stream": model.stream,
            "reasoning_effort": model.reasoning_effort,
            "thinking_budget": model.thinking_budget,
            "thinking_budget_field": model.thinking_budget_field,
            "chat_template_kwargs": model.chat_template_kwargs,
            "declared_serving": manifest['serving'],
            "enable_thinking": enable_thinking,
            "thinking_format": thinking_format,
        },
        "budgets": {
            "dynamic_budget": limits.dynamic_budget,
            "initial_output_tokens": limits.initial_output_tokens,
            "repair_output_growth": limits.repair_output_growth,
            "repair_output_margin": limits.repair_output_margin,
            "max_rounds": limits.rounds,
            "agent_deadline_s": limits.deadline_s,
            "reserve_s": limits.reserve_s,
            "max_output_tokens": None if limits.dynamic_budget else limits.max_tokens,
            "context_chars": limits.context_chars,
            "context_tokens": limits.context_tokens,
            "guidance_chars": limits.guidance_chars,
            "initial_timeout_s": limits.initial_timeout_s,
            "verification_reserve_s": limits.verification_reserve_s,
            "verification_timeout_s": limits.verification_timeout_s,
            "repair_compile_timeout_s": limits.repair_compile_timeout_s,
            "repair_other_timeout_s": limits.repair_other_timeout_s,
            "repair_verification_reserve_s": limits.repair_verification_reserve_s,
            "decode_tokens_per_s": limits.decode_tokens_per_s,
            "prefill_allowance_s": limits.prefill_allowance_s,
            "model_context_tokens": limits.model_context_tokens,
            "initial_thinking_budget": limits.initial_thinking_budget,
            "repair_thinking_budget": limits.repair_thinking_budget,
            "timeout_per_task_s": timeout,
        },
        "vivado": {
            "backend": _configured(environment, "FODEX_VIVADO_BACKEND", "native"),
            "required_version": _configured(
                environment, "FODEX_REQUIRED_VIVADO_VERSION", "2026.1"),
            "part": _configured(
                environment, "FODEX_TARGET_PART", "xczu3eg-sbva484-1-e"),
            "root_sha256": _sha256_bytes(
                (environment.get("FODEX_VIVADO_ROOT")
                 or environment.get("FODEX_WINDOWS_VIVADO_ROOT")
                 or environment.get("XILINX_VIVADO") or "").encode("utf-8")),
            "windows_python_sha256": _sha256_bytes(
                environment.get("FODEX_WINDOWS_PYTHON", "").encode("utf-8")),
        },
        "runtime": {
            "allow_unverified": _configured(
                environment, "AGENT_ALLOW_UNVERIFIED", "on").lower(),
            "runner_sha256": _sha256_file(runner),
            "implementation_sha256": _implementation_identity(repository),
        },
        "skill": {
            "mode": skill_mode,
            **skill_identity,
        },
    }
    contract["contract_sha256"] = _canonical_hash(contract)
    return contract


def compare_experiment_contracts(reference: dict, candidate: dict) -> dict:
    """Reject comparisons where anything except Skill mode/version changed."""
    if not isinstance(reference, dict) or not isinstance(candidate, dict):
        raise ValueError("both summaries need an experiment_contract")
    if reference.get("schema_version") != EXPERIMENT_SCHEMA_VERSION \
            or candidate.get("schema_version") != EXPERIMENT_SCHEMA_VERSION:
        raise ValueError("unsupported experiment contract schema")
    left = {key: value for key, value in reference.items()
            if key not in ("skill", "contract_sha256")}
    right = {key: value for key, value in candidate.items()
             if key not in ("skill", "contract_sha256")}
    if left != right:
        differing = sorted(key for key in set(left) | set(right)
                           if left.get(key) != right.get(key))
        raise ValueError(
            "experiment controls differ outside Skill: " + ", ".join(differing))
    old_skill = reference.get("skill", {})
    new_skill = candidate.get("skill", {})
    old_mode, new_mode = old_skill.get("mode"), new_skill.get("mode")
    old_hash = old_skill.get("content_sha256")
    new_hash = new_skill.get("content_sha256")
    if old_mode != new_mode:
        if old_hash != new_hash:
            raise ValueError("Skill toggle comparison also changed Skill content")
        change = "skill_toggle"
    elif old_mode == "on" and old_hash != new_hash:
        change = "skill_version"
    else:
        raise ValueError("comparison must change only Skill mode or enabled Skill content")
    return {
        "schema_version": 1,
        "status": "comparable",
        "change": change,
        "reference_contract_sha256": reference.get("contract_sha256"),
        "candidate_contract_sha256": candidate.get("contract_sha256"),
    }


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
    calls, cancellations, malformed, started, api_failures = [], 0, 0, 0, 0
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
                    "model", "limits", "skills_enabled",
                    "allow_unverified", "verifier_identity", "workflow_skill")
                if key in event
            }
        elif tool == "llm" and name in ("started", "request"):
            started += 1
        elif tool == "llm" and name in (None, "result"):
            if event.get("rc") not in (None, 0):
                api_failures += 1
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
        elif tool == "llm" and name in ("error", "failed"):
            api_failures += 1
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
            "api_failures": api_failures,
            "runtime_configuration": runtime_configuration}


def _single_run_archive(out_dir: Path) -> Path | None:
    roots = sorted(path.parent for path in (out_dir / "runs").glob("*/result.json"))
    return roots[0] if len(roots) == 1 else None


def _verification_details(run_root: Path, attempt: dict) -> dict:
    directory = attempt.get("directory")
    if not isinstance(directory, str):
        return {"passed": None, "compile_passed": None, "failure_owners": [],
                "vivado_version": None}
    result = _read_json(run_root / directory / "verification" / "vivado-result.json")
    observation = _read_json(run_root / directory / "observations" / "vivado.json")
    static_observation = _read_json(
        run_root / directory / "observations" / "static.json")
    stages = result.get("stages", []) if isinstance(result, dict) else []
    compile_stage = next((item for item in stages
                          if isinstance(item, dict) and item.get("name") == "compile"), None)
    owners = []
    for current in (static_observation, observation):
        cause = current.get("cause") if isinstance(current, dict) else None
        if isinstance(cause, dict) and isinstance(cause.get("owner"), str):
            owner = cause["owner"]
            if owner != "none":
                owners.append(owner)
    return {
        "passed": bool(result.get("success")) if isinstance(result, dict) else None,
        "compile_passed": (bool(compile_stage.get("success"))
                           if isinstance(compile_stage, dict) else None),
        "failure_owners": owners,
        "vivado_version": (result.get("vivado_version")
                           if isinstance(result, dict) else None),
    }


def collect_attempt_metrics(out_dir: Path) -> dict:
    """Collect initial/final candidate evidence without treating it as L3."""
    run_root = _single_run_archive(out_dir)
    if run_root is None:
        return {
            "archive_status": "missing_or_ambiguous", "attempts": None,
            "initial_candidate_sha256": None, "selected_candidate_sha256": None,
            "initial_compile_passed": None, "repair_triggered": None,
            "repair_succeeded": None, "duplicate_candidates": None,
            "failure_counts": {},
        }
    summary = _read_json(run_root / "result.json")
    if not isinstance(summary, dict) or not isinstance(summary.get("attempts"), list):
        return {
            "archive_status": "invalid", "attempts": None,
            "initial_candidate_sha256": None, "selected_candidate_sha256": None,
            "initial_compile_passed": None, "repair_triggered": None,
            "repair_succeeded": None, "duplicate_candidates": None,
            "failure_counts": {"internal": 1},
        }
    attempts = [item for item in summary["attempts"] if isinstance(item, dict)]
    details = [_verification_details(run_root, item) for item in attempts]
    hashes = [item.get("candidate_hash") for item in attempts
              if isinstance(item.get("candidate_hash"), str)]
    selected_number = summary.get("selected_attempt")
    selected = next((item for item in attempts
                     if item.get("number") == selected_number), None)
    repair_triggered = any(
        item.get("parent_attempt_id") is not None or item.get("origin") == "repair"
        for item in attempts[1:])
    initial_passed = details[0]["passed"] if details else None
    later_passed = any(item["passed"] is True for item in details[1:])
    initial_inputs = attempts[0].get("inputs", []) if attempts else []
    if not isinstance(initial_inputs, list):
        initial_inputs = []
    initial_input = next((item for item in initial_inputs
                          if isinstance(item, dict) and item.get("role") == "rtl"
                          and isinstance(item.get("path"), str)), None)
    failure_counts: dict[str, int] = {}
    for item in details:
        for owner in item.get("failure_owners", []):
            failure_counts[owner] = failure_counts.get(owner, 0) + 1
    return {
        "archive_status": "available",
        "run_archive": str(run_root),
        "attempts": len(attempts),
        "initial_candidate_sha256": hashes[0] if hashes else None,
        "initial_candidate_ref": (str(run_root / initial_input["path"])
                                  if initial_input else None),
        "selected_candidate_sha256": (
            selected.get("candidate_hash") if isinstance(selected, dict) else None),
        "initial_compile_passed": details[0]["compile_passed"] if details else None,
        "repair_triggered": repair_triggered,
        "repair_succeeded": bool(repair_triggered and initial_passed is not True
                                 and later_passed),
        "duplicate_candidates": len(hashes) - len(set(hashes)),
        "failure_counts": failure_counts,
        "observed_vivado_versions": sorted({
            item["vivado_version"] for item in details
            if isinstance(item.get("vivado_version"), str)
            and item["vivado_version"]
        }),
    }


def load_judge_results(path: Path | None) -> dict[str, dict]:
    """Load external official-style outcomes; hashes are checked per task later."""
    if path is None:
        return {}
    payload = _read_json(path)
    if not isinstance(payload, dict) or payload.get("schema_version") not in (1, 2) \
            or not isinstance(payload.get("tasks"), list):
        raise ValueError("judge results need schema_version=1 or 2 and a tasks list")
    rows = {}
    for item in payload["tasks"]:
        if not isinstance(item, dict) or not isinstance(item.get("task_id"), str):
            raise ValueError("judge result rows need a task_id")
        if item["task_id"] in rows:
            raise ValueError(f"duplicate judge result: {item['task_id']}")
        for phase in ("initial", "final"):
            level_key = f"{phase}_level"
            exclusion_key = f"{phase}_exclusion"
            level = item.get(level_key)
            exclusion = item.get(exclusion_key)
            if level is not None and level not in LEVEL_COEFFICIENT:
                raise ValueError(f"invalid {level_key} for {item['task_id']}")
            if exclusion is not None and exclusion not in JUDGE_EXCLUSIONS:
                raise ValueError(f"invalid {exclusion_key} for {item['task_id']}")
            if level is not None and exclusion is not None:
                raise ValueError(
                    f"{item['task_id']} cannot have both {level_key} and "
                    f"{exclusion_key}")
        rows[item["task_id"]] = item
    return rows


def apply_judge_result(record: dict, task_path: Path, judge: dict | None) -> None:
    """Accept outcomes only for the exact prompt and candidate bytes reported."""
    record["initial_official_level"] = None
    record["initial_judge_exclusion"] = None
    record["judge_exclusion"] = None
    record.pop("judge_result_source", None)
    record.pop("judge_result_error", None)
    if not judge:
        return
    prompt_hash = _sha256_file(task_path / "prompt.txt")
    checks = {
        "prompt_sha256": prompt_hash,
        "initial_candidate_sha256": record.get("initial_candidate_sha256"),
        "final_solution_sha256": record.get("solution_sha256"),
    }
    mismatches = [key for key, expected in checks.items()
                  if judge.get(key) != expected]
    if mismatches:
        record["judge_result_error"] = "hash_mismatch:" + ",".join(mismatches)
        record["official_level"] = None
        return
    record["initial_official_level"] = judge.get("initial_level")
    record["initial_judge_exclusion"] = judge.get("initial_exclusion")
    record["official_level"] = judge.get("final_level")
    record["judge_exclusion"] = judge.get("final_exclusion")
    record["judge_result_source"] = "external_hash_bound"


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


def collect_task(task_path: Path, work: Path,
                 judge_results: dict[str, dict] | None = None) -> dict:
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

    record.update(collect_attempt_metrics(out_dir))
    if record.get("stop_reason") == "repeated_candidate":
        record["duplicate_candidates"] = (record.get("duplicate_candidates") or 0) + 1
    if record.get("repair_triggered") is not True:
        record["repair_triggered"] = any(
            call.get("stage") == "rtl-candidate-repair"
            or (call.get("candidate_response") or {}).get("repair") is True
            for call in record.get("llm_calls", []))
    apply_judge_result(
        record, task_path,
        (judge_results or {}).get(task_id))

    if broken_result:
        record["status"] = "ERROR"
    else:
        record["status"] = classify(record["runner_exit_code"], record["timed_out"], record, record)
    return record


def evaluate_task(task_dir: Path, work: Path, runner: Path, timeout: float,
                  environment: dict[str, str] | None = None,
                  judge_results: dict[str, dict] | None = None) -> dict:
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
    return collect_task(task_dir, work, judge_results)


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
                     or estimated_input_tokens < 0))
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
    if estimated_input_tokens is not None:
        estimator = manifest.get("token_estimator")
        if estimator == TOKEN_ESTIMATOR:
            if estimated_input_tokens != (total_utf8_bytes
                    + TOKEN_ENVELOPE_ALLOWANCE_PER_MESSAGE * len(measured_roles)):
                return None
        elif estimator == "local_chat_template_plus_margin":
            measurement = manifest.get("token_measurement")
            if not isinstance(measurement, dict):
                return None
            counted = measurement.get("input_tokens")
            margin = measurement.get("safety_margin_tokens")
            hashes = measurement.get("files_sha256")
            template_hash = measurement.get("chat_template_sha256")
            if (measurement.get("method") != "local_chat_template"
                    or type(counted) is not int or counted < 1
                    or type(margin) is not int or margin < 0
                    or estimated_input_tokens != counted + margin
                    or not isinstance(measurement.get("model"), str)
                    or not measurement["model"]
                    or not isinstance(measurement.get("template_kwargs"), dict)
                    or not isinstance(hashes, dict)
                    or not {"tokenizer.json", "tokenizer_config.json"} <= hashes.keys()
                    or any(not isinstance(name, str) or not name
                           or not isinstance(digest, str)
                           or re.fullmatch(r"[0-9a-f]{64}", digest) is None
                           for name, digest in hashes.items())
                    or not isinstance(template_hash, str)
                    or re.fullmatch(r"[0-9a-f]{64}", template_hash) is None):
                return None
        else:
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


def _official_formula_score(records: list[dict], level_key: str,
                            exclusion_key: str) -> dict:
    """Apply the official level coefficients, excluding only official env failures."""
    levels = {
        record["task_id"]: (record.get(level_key)
                            if record.get("judge_result_source")
                            == "external_hash_bound" else None)
        for record in records}
    exclusions = {
        record["task_id"]: (record.get(exclusion_key)
                            if record.get("judge_result_source")
                            == "external_hash_bound" else None)
        for record in records}
    outcomes_complete = bool(records) and all(
        ((levels[record["task_id"]] in LEVEL_COEFFICIENT)
         != (exclusions[record["task_id"]] in JUDGE_EXCLUSIONS))
        for record in records)
    scored_levels = {
        task_id: level for task_id, level in levels.items()
        if level in LEVEL_COEFFICIENT}
    excluded = {
        task_id: reason for task_id, reason in exclusions.items()
        if reason in JUDGE_EXCLUSIONS}
    coefficients = [LEVEL_COEFFICIENT[level] for level in scored_levels.values()]
    task_set_score = (
        round(sum(coefficients) / len(coefficients), 4)
        if outcomes_complete and coefficients else None)
    capability_points = (
        round(CAPABILITY_WEIGHT * task_set_score, 2)
        if task_set_score is not None else None)
    return {
        "status": ("complete" if task_set_score is not None else
                   "no_scorable_tasks" if outcomes_complete else "incomplete"),
        "complete": outcomes_complete,
        "levels": levels,
        "exclusions": exclusions,
        "scored_tasks": len(scored_levels),
        "excluded_tasks": len(excluded),
        "unknown_tasks": len(records) - len(scored_levels) - len(excluded),
        "coefficient_sum": (round(sum(coefficients), 4)
                            if outcomes_complete and coefficients else None),
        "task_set_score": task_set_score,
        "capability_points": capability_points,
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

    initial_score = _official_formula_score(
        records, "initial_official_level", "initial_judge_exclusion")
    final_score = _official_formula_score(
        records, "official_level", "judge_exclusion")
    for record in records:
        trusted = record.get("judge_result_source") == "external_hash_bound"
        record["initial_official_score"] = (
            LEVEL_COEFFICIENT.get(record.get("initial_official_level"))
            if trusted else None)
        record["final_official_score"] = (
            LEVEL_COEFFICIENT.get(record.get("official_level"))
            if trusted else None)
    initial_levels = initial_score["levels"]
    levels = final_score["levels"]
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
    all_responses = [
        call["candidate_response"] for call in calls
        if isinstance(call.get("candidate_response"), dict)
    ]
    initial_compile_known = [record.get("initial_compile_passed") for record in records
                             if isinstance(record.get("initial_compile_passed"), bool)]
    initial_compile_passed = sum(value is True for value in initial_compile_known)
    repair_triggered = sum(record.get("repair_triggered") is True for record in records)
    repair_known = [record for record in records if record.get("repair_triggered") is True
                    and isinstance(record.get("repair_succeeded"), bool)]
    repair_succeeded = sum(record.get("repair_succeeded") is True
                           for record in repair_known)
    llm_elapsed_values = [call.get("llm_elapsed_s") for call in calls]
    known_llm_elapsed = sum(
        value for value in llm_elapsed_values
        if isinstance(value, (int, float)) and not isinstance(value, bool))
    llm_elapsed_missing = sum(
        not isinstance(value, (int, float)) or isinstance(value, bool)
        for value in llm_elapsed_values)
    failure_counts: dict[str, int] = {}
    for record in records:
        for owner, count in record.get("failure_counts", {}).items():
            if isinstance(owner, str) and isinstance(count, int):
                failure_counts[owner] = failure_counts.get(owner, 0) + count
    failure_counts["api"] = sum(record.get("api_failures") or 0 for record in records)
    failure_counts["runner_or_software"] = sum(
        record.get("status") == "ERROR" for record in records)
    initial_level_complete = initial_score["complete"]
    final_level_complete = final_score["complete"]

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
        "repair_triggered_tasks": repair_triggered,
        "repair_succeeded_tasks": repair_succeeded,
        "repair_success_rate": (
            round(repair_succeeded / repair_triggered, 4)
            if repair_triggered and len(repair_known) == repair_triggered else None),
        "repair_outcome_known_tasks": len(repair_known),
        "patch_repair_calls": len(patch_responses),
        "full_rtl_repair_calls": sum(
            bool(item.get("accepted") and item.get("format") == "full_rtl")
            for item in repair_responses),
        "invalid_repair_response_calls": sum(
            item.get("accepted") is False for item in repair_responses),
        "invalid_candidate_response_calls": sum(
            item.get("accepted") is False for item in all_responses),
        "duplicate_candidates": sum(
            record.get("duplicate_candidates") or 0 for record in records),
        "initial_compile_passed": initial_compile_passed,
        "initial_compile_known": len(initial_compile_known),
        "initial_compile_rate": (
            round(initial_compile_passed / len(records), 4)
            if records and len(initial_compile_known) == len(records) else None),
        "known_initial_compile_rate": (
            round(initial_compile_passed / len(initial_compile_known), 4)
            if initial_compile_known else None),
        "initial_l3": (sum(value == "L3" for value in initial_levels.values())
                       if initial_level_complete else None),
        "final_l3": (sum(value == "L3" for value in levels.values())
                     if final_level_complete else None),
        "known_initial_l3": sum(value == "L3" for value in initial_levels.values()),
        "known_final_l3": sum(value == "L3" for value in levels.values()),
        "initial_task_set_score": initial_score["task_set_score"],
        "final_task_set_score": final_score["task_set_score"],
        "initial_coefficient_sum": initial_score["coefficient_sum"],
        "final_coefficient_sum": final_score["coefficient_sum"],
        "initial_capability_points": initial_score["capability_points"],
        "final_capability_points": final_score["capability_points"],
        "initial_scored_tasks": initial_score["scored_tasks"],
        "final_scored_tasks": final_score["scored_tasks"],
        "initial_excluded_tasks": initial_score["excluded_tasks"],
        "final_excluded_tasks": final_score["excluded_tasks"],
        "initial_unknown_judge_tasks": initial_score["unknown_tasks"],
        "final_unknown_judge_tasks": final_score["unknown_tasks"],
        "llm_elapsed_s": (round(known_llm_elapsed, 3)
                          if llm_elapsed_missing == 0 else None),
        "known_llm_elapsed_s": round(known_llm_elapsed, 3),
        "llm_elapsed_missing_calls": llm_elapsed_missing,
        "failure_counts": dict(sorted(failure_counts.items())),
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
    runtime_profiles = []
    model_names = set()
    vivado_versions = set()
    for record in records:
        configuration = record.get("runtime_configuration")
        if isinstance(configuration, dict):
            model = configuration.get("model")
            if isinstance(model, str) and model:
                model_names.add(model)
            profile = {key: configuration.get(key) for key in (
                "model", "limits", "allow_unverified",
                "verifier_identity")}
            if profile not in runtime_profiles:
                runtime_profiles.append(profile)
        for call in record.get("llm_calls", []):
            model = call.get("model")
            if isinstance(model, str) and model:
                model_names.add(model)
        vivado_versions.update(record.get("observed_vivado_versions", []))
    observed_controls = {
        "model_names": sorted(model_names),
        "runtime_profiles": sorted(runtime_profiles, key=_canonical_hash),
        "vivado_versions": sorted(vivado_versions),
    }
    return {
        **meta,
        "totals": totals,
        "observed_controls": observed_controls,
        "official_scoring": {
            "schema_version": 1,
            "formula_source": "rtlagent2026/SCORING.md",
            "level_coefficients": LEVEL_COEFFICIENT,
            "capability_weight": CAPABILITY_WEIGHT,
            "counted_sample": "pass@1",
            "initial": initial_score,
            "final": final_score,
            "gain": {
                "ratio": None,
                "reason": (
                    "official gain requires the unchanged competition baseline; "
                    "Skill-off is not that baseline"),
            },
            "note": (
                "Formula matches the official level conversion. It is not a formal "
                "competition result unless levels come from the competition judge."),
        },
        "tasks": records,
    }


def compare_summaries(reference: dict, candidate: dict) -> dict:
    """Build a paired Skill comparison after validating every frozen control."""
    comparison = compare_experiment_contracts(
        reference.get("experiment_contract"), candidate.get("experiment_contract"))
    left_observed = reference.get("observed_controls") or {}
    right_observed = candidate.get("observed_controls") or {}
    if left_observed.get("runtime_profiles") != right_observed.get("runtime_profiles"):
        raise ValueError("observed runtime controls differ between arms")
    for key in ("model_names", "vivado_versions"):
        left_values = left_observed.get(key) or []
        right_values = right_observed.get(key) or []
        if left_values and right_values and left_values != right_values:
            raise ValueError(f"observed {key} differ between arms")
    left_tasks = {item.get("task_id"): item for item in reference.get("tasks", [])
                  if isinstance(item, dict)}
    right_tasks = {item.get("task_id"): item for item in candidate.get("tasks", [])
                   if isinstance(item, dict)}
    if left_tasks.keys() != right_tasks.keys():
        raise ValueError("summary task IDs differ despite the frozen contract")
    metric_names = (
        "final_capability_points", "final_task_set_score",
        "initial_capability_points", "initial_task_set_score",
        "initial_l3", "final_l3", "initial_compile_rate",
        "repair_triggered_tasks", "repair_success_rate",
        "invalid_candidate_response_calls", "duplicate_candidates", "empty",
        "tokens_in", "llm_elapsed_s",
    )
    deltas = {}
    for name in metric_names:
        old = reference.get("totals", {}).get(name)
        new = candidate.get("totals", {}).get(name)
        deltas[name] = {
            "reference": old,
            "candidate": new,
            "delta": (round(new - old, 4)
                      if isinstance(old, (int, float)) and not isinstance(old, bool)
                      and isinstance(new, (int, float)) and not isinstance(new, bool)
                      else None),
        }
    transitions = []

    def task_score(record: dict, score_key: str, level_key: str):
        if score_key in record:
            return record.get(score_key)
        if record.get("judge_result_source") == "external_hash_bound":
            return LEVEL_COEFFICIENT.get(record.get(level_key))
        return None

    for task_id in sorted(left_tasks):
        left, right = left_tasks[task_id], right_tasks[task_id]
        transitions.append({
            "task_id": task_id,
            "initial_level": [left.get("initial_official_level"),
                              right.get("initial_official_level")],
            "final_level": [left.get("official_level"), right.get("official_level")],
            "initial_exclusion": [left.get("initial_judge_exclusion"),
                                  right.get("initial_judge_exclusion")],
            "final_exclusion": [left.get("judge_exclusion"),
                                right.get("judge_exclusion")],
            "initial_coefficient": [
                task_score(left, "initial_official_score", "initial_official_level"),
                task_score(right, "initial_official_score", "initial_official_level")],
            "final_coefficient": [
                task_score(left, "final_official_score", "official_level"),
                task_score(right, "final_official_score", "official_level")],
            "initial_compile": [left.get("initial_compile_passed"),
                                right.get("initial_compile_passed")],
            "repair_succeeded": [left.get("repair_succeeded"),
                                 right.get("repair_succeeded")],
        })
    return {**comparison, "metrics": deltas, "tasks": transitions}


def fmt(value, suffix=""):
    return "-" if value is None else (f"{value}{suffix}" if not isinstance(value, float)
                                      else f"{round(value, 3)}{suffix}")


def render_comparison_markdown(comparison: dict) -> str:
    """Render the two-arm total and every task's official coefficient score."""
    metrics = comparison.get("metrics") or {}

    def metric_row(label: str, key: str) -> str:
        metric = metrics.get(key) or {}
        return (f"| {label} | {fmt(metric.get('reference'))} | "
                f"{fmt(metric.get('candidate'))} | {fmt(metric.get('delta'))} |")

    lines = [
        "# Skill Off/On Official-Formula Score Comparison",
        "",
        f"- Status: `{fmt(comparison.get('status'))}`",
        f"- Controlled change: `{fmt(comparison.get('change'))}`",
        f"- Task count: {len(comparison.get('tasks') or [])}",
        "",
        "## Total scores",
        "",
        "| metric | Skill off | Skill on | on - off |",
        "| --- | ---: | ---: | ---: |",
        metric_row("Final capability score (out of 30)", "final_capability_points"),
        metric_row("Final task-set score", "final_task_set_score"),
        metric_row("Initial capability score (out of 30)", "initial_capability_points"),
        metric_row("Initial task-set score", "initial_task_set_score"),
        "",
        "> Scores use pass@1 and the official L0/L1/L2/L3 coefficients. A dash means",
        "> the required hash-bound judge result is missing or the outcome is excluded.",
        "",
        "## Per-task scores",
        "",
        "| task | off initial | off final | on initial | on final | final delta |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for task in comparison.get("tasks") or []:
        initial_levels = task.get("initial_level") or [None, None]
        final_levels = task.get("final_level") or [None, None]
        initial_exclusions = task.get("initial_exclusion") or [None, None]
        final_exclusions = task.get("final_exclusion") or [None, None]
        initial_scores = task.get("initial_coefficient") or [None, None]
        final_scores = task.get("final_coefficient") or [None, None]

        def outcome(index: int, levels: list, exclusions: list, scores: list) -> str:
            label = levels[index] or exclusions[index]
            score = scores[index]
            return f"{fmt(score)} ({fmt(label)})"

        off_final, on_final = final_scores[0], final_scores[1]
        delta = (round(on_final - off_final, 4)
                 if isinstance(off_final, (int, float))
                 and not isinstance(off_final, bool)
                 and isinstance(on_final, (int, float))
                 and not isinstance(on_final, bool) else None)
        lines.append(
            f"| {task.get('task_id')} | "
            f"{outcome(0, initial_levels, initial_exclusions, initial_scores)} | "
            f"{outcome(0, final_levels, final_exclusions, final_scores)} | "
            f"{outcome(1, initial_levels, initial_exclusions, initial_scores)} | "
            f"{outcome(1, final_levels, final_exclusions, final_scores)} | "
            f"{fmt(delta)} |")
    return "\n".join(lines) + "\n"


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
    contract = summary.get("experiment_contract") or {}
    skill = contract.get("skill") or {}
    def token_display(key):
        return fmt(totals.get(key))
    lines = [
        "# Fodex Batch Evaluation Report",
        "",
        f"- Generated: {summary['generated_at']}",
        f"- Runner: `{summary['runner']}`",
        f"- Tasks dir: `{summary['tasks_dir']}`  Filter: `{fmt(summary.get('filter'))}`",
        f"- Model: `{fmt(summary.get('model'))}`",
        f"- Experiment contract: `{fmt(contract.get('contract_sha256'))}`  "
        f"Skill: `{fmt(skill.get('mode'))}` / `{fmt(skill.get('content_sha256'))}`",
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
        f"| final coefficient sum / task-set score / total score (30) | {fmt(totals.get('final_coefficient_sum'))} / {fmt(totals.get('final_task_set_score'))} / {fmt(totals.get('final_capability_points'))} |",
        f"| initial coefficient sum / task-set score / total score (30) | {fmt(totals.get('initial_coefficient_sum'))} / {fmt(totals.get('initial_task_set_score'))} / {fmt(totals.get('initial_capability_points'))} |",
        f"| final judged / environment-excluded / unknown | {totals.get('final_scored_tasks', 0)} / {totals.get('final_excluded_tasks', 0)} / {totals.get('final_unknown_judge_tasks', 0)} |",
        f"| initial / final L3 (null = judge evidence incomplete) | {fmt(totals.get('initial_l3'))} / {fmt(totals.get('final_l3'))} |",
        f"| initial compile passed / all / known | {totals.get('initial_compile_passed', 0)} / {totals['tasks']} / {totals.get('initial_compile_known', 0)} |",
        f"| repair triggered / succeeded / known outcome | {totals.get('repair_triggered_tasks', 0)} / {totals.get('repair_succeeded_tasks', 0)} / {totals.get('repair_outcome_known_tasks', 0)} |",
        f"| invalid candidate responses / duplicate candidates | {totals.get('invalid_candidate_response_calls', 0)} / {totals.get('duplicate_candidates', 0)} |",
        f"| model elapsed s / missing calls | {fmt(totals.get('llm_elapsed_s'))} / {totals.get('llm_elapsed_missing_calls', 0)} |",
        f"| failure owners | {json.dumps(totals.get('failure_counts', {}), ensure_ascii=False)} |",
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
        "> The primary score uses the official L0/L1/L2/L3 coefficients and pass@1.",
        "> It stays null until every task has a hash-bound judge outcome; official",
        "> environment failures are excluded from the denominator. A local equivalent",
        "> judge does not turn this report into a formal competition result.",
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
        "| task | status | initial/final outcome | initial/final individual score | compile | repair | wall s | context chars / est. input | tokens in/out | solution B | sha256 |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for record in summary["tasks"]:
        sha = str(record.get("solution_sha256") or "")[:12] or "-"
        lines.append(
            f"| {record['task_id']} | {fmt(record.get('status'))} | "
            f"{fmt(record.get('initial_official_level') or record.get('initial_judge_exclusion'))}/"
            f"{fmt(record.get('official_level') or record.get('judge_exclusion'))} | "
            f"{fmt(record.get('initial_official_score'))}/"
            f"{fmt(record.get('final_official_score'))} | "
            f"{fmt(record.get('initial_compile_passed'))} | "
            f"{fmt(record.get('repair_triggered'))}/{fmt(record.get('repair_succeeded'))} | "
            f"{fmt(record.get('wall_s'))} | {fmt(_call_context_chars(record))} / "
            f"{fmt(_call_estimated_input_tokens(record))} | "
            f"{_call_tokens(record, 'tokens_in')}/{_call_tokens(record, 'tokens_out')} | "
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
    comparison = summary.get("skill_comparison")
    if isinstance(comparison, dict):
        lines += [
            "## Frozen Skill comparison",
            "",
            f"- Status: `{fmt(comparison.get('status'))}`",
            f"- Changed dimension: `{fmt(comparison.get('change'))}`",
            f"- Reason: `{fmt(comparison.get('reason'))}`",
            "",
            "| metric | reference | candidate | delta |",
            "| --- | ---: | ---: | ---: |",
        ]
        for name, values in comparison.get("metrics", {}).items():
            lines.append(
                f"| {name} | {fmt(values.get('reference'))} | "
                f"{fmt(values.get('candidate'))} | {fmt(values.get('delta'))} |")
        lines.append("")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").partition("\n")[0])
    parser.add_argument("--tasks-dir", type=Path, default=None)
    parser.add_argument("--runner", type=Path, default=Path("./run.sh"))
    parser.add_argument("--output-dir", type=Path, default=None)
    parser.add_argument("--filter", default=None, help="regex on task directory name")
    parser.add_argument("--max-tasks", type=int, default=None)
    parser.add_argument("--timeout-per-task", type=float, default=default_runner_timeout())
    parser.add_argument(
        "--strict-experiment", action="store_true",
        help="require every frozen Skill-ablation setting to be explicit")
    parser.add_argument(
        "--judge-results", type=Path, default=None,
        help="external hash-bound initial/final L-level results to import")
    parser.add_argument(
        "--compare-summary", type=Path, default=None,
        help="reference summary.json; refuse the run unless only Skill differs")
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
    if args.timeout_per_task <= 0:
        parser.error("--timeout-per-task must be positive")
    if (not args.collect_only
            and os.environ.get("FODEX_VIVADO_BACKEND", "native") != "native"):
        parser.error("new runs require FODEX_VIVADO_BACKEND=native; "
                     "use --collect-only to inspect archived runs")
    try:
        judge_results = load_judge_results(args.judge_results)
    except ValueError as exc:
        parser.error(str(exc))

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
        "experience_review_root": (str(args.experience_review_root)
                                   if args.experience_review_root else None),
    }

    if args.collect_only:
        # 这里只汇总已经保存的结果，不重新跑题；读取文件时使用保存它的 UTF-8 编码。
        if not output_dir.is_dir():
            raise SystemExit(f"output dir not found: {output_dir}")
        runner = None
        if (output_dir / "summary.json").is_file():
            previous_summary = json.loads(
                (output_dir / "summary.json").read_text(encoding="utf-8"))
            tasks = [Path(entry["task_dir"])
                     for entry in previous_summary.get("tasks", [])]
            if previous_summary.get("experiment_contract") is not None:
                meta["experiment_contract"] = previous_summary["experiment_contract"]
        else:
            tasks = [path.parent for path in output_dir.glob("*/execution.json")]
    else:
        runner = args.runner.resolve()
        if not runner.is_file():
            raise SystemExit(f"runner not found: {runner}")
        meta["runner"] = str(runner)
        if not args.tasks_dir:
            raise SystemExit("--tasks-dir is required unless --collect-only")
        tasks = discover_tasks(args.tasks_dir, args.filter, args.max_tasks)
        try:
            meta["experiment_contract"] = build_experiment_contract(
                tasks, runner, args.timeout_per_task, dict(os.environ),
                strict=args.strict_experiment)
            meta['model'] = meta['experiment_contract']['model']['name']
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        if args.compare_summary:
            reference = _read_json(args.compare_summary)
            try:
                compare_experiment_contracts(
                    reference.get("experiment_contract") if isinstance(reference, dict) else None,
                    meta["experiment_contract"])
            except ValueError as exc:
                parser.error(str(exc))
        output_dir.mkdir(parents=True, exist_ok=True)
        contract_path = output_dir / "experiment-contract.json"
        if contract_path.exists():
            parser.error(f"refusing to replace existing experiment contract: {contract_path}")
        atomic_write_text(
            contract_path,
            json.dumps(meta["experiment_contract"], ensure_ascii=False, indent=2))
        print(f"[batch] {len(tasks)} task(s) -> {output_dir} (runner={runner.name}, "
              f"timeout={args.timeout_per_task}s, model={meta['model']})", flush=True)

    unknown_judge_tasks = sorted(set(judge_results) - {task.name for task in tasks})
    if unknown_judge_tasks:
        parser.error("judge results contain unknown tasks: " + ", ".join(unknown_judge_tasks))

    records = []
    runner_environment = dict(os.environ)
    runner_environment["FODEX_EXPERIENCE_REVIEW_ROOT"] = str(
        Path(args.experience_review_root).expanduser().resolve())
    for index, task_dir in enumerate(tasks, 1):
        if args.collect_only:
            print(f"[{index}/{len(tasks)}] collect {task_dir.name} ... ", end="", flush=True)
            record = collect_task(task_dir, output_dir, judge_results)
        else:
            print(f"[{index}/{len(tasks)}] {task_dir.name} ... ", end="", flush=True)
            try:
                assert runner is not None  # 执行分支已在前面解析运行入口。
                record = evaluate_task(
                    task_dir, output_dir, runner, args.timeout_per_task,
                    runner_environment, judge_results)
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
    comparison_failed = False
    if args.compare_summary:
        reference = _read_json(args.compare_summary)
        try:
            summary["skill_comparison"] = compare_summaries(reference, summary)
        except ValueError as exc:
            comparison_failed = True
            summary["skill_comparison"] = {
                "schema_version": 1,
                "status": "not_comparable",
                "reason": str(exc),
            }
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
    grading_manifest = {
        "schema_version": 2,
        "task_set_sha256": ((summary.get("experiment_contract") or {})
                            .get("tasks", {}).get("set_sha256")),
        "official_scoring": {
            "levels": LEVEL_COEFFICIENT,
            "environment_exclusions": sorted(JUDGE_EXCLUSIONS),
            "task_set_score": "sum(scored coefficients) / scored task count",
            "capability_points": "30 * task_set_score",
            "counted_sample": "pass@1",
        },
        "tasks": [{
            "task_id": record["task_id"],
            "prompt_sha256": _optional_sha256_file(
                Path(record["task_dir"]) / "prompt.txt"),
            "initial_candidate_sha256": record.get("initial_candidate_sha256"),
            "initial_candidate_ref": record.get("initial_candidate_ref"),
            "final_solution_sha256": record.get("solution_sha256"),
            "final_solution_ref": str(
                Path(summary["output_dir"]) / record["task_id"] / "out" / "solution.v"),
        } for record in records],
        "instructions": (
            "Copy this file and, for each phase, add either *_level (L0-L3) or "
            "*_exclusion (LICENSE_ERROR, PART_NOT_LICENSED, FIXTURE_ERROR). Pass it "
            "with --judge-results --collect-only. Do not change hashes."),
    }
    atomic_write_text(output_dir / "grading-manifest.json",
                      json.dumps(grading_manifest, ensure_ascii=False, indent=2))
    if isinstance(summary.get("skill_comparison"), dict):
        atomic_write_text(
            output_dir / "skill-comparison.json",
            json.dumps(summary["skill_comparison"], ensure_ascii=False, indent=2))
        atomic_write_text(
            output_dir / "skill-comparison.md",
            render_comparison_markdown(summary["skill_comparison"]))
    totals = summary["totals"]
    print(f"[batch] done: generated {totals['generated']}/{totals['tasks']}, "
          f"tokens in/out={totals['tokens_in']}/{totals['tokens_out']} "
          f"(known-only {totals['known_tokens_in']}/{totals['known_tokens_out']}), "
          f"wall total={totals['wall_s_total']}s", flush=True)
    print(f"[batch] report: {output_dir / 'report.md'}", flush=True)
    return 0 if (not collection_failed and not comparison_failed and totals["error"] == 0
                 and totals["timeout"] == 0 and totals["unconfirmed"] == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
