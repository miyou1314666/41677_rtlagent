"""Run regression tests and reject incomplete error-memory closeout."""

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import uuid

from agent.error_memory import (
    DEFAULT_CATALOG,
    DEFAULT_INCIDENTS,
    diagnostic_window,
)


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RUNS = ROOT / "runs"
TESTS_ROOT = ROOT / "tests"


def default_tests():
    """Return every maintained test module in deterministic tier/path order."""
    return tuple(".".join(path.relative_to(ROOT).with_suffix("").parts)
                 for path in sorted(TESTS_ROOT.rglob("test_*.py")))


def _has_text(value):
    return isinstance(value, str) and bool(value.strip())


def audit(incidents_dir=DEFAULT_INCIDENTS, catalog_path=DEFAULT_CATALOG,
          runs_dir=DEFAULT_RUNS):
    """Return (problems, counts); evidence content still needs human review."""
    problems = []
    counts = {"resolved": 0, "expected_fault_injection": 0, "pending": 0,
              "archived_failures": 0}
    incidents_dir = Path(incidents_dir)
    try:
        catalog = json.loads(Path(catalog_path).read_text(encoding="utf-8"))
        lessons = {item["id"]: item for item in catalog["lessons"]}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [f"shared catalog cannot be read: {exc}"], counts

    if not incidents_dir.is_dir():
        problems.append(f"{incidents_dir}: incident directory is missing")

    incident_records = {}
    for path in sorted(incidents_dir.glob("incident-*.json")):
        try:
            incident = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(incident, dict):
                raise ValueError("incident must be an object")
        except (OSError, ValueError) as exc:
            problems.append(f"{path}: invalid incident JSON: {exc}")
            continue
        incident_records[path.name] = incident
        status = incident.get("resolution_status")
        if status == "resolved":
            counts["resolved"] += 1
            lesson_id = incident.get("resolution_lesson")
            lesson = lessons.get(lesson_id) if isinstance(lesson_id, str) else None
            if lesson is None:
                problems.append(f"{path}: resolved incident needs a valid resolution_lesson")
            elif not (isinstance(lesson.get("keywords"), list) and lesson["keywords"]
                      and _has_text(lesson.get("cause"))
                      and isinstance(lesson.get("actions"), list) and lesson["actions"]
                      and _has_text(lesson.get("verification"))):
                problems.append(f"{path}: lesson {lesson_id} lacks keywords, cause, actions, or verification")
            if not any(_has_text(incident.get(key)) for key in
                       ("verified_result_file", "validation_result", "validation_evidence",
                        "validation", "verification")):
                problems.append(f"{path}: resolved incident needs fresh validation evidence")
        elif status == "expected_fault_injection":
            counts["expected_fault_injection"] += 1
            context = incident.get("test_context") or {}
            if not (context.get("intentional_fault_injection") is True
                    and _has_text(context.get("test_id"))
                    and _has_text(incident.get("classification_evidence"))
                    and _has_text(incident.get("result_file"))):
                problems.append(f"{path}: expected fault injection lacks test identity or assertion evidence")
        else:
            counts["pending"] += 1
            problems.append(f"{path}: pending incident ({status or 'missing status'})")

    runs_dir = Path(runs_dir)
    if runs_dir.exists():
        for path in sorted(runs_dir.glob("*/attempts/*/verification/vivado-result.json")):
            try:
                result = json.loads(path.read_text(encoding="utf-8"))
                if not isinstance(result, dict):
                    raise ValueError("result must be an object")
            except (OSError, ValueError) as exc:
                problems.append(f"{path}: invalid archived result: {exc}")
                continue
            if result.get("success") is not False:
                continue
            counts["archived_failures"] += 1
            link = (result.get("error_memory") or {}).get("incident")
            incident = incident_records.get(Path(link).name) if _has_text(link) else None
            if incident is None:
                problems.append(f"{path}: failed Vivado attempt has no local incident")
            elif not _has_text(result.get("result_file")) \
                    or incident.get("result_file") != result.get("result_file"):
                problems.append(f"{path}: linked incident does not match the failed result")
    return problems, counts


