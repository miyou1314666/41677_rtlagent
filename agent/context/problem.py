"""Compact model-facing projection of an archived ProblemDefinition."""

from __future__ import annotations

import re


_PORT_FIELDS = ("name", "direction", "width", "signed")
_REQUIREMENT_ID = re.compile(r"R[1-9][0-9]*")


def problem_requirement_ids(problem: dict) -> tuple[str, ...]:
    """Validate and return the ordered current requirement identifiers."""
    if not isinstance(problem, dict):
        raise ValueError("problem definition must be an object")
    requirements = problem.get("requirements")
    if not isinstance(requirements, list):
        raise ValueError("problem definition has malformed requirements")
    identifiers = []
    for requirement in requirements:
        identifier = requirement.get("id") if isinstance(requirement, dict) else None
        if (not isinstance(identifier, str) or not _REQUIREMENT_ID.fullmatch(identifier)
                or identifier in identifiers):
            raise ValueError("requirements need unique IDs")
        identifiers.append(identifier)
    return tuple(identifiers)


def requirement_line_map(problem: dict) -> dict[str, int]:
    """Validate and return the archived requirement-to-source-line index."""
    if not isinstance(problem, dict):
        raise ValueError("problem definition must be an object")
    requirements = problem.get("requirements")
    problem_requirement_ids(problem)
    requirement_lines = {}
    for requirement in requirements:
        if not isinstance(requirement, dict):
            raise ValueError("problem definition contains a malformed requirement")
        identifier = requirement.get("id")
        source_line = requirement.get("source_line")
        if (not isinstance(identifier, str) or not _REQUIREMENT_ID.fullmatch(identifier)
                or identifier in requirement_lines
                or not isinstance(source_line, int) or isinstance(source_line, bool)
                or source_line < 1):
            raise ValueError("requirements need unique IDs and positive source lines")
        requirement_lines[identifier] = source_line
    return requirement_lines


def referenced_requirement_lines(
        problem: dict, requirement_ids: list[str]) -> dict[str, int]:
    """Select only source-line labels referenced by this specific model call."""
    if (not isinstance(requirement_ids, list)
            or any(not isinstance(identifier, str)
                   or not _REQUIREMENT_ID.fullmatch(identifier)
                   for identifier in requirement_ids)):
        raise ValueError("referenced requirement IDs are malformed")
    requirement_lines = requirement_line_map(problem)
    unknown = set(requirement_ids) - set(requirement_lines)
    if unknown:
        raise ValueError("referenced requirement ID is absent from the problem")
    selected = set(requirement_ids)
    return {identifier: source_line
            for identifier, source_line in requirement_lines.items()
            if identifier in selected}


def focused_requirement_ids(
        problem: dict, requirement_ids: list[str], *, discard_unknown: bool = False) -> list[str]:
    """Keep ordered, unique requirement IDs that belong to the current problem."""
    if (not isinstance(requirement_ids, list)
            or any(not isinstance(identifier, str)
                   or not _REQUIREMENT_ID.fullmatch(identifier)
                   for identifier in requirement_ids)):
        raise ValueError("referenced requirement IDs are malformed")
    known = set(problem_requirement_ids(problem))
    unknown = set(requirement_ids) - set(known)
    if unknown and not discard_unknown:
        raise ValueError("referenced requirement ID is absent from the problem")
    return list(dict.fromkeys(
        identifier for identifier in requirement_ids if identifier in known))


def requirement_annotation_ids(problem: dict, requirement_ids: list[str]) -> list[str]:
    """Avoid decorating every source line while preserving the actual ID mapping."""
    selected = focused_requirement_ids(problem, requirement_ids)
    known = set(problem_requirement_ids(problem))
    if len(known) > 1 and set(selected) == known:
        return []
    return selected


def model_problem_view(problem: dict, *, explicit_interface: bool = False) -> dict:
    """Keep only call-specific data not recoverable from the supplied inputs."""
    if not isinstance(problem, dict):
        raise ValueError("problem definition must be an object")
    if not isinstance(explicit_interface, bool):
        raise ValueError("explicit_interface must be a boolean")
    design_top = problem.get("design_top")
    ports = problem.get("ports")
    port_list = problem.get("port_list", {
        "completeness": "unconfirmed", "source": None, "basis": "not_established"})
    ambiguities = problem.get("ambiguities", [])
    if (not isinstance(design_top, dict) or not isinstance(ports, list)
            or not isinstance(port_list, dict) or not isinstance(ambiguities, list)):
        raise ValueError("problem definition has malformed model-facing fields")
    if port_list.get("completeness") not in ("complete", "unconfirmed"):
        raise ValueError("problem definition has malformed port-list completeness")

    view = {}
    if not explicit_interface:
        top = design_top.get("name")
        if isinstance(top, str) and top:
            view["top"] = top
        if port_list.get("completeness") == "complete":
            compact_ports = []
            for port in ports:
                if not isinstance(port, dict) or any(field not in port for field in _PORT_FIELDS):
                    raise ValueError("problem definition contains a malformed port")
                compact_ports.append({field: port[field] for field in _PORT_FIELDS})
            if compact_ports:
                view["ports"] = compact_ports

    assumptions = []
    for ambiguity in ambiguities:
        if not isinstance(ambiguity, dict):
            raise ValueError("problem definition contains a malformed ambiguity")
        assumption = ambiguity.get("assumption")
        if assumption not in (None, ""):
            assumptions.append({"id": ambiguity.get("id"), "assumption": assumption})
    if assumptions:
        view["assumptions"] = assumptions
    return view


