"""Read bounded result views without turning process completion into correctness."""
from __future__ import annotations

import json
from pathlib import Path

from fodex_trylo.workspace import JobWorkspace


MAX_VIEW_BYTES = 1_000_000


def read_progress(job_dir: Path) -> dict:
    """Expose only event metadata from a bounded trace tail, never model/log bodies."""
    path = job_dir / "output" / "trace.jsonl"
    try:
        with path.open("rb") as stream:
            stream.seek(0, 2)
            size = stream.tell()
            start = max(0, size - 65536)
            stream.seek(start)
            lines = stream.read(65536).splitlines()
        if start:
            lines = lines[1:]
        for line in reversed(lines):
            try:
                event = json.loads(line)
            except (ValueError, UnicodeError):
                continue
            if not isinstance(event, dict):
                continue
            result = {}
            for key in ("tool", "event"):
                value = event.get(key)
                if isinstance(value, str) and len(value) <= 80 and all(
                    char.isascii() and (char.isalnum() or char in "_-.:") for char in value
                ):
                    result[key] = value
            if type(event.get("seq")) is int:
                result["sequence"] = event["seq"]
            if type(event.get("ts")) in (int, float):
                result["event_epoch"] = event["ts"]
            if result:
                return result
    except OSError:
        pass
    return {}


def read_outcome(job_dir: Path) -> dict:
    """Return a display view; original source and reports remain untouched."""
    workspace = JobWorkspace(job_dir)
    result = {
        "solution": "",
        "stop_reason": None,
        "verification": None,
        "unverified_publication": None,
        "candidate_available": False,
        "functional_correctness": "not_verified",
    }
    try:
        if workspace.solution.is_file():
            if workspace.solution.stat().st_size <= MAX_VIEW_BYTES:
                result["solution"] = workspace.solution.read_text(encoding="utf-8")
            else:
                result["source_error"] = "solution.v exceeds display limit; inspect archived source"
                with workspace.solution.open(encoding="utf-8") as stream:
                    while block := stream.read(64 * 1024):
                        if block.strip():
                            result["candidate_available"] = True
                            break
    except (OSError, UnicodeError):
        result["source_error"] = "Cannot read solution.v as UTF-8"
    result["candidate_available"] = result["candidate_available"] or bool(result["solution"].strip())
    try:
        if workspace.report.is_file():
            if workspace.report.stat().st_size > MAX_VIEW_BYTES:
                result["report_error"] = "solve-result.json exceeds display limit; inspect archived report"
            else:
                summary = json.loads(workspace.report.read_text(encoding="utf-8"))
                if not isinstance(summary, dict):
                    raise ValueError("Result report must be an object")
                for name in ("stop_reason", "verification", "unverified_publication"):
                    result[name] = summary.get(name)
    except (OSError, ValueError, UnicodeError):
        result["report_error"] = "Invalid solve-result.json"
    return result