def run_suite(tests, incidents_dir=DEFAULT_INCIDENTS, verbose=False):
    """Log full unittest output and print a concise summary by default."""
    folder = Path(incidents_dir)
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S")
    suffix = uuid.uuid4().hex[:8]
    log = folder / f"verification-{stamp}-{suffix}.log"
    command = [sys.executable, "-B", "-m", "unittest", *tests, "-v"]
    test_count = None
    outcome_details = None
    with log.open("w", encoding="utf-8") as stream:
        stream.write(f"Command: {json.dumps(command, ensure_ascii=False)}\n\n")
        stream.flush()
        try:
            process = subprocess.Popen(command, cwd=ROOT, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True,
                                       encoding="utf-8", errors="replace",
                                       env={**os.environ, "PYTHONUNBUFFERED": "1"})
        except OSError as exc:
            returncode = 127
            runner_error = f"Could not start test runner: {exc}"
            stream.write(runner_error + "\n")
            if verbose:
                print(runner_error)
        else:
            with process.stdout:
                for line in process.stdout:
                    if verbose:
                        print(line, end="", flush=True)
                    stream.write(line)
                    stripped = line.strip()
                    count_match = re.match(r"^Ran (\d+) tests? in ", stripped)
                    if count_match:
                        test_count = int(count_match.group(1))
                    if re.match(r"^(?:OK|FAILED)(?:\s|$)", stripped):
                        outcome_details = stripped
            returncode = process.wait()
        stream.write(f"\nExit code: {returncode}\n")

    status = "PASSED" if returncode == 0 else "FAILED"
    summary = f"Test suite: {status}"
    if test_count is not None:
        summary += f"; tests={test_count}"
    if outcome_details and "(" in outcome_details:
        summary += "; " + outcome_details.split("(", 1)[1].rstrip(")")
    if returncode:
        summary += f"; exit_code={returncode}"
    print(summary)

    if returncode:
        log_text = log.read_text(encoding="utf-8", errors="replace")
        incident = {
            "time_utc": datetime.now(timezone.utc).isoformat(),
            "stage": "test_suite", "tool": "unittest", "command": command,
            "keywords": ["unittest failure"], "resolution_status": "unreviewed",
            "error": f"Test suite exited with code {returncode}",
            "evidence": str(log),
            "diagnostic_window": diagnostic_window(log_text),
        }
        path = folder / f"incident-{stamp}-{suffix}.json"
        path.write_text(json.dumps(incident, indent=2, ensure_ascii=False) + "\n",
                        encoding="utf-8")
        print(f"Test failure recorded: {path}")
    print(f"Test log: {log}")
    return returncode


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "check"),
                        help="run tests then audit, or audit existing records only")
    parser.add_argument("--incidents-dir", type=Path, default=DEFAULT_INCIDENTS)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--runs-dir", type=Path, default=DEFAULT_RUNS)
    parser.add_argument("--require-vivado", action="store_true",
                        help="fail before testing unless FODEX_TEST_VIVADO_ROOT is set")
    parser.add_argument("--verbose", action="store_true",
                        help="stream full test output in addition to saving the log")
    args = parser.parse_args(argv)
    if args.action == "check" and args.require_vivado:
        parser.error("--require-vivado only applies to run")
    if args.action == "check" and args.verbose:
        parser.error("--verbose only applies to run")
    if args.action == "run" and args.require_vivado and not os.environ.get("FODEX_TEST_VIVADO_ROOT"):
        print("FODEX_TEST_VIVADO_ROOT is required for real Vivado tests", file=sys.stderr)
        return 2
    if args.action == "run":
        tests = default_tests()
        if not tests:
            print("No tests/**/test_*.py modules found", file=sys.stderr)
            return 2
        test_code = run_suite(tests, args.incidents_dir, verbose=args.verbose)
    else:
        test_code = 0
    problems, counts = audit(args.incidents_dir, args.catalog, args.runs_dir)
    print("Closeout audit: " + ", ".join(f"{key}={value}" for key, value in counts.items()))
    for problem in problems:
        print(f"- {problem}")
    if test_code or problems:
        print("Closeout FAILED")
        return 1
    print("Closeout PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