def annotate_requirement_lines(prompt: str, requirement_lines: dict[str, int]) -> str:
    """Prefix referenced physical source lines while preserving all original text."""
    if not isinstance(prompt, str) or not isinstance(requirement_lines, dict):
        raise ValueError("prompt and requirement line map have invalid types")
    labels_by_line: dict[int, list[str]] = {}
    for identifier, source_line in requirement_lines.items():
        if (not isinstance(identifier, str) or not _REQUIREMENT_ID.fullmatch(identifier)
                or not isinstance(source_line, int) or isinstance(source_line, bool)
                or source_line < 1):
            raise ValueError("requirement line map is malformed")
        labels_by_line.setdefault(source_line, []).append(identifier)
    lines = prompt.splitlines(keepends=True)
    if labels_by_line and max(labels_by_line) > len(lines):
        raise ValueError("requirement source line is outside the original prompt")
    rendered = []
    for line_number, line in enumerate(lines, 1):
        labels = labels_by_line.get(line_number, [])
        prefix = "".join(f"[{identifier}]" for identifier in labels)
        rendered.append(prefix + (" " if prefix else "") + line)
    return "".join(rendered)


def annotate_referenced_requirements(prompt: str, problem: dict,
                                     requirement_ids: list[str]) -> str:
    """Label exact source spans; accept legacy line-only requirement records."""
    selected = referenced_requirement_lines(problem, requirement_ids)
    rows = {row["id"]: row for row in problem["requirements"]}
    pending = list(selected)
    while pending:
        for dependency in rows[pending.pop()].get("dependencies", []):
            if dependency not in rows:
                raise ValueError("requirement dependency is absent from the problem")
            if dependency not in selected:
                selected[dependency] = rows[dependency]["source_line"]
                pending.append(dependency)
    line_starts = []
    fenced_lines = {}
    fence = None
    fence_start = None
    offset = 0
    for number, line in enumerate(prompt.splitlines(keepends=True), 1):
        line_starts.append(offset)
        stripped = line.strip()
        if fence:
            fenced_lines[number] = fence_start
            if re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", stripped):
                fence = None
        elif opening := re.match(r"`{3,}|~{3,}", stripped):
            fence = opening[0]
            fence_start = offset
            fenced_lines[number] = offset
        offset += len(line)
    labels = {}
    block_starts = {}
    for identifier, row in rows.items():
        if identifier not in selected:
            continue
        source_line = row["source_line"]
        if source_line > len(line_starts):
            raise ValueError("requirement source line is outside the original prompt")
        span = row.get("source_span")
        if span is None:
            start = line_starts[source_line - 1]
        else:
            if not isinstance(span, dict):
                raise ValueError("requirement source span is malformed")
            start, end = span.get("start"), span.get("end")
            if (any(not isinstance(value, int) or isinstance(value, bool) for value in (start, end))
                    or not 0 <= start < end <= len(prompt)
                    or prompt[start:end] != row.get("requirement")
                    or prompt.count("\n", 0, start) + 1 != source_line):
                raise ValueError("requirement source span does not match the original prompt")
            line_start = line_starts[source_line - 1]
            if start > line_start and prompt[line_start:start].strip() == "":
                start = line_start
        # Keep references outside the block, including legacy line-only rows
        # pointing inside it. Otherwise labels become literal code or break the
        # opening fence. All source lines and indentation remain intact.
        if source_line in fenced_lines:
            start = fenced_lines[source_line]
            line_end = prompt.find("\n", start)
            block_starts[start] = "\r\n" if line_end > start and prompt[line_end - 1] == "\r" else "\n"
        labels.setdefault(start, []).append(identifier)
    rendered, cursor = [], 0
    for start, identifiers in sorted(labels.items()):
        rendered.extend((prompt[cursor:start], "".join(f"[{value}]" for value in identifiers)
                         + block_starts.get(start, " ")))
        cursor = start
    rendered.append(prompt[cursor:])
    return "".join(rendered)
