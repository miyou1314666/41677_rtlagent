"""Retrieve compact verified lessons and retain new failures as incidents."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
import uuid


DEFAULT_CATALOG = Path(__file__).resolve().parents[1] / "skill/verilog-error-memory/references/error-memory.json"
DEFAULT_INCIDENTS = Path(__file__).resolve().parent / "error-memory"
DEFAULT_LESSON_LIMIT = 3
DEFAULT_ACTION_PREVIEW_LIMIT = 3
DIAGNOSTIC_CONTEXT_LINES = 2
DIAGNOSTIC_MAX_ANCHORS = 4
DIAGNOSTIC_MAX_LINES = 20
DIAGNOSTIC_MAX_LINE_CHARS = 240
TOOL_CODE = re.compile(
    r"(?:\[(?:VRFC|XSIM|Synth|Common|Vivado_Tcl)\s+[^\]]+\]|"
    r"\b(?:VRFC|XSIM|Synth|Common|Vivado_Tcl)\s+\d+(?:-\d+)+\b)",
    re.I,
)
PRIMARY_DIAGNOSTIC = re.compile(
    r"(?:^\s*(?:ERROR|FATAL|CRITICAL WARNING)\s*:|"
    r"\bTraceback\b|\b(?:[\w.]*Error|[\w.]*Exception)\s*:|"
    r"simulation completion marker missing|wall clock timeout|"
    r"process cleanup error)",
    re.I,
)
WARNING_DIAGNOSTIC = re.compile(r"^\s*WARNING\s*:", re.I)


def diagnostic_window(text):
    """Return bounded context around the first causal diagnostics."""
    lines = text.splitlines()
    if not lines:
        return ""

    anchors = [
        index for index, line in enumerate(lines)
        if PRIMARY_DIAGNOSTIC.search(line) or TOOL_CODE.search(line)
    ]
    if not anchors:
        anchors = [
            index for index, line in enumerate(lines)
            if WARNING_DIAGNOSTIC.search(line)
        ]
    if not anchors:
        anchors = [
            index for index, line in enumerate(lines)
            if line.strip()
        ][:1]

    selected = set()
    for anchor in anchors[:DIAGNOSTIC_MAX_ANCHORS]:
        start = max(0, anchor - DIAGNOSTIC_CONTEXT_LINES)
        end = min(len(lines), anchor + DIAGNOSTIC_CONTEXT_LINES + 1)
        selected.update(range(start, end))
    indexes = sorted(selected)[:DIAGNOSTIC_MAX_LINES]

    rendered = []
    previous = None
    for index in indexes:
        if previous is not None and index > previous + 1:
            rendered.append("...")
        line = lines[index]
        if len(line) > DIAGNOSTIC_MAX_LINE_CHARS:
            line = line[:DIAGNOSTIC_MAX_LINE_CHARS - 3] + "..."
        rendered.append(line)
        previous = index
    return "\n".join(rendered).strip()


def _load_catalog(catalog_path):
    return json.loads(Path(catalog_path).read_text(encoding="utf-8"))


def _rank_lessons(text, stage, catalog_path):
    """Return matching lessons in deterministic evidence-strength order."""
    normalized = text.casefold()
    ranked = []
    for lesson in _load_catalog(catalog_path)["lessons"]:
        lesson_stage = lesson.get("stage")
        if lesson_stage not in (None, stage):
            continue
        matched = [
            keyword for keyword in lesson["keywords"]
            if keyword.casefold() in normalized
        ]
        if not matched:
            continue
        code_matches = sum(
            bool(TOOL_CODE.fullmatch(keyword.strip())) for keyword in matched
        )
        score = (
            code_matches,
            len(matched),
            sum(len(keyword) for keyword in matched),
            int(lesson_stage == stage),
        )
        ranked.append((score, lesson["id"], lesson, matched))
    ranked.sort(key=lambda item: item[1])
    ranked.sort(key=lambda item: item[0], reverse=True)
    return ranked


def _lesson_summary(lesson, matched_keywords):
    """Keep diagnosis value while omitting full verification history."""
    actions = lesson.get("actions", [])
    summary = {
        "id": lesson["id"],
        "matched_keywords": matched_keywords,
        "cause": lesson.get("cause"),
        "actions": actions[:DEFAULT_ACTION_PREVIEW_LIMIT],
        "total_actions": len(actions),
        "actions_truncated": len(actions) > DEFAULT_ACTION_PREVIEW_LIMIT,
        "verification_available": bool(lesson.get("verification")),
    }
    if lesson.get("stage"):
        summary["stage"] = lesson["stage"]
    if lesson.get("limitations"):
        summary["limitations"] = lesson["limitations"]
    return summary


def search_lessons(
        text, stage, catalog_path=DEFAULT_CATALOG, limit=DEFAULT_LESSON_LIMIT):
    """Search without creating an incident and return only top-K summaries."""
    if limit < 1:
        raise ValueError("lesson limit must be at least 1")
    ranked = _rank_lessons(text, stage, catalog_path)
    selected = ranked[:limit]
    return {
        "stage": stage,
        "matched_lesson_ids": [item[2]["id"] for item in selected],
        "total_lesson_matches": len(ranked),
        "lessons_truncated": len(ranked) > len(selected),
        "lesson_summaries": [
            _lesson_summary(item[2], item[3]) for item in selected
        ],
    }


def get_lesson(lesson_id, catalog_path=DEFAULT_CATALOG):
    """Return one complete lesson for an explicitly selected candidate."""
    for lesson in _load_catalog(catalog_path)["lessons"]:
        if lesson["id"] == lesson_id:
            return lesson
    raise KeyError(f"unknown lesson id: {lesson_id}")


def _failure_text(result):
    text = result.get("error", "")
    evidence_log = None
    if result["stages"]:
        last = result["stages"][-1]
        evidence_log = last["log"]
        text += "\n" + Path(evidence_log).read_text(
            encoding="utf-8", errors="replace"
        )
        if (result.get("current_stage") == "simulate"
                and not last.get("marker_found", True)):
            text += "\nsimulation completion marker missing"
        if last.get("timed_out"):
            text += "\nwall clock timeout"
        if last.get("cleanup_error"):
            text += "\nprocess cleanup error: " + last["cleanup_error"]
    return text, evidence_log


def consult_error_memory(
        result,
        catalog_path=DEFAULT_CATALOG,
        incidents_dir=DEFAULT_INCIDENTS,
        lesson_limit=DEFAULT_LESSON_LIMIT):
    if result["success"]:
        return

    stage = result.get("current_stage", "configuration")
    text, evidence_log = _failure_text(result)
    matches = search_lessons(text, stage, catalog_path, lesson_limit)
    keywords = sorted({
        keyword.casefold()
        for lesson in matches["lesson_summaries"]
        for keyword in lesson["matched_keywords"]
    })
    diagnostic_lines = "\n".join(
        line for line in text.splitlines()
        if re.match(
            r"\s*(ERROR|FATAL|CRITICAL WARNING|WARNING)\s*:", line, re.I
        )
    )
    codes = [code.casefold() for code in TOOL_CODE.findall(diagnostic_lines)]
    keywords = sorted(set(keywords + codes))
    if not keywords:
        keywords = [stage, "unclassified_failure"]

    folder = Path(incidents_dir)
    folder.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    path = folder / (
        f"incident-{now.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}.json"
    )
    incident = {
        "time_utc": now.isoformat(),
        "stage": stage,
        "keywords": keywords,
        "matched_lessons": matches["matched_lesson_ids"],
        "resolution_status": "unreviewed",
        "error": result.get("error"),
        "result_file": result["result_file"],
        "evidence_log": evidence_log,
        "diagnostic_window": diagnostic_window(text),
    }
    if result.get("test_context"):
        incident["test_context"] = result["test_context"]
    path.write_text(
        json.dumps(incident, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    result["error_memory"] = {
        "catalog": str(catalog_path),
        "incident": str(path),
        "keywords": keywords,
        **matches,
    }


def remember_failure(result):
    try:
        consult_error_memory(result)
    except (OSError, ValueError, KeyError) as exc:
        result["error_memory_error"] = str(exc)
    Path(result["result_file"]).write_text(
        json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Search or expand verified error experience"
    )
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    commands = parser.add_subparsers(dest="command", required=True)

    search = commands.add_parser(
        "search", help="return ranked compact lesson summaries"
    )
    search.add_argument("--stage", required=True)
    source = search.add_mutually_exclusive_group(required=True)
    source.add_argument("--text")
    source.add_argument("--log", type=Path)
    search.add_argument("--limit", type=int, default=DEFAULT_LESSON_LIMIT)

    show = commands.add_parser(
        "show", help="return one complete lesson by id"
    )
    show.add_argument("--id", required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == "search":
            query = args.text if args.text is not None else args.log.read_text(
                encoding="utf-8", errors="replace"
            )
            output = search_lessons(
                query, args.stage, args.catalog, args.limit
            )
        else:
            output = get_lesson(args.id, args.catalog)
    except (OSError, ValueError, KeyError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(output, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
