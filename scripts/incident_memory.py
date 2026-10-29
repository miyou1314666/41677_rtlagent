"""Match reviewed lessons first; retain new failures without inventing a fix."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

from scripts.artifact_io import atomic_write_text


# Optional reviewed developer catalog; fault recording works without one.
DEFAULT_CATALOG = os.environ.get("FODEX_INCIDENT_CATALOG") or None
DEFAULT_INCIDENTS = Path(os.environ.get("FODEX_INCIDENTS_DIR", Path(tempfile.gettempdir()) / "fodex-incidents"))


def consult_error_memory(result, catalog_path=DEFAULT_CATALOG, incidents_dir=DEFAULT_INCIDENTS):
    if result["success"]:
        return
    catalog = (json.loads(Path(catalog_path).read_text(encoding="utf-8"))
               if catalog_path is not None else {"lessons": []})
    stage = result.get("current_stage", "configuration")
    text = result.get("error", "")
    if result["stages"]:
        last = result["stages"][-1]
        text += "\n" + Path(last["log"]).read_text(encoding="utf-8", errors="replace")
        if stage == "simulate" and not last.get("marker_found", True):
            text += "\nsimulation completion marker missing"
        if last.get("timed_out"):
            text += "\nwall clock timeout"
        if last.get("cleanup_error"):
            text += "\nprocess cleanup error: " + last["cleanup_error"]
    normalized = text.lower()
    lessons = []
    for lesson in catalog["lessons"]:
        if lesson.get("stage") not in (None, stage):
            continue
        if any(word.lower() in normalized for word in lesson["keywords"]):
            lessons.append(lesson)
    keywords = sorted({word.lower() for lesson in lessons for word in lesson["keywords"]
                       if word.lower() in normalized})
    diagnostic_lines = "\n".join(line for line in text.splitlines()
                                 if re.match(r"\s*(ERROR|FATAL|CRITICAL WARNING|WARNING)\s*:", line, re.I))
    codes = re.findall(r"\[(?:VRFC|XSIM|Synth|Common|Vivado_Tcl) [0-9-]+\]", diagnostic_lines)
    keywords = sorted(set(keywords + codes))
    if not keywords:
        keywords = [stage, "unclassified_failure"]

    folder = Path(incidents_dir)
    folder.mkdir(parents=True, exist_ok=True)
    previous = []
    for path in sorted(folder.glob("incident-*.json"), reverse=True)[:100]:
        try:
            incident = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if incident["stage"] == stage and set(keywords) & set(incident["keywords"]):
            previous.append({"path": str(path), "keywords": incident["keywords"],
                             "resolution_status": incident["resolution_status"]})
    now = datetime.now(timezone.utc)
    path = folder / f"incident-{now.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}.json"
    incident = {
        "time_utc": now.isoformat(), "stage": stage, "keywords": keywords,
        "matched_lessons": [lesson["id"] for lesson in lessons],
        "resolution_status": "unreviewed",
        "error": result.get("error"), "result_file": result["result_file"],
        "diagnostic_tail": text[-12000:],
    }
    if result.get("test_context"):
        incident["test_context"] = result["test_context"]
    atomic_write_text(path, json.dumps(incident, indent=2, ensure_ascii=False) + "\n")
    result["error_memory"] = {"catalog": str(catalog_path) if catalog_path is not None else None, "incident": str(path),
                              "keywords": keywords, "lessons": lessons,
                              "previous_incidents": previous[:5]}


def remember_failure(result):
    try:
        consult_error_memory(result)
    except (OSError, ValueError, KeyError) as exc:
        result["error_memory_error"] = str(exc)
    atomic_write_text(Path(result["result_file"]),
                      json.dumps(result, indent=2, ensure_ascii=False) + "\n")
