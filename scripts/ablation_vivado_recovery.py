"""Recover missing per-task Vivado evidence without resampling the model.

The Skill-ablation runner deliberately keeps model generation and verification
separate.  A candidate may stop at a deterministic static gate, however, and
older runs then have no real Vivado invocation for that task.  This module
finds only those gaps, runs the competition agent's production DUT verifier on
the last archived candidate, and stores a hash-bound evidence bundle below the
original task output.  Existing model calls and candidate artifacts are never
replaced.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import re
import shutil
import time
from typing import Callable

from agent.tools.vivado.candidate import verify_candidate


_ATTEMPT = re.compile(r"attempt_(\d+)$")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read_json(path: Path) -> dict | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def _valid_vivado_report(path: Path, expected_version: str) -> bool:
    report = _read_json(path)
    if not report or report.get("vivado_version") != expected_version:
        return False
    stages = {
        stage.get("name"): stage
        for stage in report.get("stages", [])
        if isinstance(stage, dict) and isinstance(stage.get("name"), str)
    }
    preflight = stages.get("preflight")
    compile_stage = stages.get("compile")
    if (not preflight or not compile_stage
            or preflight.get("success") is not True
            or preflight.get("returncode") != 0
            or "vivado" not in " ".join(map(str, preflight.get("command") or [])).lower()
            or "xvlog" not in " ".join(map(str, compile_stage.get("command") or [])).lower()):
        return False
    files = path.parent / "files.json"
    try:
        inventory = json.loads(files.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(inventory, list):
        return False
    recorded = {
        item.get("path"): item.get("sha256")
        for item in inventory if isinstance(item, dict)
    }
    run_root = path.parent.parent.parent.parent
    for stage in stages.values():
        if (not isinstance(stage.get("returncode"), int)
                or isinstance(stage.get("returncode"), bool)
                or not stage.get("command")):
            return False
        log = path.parent / "logs" / f"{stage['name']}.console.log"
        try:
            relative = log.relative_to(run_root).as_posix()
        except ValueError:
            return False
        if not log.is_file() or recorded.get(relative) != _sha256(log):
            return False
    return True


def task_has_vivado_evidence(task_root: Path, expected_version: str) -> bool:
    out = task_root / "out"
    return out.is_dir() and any(
        _valid_vivado_report(path, expected_version)
        for path in out.rglob("vivado-result.json")
    )


def _attempt_key(path: Path) -> tuple[int, int, str]:
    attempt = next(
        (part for part in path.parts if _ATTEMPT.fullmatch(part)), "attempt_0")
    match = _ATTEMPT.fullmatch(attempt)
    run_mtime = path.stat().st_mtime_ns
    return run_mtime, int(match.group(1)) if match else 0, path.as_posix()


def last_archived_candidate(task_root: Path) -> Path:
    candidates = [
        path for path in (task_root / "out" / "runs").glob(
            "*/attempts/attempt_*/inputs/rtl/*")
        if path.is_file() and path.suffix.lower() in (".v", ".sv")
    ]
    if not candidates:
        raise FileNotFoundError(
            f"no archived RTL candidate is available for {task_root.name}")
    return max(candidates, key=_attempt_key)


def _archive_report(*, task_root: Path, candidate: Path, report: dict,
                    recovery_id: str) -> Path:
    workdir = Path(report["workdir"]).resolve(strict=True)
    run_root = task_root / "out" / "vivado-recovery" / recovery_id
    attempt = run_root / "attempts" / "attempt_001"
    verification = attempt / "verification"
    logs = verification / "logs"
    inputs = attempt / "inputs" / "rtl"
    if run_root.exists():
        raise FileExistsError(f"refusing to replace recovery evidence: {run_root}")
    logs.mkdir(parents=True)
    inputs.mkdir(parents=True)
    archived_candidate = inputs / f"0_candidate{candidate.suffix.lower()}"
    shutil.copy2(candidate, archived_candidate)

    archived = json.loads(json.dumps(report))
    files: list[dict] = []
    for stage in archived.get("stages", []):
        if not isinstance(stage, dict) or not stage.get("name"):
            continue
        source_log = Path(stage["log"])
        if not source_log.is_absolute():
            source_log = workdir / source_log
        destination = logs / f"{stage['name']}.console.log"
        shutil.copy2(source_log, destination)
        stage["log"] = str(destination)
        files.append({
            "path": destination.relative_to(run_root).as_posix(),
            "sha256": _sha256(destination),
        })
    archived["recovery"] = {
        "kind": "missing_vivado_evidence",
        "candidate_path": str(candidate),
        "candidate_sha256": _sha256(candidate),
        "archived_candidate": archived_candidate.relative_to(run_root).as_posix(),
        "original_result_file": report.get("result_file"),
    }
    archived["result_file"] = str(verification / "vivado-result.json")
    result = verification / "vivado-result.json"
    result.write_text(
        json.dumps(archived, ensure_ascii=False, indent=2), encoding="utf-8")
    (verification / "files.json").write_text(
        json.dumps(files, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def recover_arm(
        *, arm_root: Path, task_ids: list[str], expected_version: str,
        part: str, timeout: float, vivado_root: Path | None = None,
        scratch: Path | None = None,
        verifier: Callable = verify_candidate,
        verifier_options: dict | None = None) -> dict:
    """Run real Vivado only for tasks whose retained evidence is incomplete."""
    recovered = []
    already_complete = []
    for task_id in task_ids:
        task_root = arm_root / task_id
        if task_has_vivado_evidence(task_root, expected_version):
            already_complete.append(task_id)
            continue
        candidate = last_archived_candidate(task_root)
        recovery_id = f"recovery-{time.time_ns()}"
        options = {
            "top": "TopModule",
            "timeout": timeout,
            "part": part,
            "required_version": expected_version,
        }
        if vivado_root is not None:
            options["vivado_root"] = str(vivado_root)
        if scratch is not None:
            options["scratch"] = str(scratch)
        options.update(verifier_options or {})
        outcome = verifier(candidate, **options)
        report = (outcome.evidence or {}).get("report")
        if not isinstance(report, dict):
            raise RuntimeError(
                f"Vivado recovery for {arm_root.name}/{task_id} produced no report")
        result = _archive_report(
            task_root=task_root, candidate=candidate, report=report,
            recovery_id=recovery_id)
        if not _valid_vivado_report(result, expected_version):
            raise RuntimeError(
                f"Vivado recovery evidence is incomplete for {arm_root.name}/{task_id}: "
                f"{result}")
        recovered.append({
            "task_id": task_id,
            "candidate_sha256": _sha256(candidate),
            "verifier_status": outcome.status,
            "result": str(result),
        })
    return {
        "schema_version": 1,
        "arm": arm_root.name,
        "expected_vivado_version": expected_version,
        "task_count": len(task_ids),
        "already_complete": already_complete,
        "recovered": recovered,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm-root", type=Path, required=True)
    parser.add_argument("--task-id", action="append", required=True)
    parser.add_argument("--expected-version", default="2026.1")
    parser.add_argument("--part", default="xczu3eg-sbva484-1-e")
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--backend", choices=("native", "windows"), default="native")
    parser.add_argument("--vivado-root", type=Path)
    parser.add_argument("--scratch", type=Path)
    parser.add_argument("--result", type=Path)
    args = parser.parse_args(argv)
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    verifier = verify_candidate
    scratch = args.scratch.resolve() if args.scratch else None
    if args.backend == "windows":
        from adapter.windows.bridge import verify_candidate as windows_verify_candidate
        verifier = windows_verify_candidate
        scratch = None
    result = recover_arm(
        arm_root=args.arm_root.resolve(strict=True),
        task_ids=list(dict.fromkeys(args.task_id)),
        expected_version=args.expected_version,
        part=args.part,
        timeout=args.timeout,
        vivado_root=args.vivado_root.resolve(strict=True) if args.vivado_root else None,
        scratch=scratch,
        verifier=verifier,
    )
    rendered = json.dumps(result, ensure_ascii=False, indent=2)
    if args.result:
        args.result.parent.mkdir(parents=True, exist_ok=True)
        args.result.write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
