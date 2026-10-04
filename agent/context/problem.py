"""Compact model-facing projection of an archived ProblemDefinition."""

from __future__ import annotations

import re


_PORT_FIELDS = ("name", "direction", "width", "signed")
_REQUIREMENT_ID = re.compile(r"R[1-9][0-9]*")


def requirement_line_map(problem: dict) -> dict[str, int]:
    """Validate and return the archived requirement-to-source-line index."""
    if not isinstance(problem, dict):
        raise ValueError("problem definition must be an object")
    requirements = problem.get("requirements")
    if not isinstance(requirements, list):
        raise ValueError("problem definition has malformed requirements")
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


def model_problem_view(problem: dict, *, explicit_interface: bool = False) -> dict:
    """Keep only call-specific data not recoverable from the supplied inputs."""
    if not isinstance(problem, dict):
        raise ValueError("problem definition must be an object")
    if not isinstance(explicit_interface, bool):
        raise ValueError("explicit_interface must be a boolean")
    design_top = problem.get("design_top")
    ports = problem.get("ports")
    ambiguities = problem.get("ambiguities", [])
    if (not isinstance(design_top, dict) or not isinstance(ports, list)
            or not isinstance(ambiguities, list)):
        raise ValueError("problem definition has malformed model-facing fields")

    view = {}
    if not explicit_interface:
        top = design_top.get("name")
        if isinstance(top, str) and top:
            view["top"] = top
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
