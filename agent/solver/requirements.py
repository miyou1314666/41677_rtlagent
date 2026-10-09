"""Source-grounded requirement indexing; no model calls or inferred RTL behavior."""

import re


def _sentence_spans(text: str):
    """Split prose at sentence ends, keeping formulas, quotes and clauses intact."""
    start = 0
    brackets = []
    quote = None
    for index, char in enumerate(text):
        if quote:
            if char == quote and (index == 0 or text[index - 1] != "\\"):
                quote = None
            continue
        if char in ('"', '`'):
            quote = char
        elif char in "([{":
            brackets.append(char)
        elif char in ")]}":
            if brackets:
                brackets.pop()
        elif not brackets and char in ".!?。！？":
            if char in ".!?" and index + 1 < len(text) and not text[index + 1].isspace():
                continue
            if char == "." and re.search(r"\b(?:e\.g|i\.e|etc|vs|Fig|No)\.$",
                                         text[:index + 1], re.I):
                continue
            yield start, index + 1
            start = index + 1
    if text[start:].strip():
        yield start, len(text)


def _explicit_condition(text: str) -> list[str]:
    # Only quote an explicit leading condition/scope. No boolean rewriting or
    # guessed dependencies from shared signal names or familiar circuit types.
    if not re.match(r"(?:if|when|while|unless|on|in|at|after|before)\b", text, re.I):
        return []
    depth = 0
    quote = None
    for index, char in enumerate(text):
        if quote:
            if char == quote and (index == 0 or text[index - 1] != "\\"):
                quote = None
        elif char in ('"', '`'):
            quote = char
        elif char in "([{":
            depth += 1
        elif char in ")]}":
            depth = max(0, depth - 1)
        elif not depth and char in ",:":
            return [text[:index]]
    return []


def source_requirements(prompt: str) -> list[dict]:
    """Index every nonblank source fragment, preserving tables and fenced code.

    IDs are local to this source snapshot. Offsets are zero-based Python string
    indices with an exclusive end; source_line remains one-based for old readers.
    Dependencies express only explicit table-header context, not dataflow guesses.
    """
    requirements = []
    table_header = None
    fence = None
    fence_start = 0
    offset = 0
    paragraph = []

    def close_paragraph():
        if paragraph:
            span = {"start": paragraph[0]["source_span"]["start"],
                    "end": paragraph[-1]["source_span"]["end"]}
            for row in paragraph:
                # Source layout only: membership does not inherit conditions
                # or assert behavioral/data dependencies between sentences.
                row["source_paragraph"] = dict(span)
            paragraph.clear()

    def append(start, end, kind="prose", dependencies=()):
        fragment = prompt[start:end]
        start += len(fragment) - len(fragment.lstrip())
        end -= len(fragment) - len(fragment.rstrip())
        if start >= end:
            return None
        text = prompt[start:end]
        interface = bool(re.match(r"(?:[-*]\s*)?(?:input|output|inout|module)\b", text)
                         or re.search(r"\b(?:module\s+named|(?:implement|design|write)\s+"
                                      r"(?:a\s+)?module)\b", text, re.I))
        identifier = f"R{len(requirements) + 1}"
        requirements.append({
            "id": identifier,
            "category": "evidence" if kind in ("table", "code") else
                        "interface" if interface else "behavior",
            "requirement": text, "source": "problem",
            "source_line": prompt.count("\n", 0, start) + 1,
            "source_span": {"start": start, "end": end},
            "conditions": _explicit_condition(text) if kind == "prose" else [],
            "dependencies": list(dependencies), "status": "specified",
        })
        return identifier

    for line in prompt.splitlines(keepends=True):
        stripped = line.strip()
        if fence:
            if re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + r",}\s*", stripped):
                append(fence_start, offset + len(line), "code")
                fence = None
        elif stripped.startswith(("```", "~~~")):
            close_paragraph()
            fence = re.match(r"`{3,}|~{3,}", stripped)[0]
            fence_start = offset
            table_header = None
        elif (len(re.findall(r"(?<!\|)\|(?!\|)", stripped)) >= 2
              and not re.match(r"(?:assign|module|always\w*|localparam|parameter|wire|reg|logic)\b",
                               stripped)):
            close_paragraph()
            identifier = append(offset, offset + len(line), "table",
                                [table_header] if table_header else [])
            table_header = table_header or identifier
        else:
            table_header = None
            # Unfenced RTL statements are kept whole as well; do not split a
            # declaration or assignment around real literals or member access.
            code = bool(re.match(r"(?:module|endmodule|assign|always\w*|localparam|"
                                 r"parameter|wire|reg|logic)\b", stripped))
            if code or not stripped:
                close_paragraph()
            spans = [(0, len(line))] if code else _sentence_spans(line)
            for start, end in spans:
                identifier = append(offset + start, offset + end)
                if identifier and not code:
                    paragraph.append(requirements[-1])
        offset += len(line)
    close_paragraph()
    if fence:
        append(fence_start, len(prompt), "code")
    return requirements


def bind_observation_requirements(observation: dict, problem: dict) -> None:
    """Bind only explicit diagnostic IDs or the failing public-interface scope.

    Mutates the not-yet-archived observation. Names appearing in free-form tool
    logs do not prove which behavioral requirement failed. Unresolved IDs remain
    in the archive, but cannot become dangling model-facing references.
    """
    if observation.get("cause", {}).get("owner") != "candidate":
        return
    rows = problem.get("requirements", [])
    known = {item["id"] for item in rows}
    interface_ids = [item["id"] for item in rows if item.get("category") == "interface"]
    targets = [(observation["diagnostic"], "verifier_reported")] if isinstance(
        observation.get("diagnostic"), dict) else []
    targets.extend((gate, "interface_contract") for gate in observation.get("gates", [])
                   if gate.get("name") == "interface" and gate.get("status") == "failed")
    for target, basis in targets:
        reported = target.get("requirement_ids", [])
        reported = reported if isinstance(reported, list) else []
        unresolved = [value for value in reported if not isinstance(value, str) or value not in known]
        ids = list(dict.fromkeys(value for value in reported
                                 if isinstance(value, str) and value in known))
        if basis == "interface_contract" and not reported:
            ids = interface_ids
        target["requirement_ids"] = ids
        if ids or unresolved:
            target["requirement_binding"] = {"basis": basis,
                                             "unresolved_ids": unresolved}
