"""Bounded source-scope evidence for existing compiler diagnostics, not a gate."""

import hashlib
import re

from agent.tools.rtl import code_tokens


_PAIRS = {
    "module": "endmodule", "begin": "end", "case": "endcase",
    "casex": "endcase", "casez": "endcase", "generate": "endgenerate",
    "function": "endfunction", "task": "endtask", "package": "endpackage",
}
_CLOSERS = frozenset(_PAIRS.values())
_UNSUPPORTED = frozenset({
    "class", "interface", "program", "primitive", "config", "checker",
    "property", "sequence", "covergroup", "extern", "pure", "import",
    "export", "fork", "join", "join_any", "join_none", "randsequence",
    "randcase", "endclass", "endinterface", "endprogram", "endprimitive",
})


def _scan(source):
    clean = code_tokens(source)
    if re.search(r"`(?!timescale\b|default_nettype\b)", clean):
        return None
    tokens = list(re.finditer(r"[A-Za-z_$][A-Za-z0-9_$]*", clean))
    if any(token[0] in _UNSUPPORTED for token in tokens):
        return None
    stack, pairs = [], []
    for token in tokens:
        if token[0] in _PAIRS:
            stack.append(token)
        elif token[0] in _CLOSERS:
            if not stack or _PAIRS[stack[-1][0]] != token[0]:
                return clean, tokens, pairs, stack, token
            pairs.append((stack.pop(), token))
    return clean, tokens, pairs, stack, None


def _parenthesis_end(clean, start):
    depth = 0
    for position in range(start, len(clean)):
        depth += (clean[position] == "(") - (clean[position] == ")")
        if depth == 0:
            return position + 1
    return None


def _statement_boundaries(clean):
    delimiters, boundaries = [], {0}
    for position, character in enumerate(clean):
        if character in "([{":
            delimiters.append(character)
        elif character in ")]}":
            if not delimiters or {")": "(", "]": "[", "}": "{"}[character] != delimiters.pop():
                return None
        elif character == ";" and not delimiters:
            boundaries.add(position + 1)
    return None if delimiters else boundaries


def assignment_scope_feedback(source: str, line: int) -> dict | None:
    """Explain a compiler-located module assignment in a narrow, proven subset.

    This is feedback enrichment, never an acceptance gate. Any unsupported scope
    or non-block process suppresses inference, including legal single statements.
    """
    scanned = _scan(source)
    if scanned is None or type(line) is not int or line < 1:
        return None
    clean, tokens, pairs, stack, mismatch = scanned
    forbidden = {"function", "task", "generate", "package", "clocking", "assert", "assume", "cover", "bind", "specify"}
    if stack or mismatch is not None or any(token[0] in forbidden for token in tokens):
        return None
    modules = [token for token in tokens if token[0] == "module"]
    if (len(modules) != 1 or "`" in clean or re.search(r'"|/\*', clean)
            or re.search(r"\\[^\s]+", source)):
        return None
    lines = list(re.finditer(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+$", source))
    if line > len(lines):
        return None
    start_line, end_line = lines[line - 1].span()
    closed = {opening.start(): closing for opening, closing in pairs}
    processes = []
    for token in tokens:
        if not re.fullmatch(r"always(?:_(?:ff|comb|latch))?|initial|final", token[0]):
            continue
        position = token.end()
        event = re.match(r"\s*@\s*", clean[position:])
        if event:
            position += event.end()
            if clean[position:position + 1] == "(":
                position = _parenthesis_end(clean, position)
                if position is None:
                    return None
            elif clean[position:position + 1] == "*":
                position += 1
            else:
                return None
        body = re.match(r"\s*begin\b", clean[position:])
        if body is None:
            return None
        begin = position + body.end() - 5
        closer = closed.get(begin)
        if closer is None or any(start <= token.start() < end for start, _, _, end in processes):
            return None
        suffix = re.match(r"\s*:\s*[A-Za-z_][A-Za-z0-9_$]*", clean[closer.end():])
        end = closer.end() + (suffix.end() if suffix else 0)
        processes.append((token.start(), begin + 5, closer.start(), end))
    masked = list(clean)
    for start, _, _, end in processes:
        masked[start:end] = " " * (end - start)
    outside = "".join(masked)
    if re.search(r"\b(?:begin|if|else|for|case|casex|casez|while|repeat|forever|wait)\b", outside):
        return None
    header_end = outside.find(";", modules[0].end())
    module_end = closed.get(modules[0].start())
    if header_end < 0 or module_end is None:
        return None
    if _statement_boundaries(outside[modules[0].start():header_end + 1]) is None:
        return None
    body = outside[header_end + 1:module_end.start()]
    # Only a top-level semicolon starts a new module item. A semicolon inside
    # an unfinished port/expression is not evidence of a module-scope statement.
    statement_starts = _statement_boundaries(body)
    if statement_starts is None:
        return None
    for statement in re.finditer(r"[^;]*;", body):
        if statement.start() not in statement_starts or statement.end() not in statement_starts:
            continue
        assignment = re.fullmatch(r"\s*([A-Za-z_][A-Za-z0-9_$]*)\s*<=\s*([^;]+);", statement[0])
        if assignment is None or not assignment[2].strip():
            continue
        start = header_end + 1 + statement.start() + assignment.start(1)
        end = header_end + 1 + statement.end()
        if not start < end_line or not start_line < end or end - start > 600:
            continue
        # A line-only diagnostic cannot select this statement when another item
        # shares the physical line. Use unmasked process text for this check.
        if (clean[start_line:max(start_line, start)].strip()
                or clean[min(end, end_line):end_line].strip()):
            continue
        spans = [{"start": start, "end": end}]
        target = assignment[1]
        message = f"The nonblocking assignment to `{target}` is a standalone statement at module scope."
        previous = next((process for process in reversed(processes) if process[3] <= start), None)
        if previous and not clean[previous[3]:start].strip():
            process_start, header_end, closer_start, _ = previous
            if header_end - process_start <= 200 and end - closer_start <= 600:
                header = " ".join(clean[process_start:header_end].split())
                message += f" The preceding `{header}` is already closed by the shown `end`."
                spans = [{"start": process_start, "end": header_end}, {"start": closer_start, "end": end}]
        return {"kind": "module_scope_assignment", "statement_span": {"start": start, "end": end},
                "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
                "error_message": message,
                "required_change": (f"Move the complete nonblocking assignment to `{target}` into a procedural "
                                    "block that implements its update rule in Original specification. Preserve "
                                    "the required event control, reset priority and conditional branch; "
                                    "keep unrelated assignments unchanged."),
                "source_spans": spans, "excerpts": [source[span["start"]:span["end"]] for span in spans]}
    return None
