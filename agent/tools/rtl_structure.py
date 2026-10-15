"""Source-proven keyword nesting defects; no preprocessing or RTL rewriting."""

import hashlib
import re

from agent.tools.rtl import code_tokens, source_excerpt_span
from agent.tools.types import ToolResult


_PAIRS = {
    "module": "endmodule", "begin": "end", "case": "endcase",
    "casex": "endcase", "casez": "endcase", "generate": "endgenerate",
    "function": "endfunction", "task": "endtask", "package": "endpackage",
}
_CLOSERS = frozenset(_PAIRS.values())
_OPENERS = {closing: tuple(opening for opening, paired in _PAIRS.items()
                          if paired == closing) for closing in _CLOSERS}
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


def _opening_label(clean, token):
    """Name a literal adjacent header, without inferring an intended scope."""
    start, end = token.start(), token.end()
    if token[0] in ("case", "casex", "casez"):
        following = re.match(r"\s*\(", clean[end:])
        if following:
            end = _parenthesis_end(clean, end + following.end() - 1) or end
    elif token[0] == "begin":
        prefix = clean[:start].rstrip()
        header = re.search(r"(?<![A-Za-z0-9_$])(?:always(?:_(?:ff|comb|latch))?|initial|final|else)\s*$", prefix)
        if prefix.endswith(")"):
            depth, opening = 0, None
            for position in range(len(prefix) - 1, -1, -1):
                depth += (prefix[position] == ")") - (prefix[position] == "(")
                if depth == 0:
                    opening = position
                    break
            if opening is not None:
                header = re.search(r"(?<![A-Za-z0-9_$])(?:if|for|while|repeat|always(?:_ff)?\s*@)\s*$", prefix[:opening])
        if header:
            start = header.start()
    label = clean[start:end].strip()
    return " ".join(label.split()) if len(label) <= 200 else token[0]


def check_source_structure(source: str) -> ToolResult | None:
    """Check lexical nesting only where every recognized keyword is paired.

    A mismatched closer proves broken nesting, not the intended insertion point.
    Prototypes, assertions, fork references and preprocessing require a compiler.
    Stop at the first defect to avoid speculative recovery/cascade diagnostics.
    """
    scanned = _scan(source)
    if scanned is None:
        return None
    clean, _, pairs, stack, mismatch = scanned

    def failure(message, opening, closing, requirement):
        if opening is not None:
            unclosed = [item for item in stack if item[0] != "module"]
            chain = "; ".join(f"`{_opening_label(clean, item)}` needs `{_PAIRS[item[0]]}`"
                              for item in unclosed[-4:])
            if len(unclosed) > 1:
                label = "Innermost 4 open constructs" if len(unclosed) > 4 else "Open constructs"
                message += f" {label} (outer to inner): " + chain + "."
            recent = [pair for pair in pairs if pair[0].start() > opening.start()][-2:]
            for paired, closer in recent:
                message += (f" The existing `{closer[0]}` pairs with "
                            f"`{_opening_label(clean, paired)}` in the current source.")
        excerpts = []
        source_spans = []
        for token in (opening, closing):
            if token is not None:
                start, end = source_excerpt_span(source, token.start(), len(token[0]))
                span = {"start": start, "end": end}
                if span not in source_spans:
                    excerpts.append(source[start:end])
                    source_spans.append(span)
        requirement += (" Keep every assignment in the process and conditional branch required by "
                        "Original specification, including its clock/reset controls. Do not move "
                        "an assignment outside its process merely to balance the keywords.")
        summary = ("Error: " + message + "\nCode excerpts:\n"
                   + "\n---\n".join(excerpts) + "\nRequired change: " + requirement)
        return ToolResult("failed", summary, True, {
            "diagnostic_code": "FODEX-STATIC-STRUCTURE-001",
            "source_sha256": hashlib.sha256(source.encode("utf-8")).hexdigest(),
            "error_message": message,
            "required_change": requirement,
            "opening": opening[0] if opening is not None else None,
            "closing": closing[0] if closing is not None else None,
            "opening_span": ({"start": opening.start(), "end": opening.end()}
                             if opening is not None else None),
            "closing_span": ({"start": closing.start(), "end": closing.end()}
                             if closing is not None else None),
            "excerpts": excerpts,
            "source_spans": source_spans,
        })

    if mismatch is not None:
        word = mismatch[0]
        if not stack:
            opener_names = " / ".join(f"`{name}`" for name in _OPENERS[word])
            return failure(f"`{word}` has no matching opening keyword.", None, mismatch,
                           f"Restore a matching {opener_names} / `{word}` pair in the required scope. "
                           f"Remove `{word}` only if it is extra; otherwise restore the missing opening construct.")
        opening = stack[-1]
        expected = _PAIRS[opening[0]]
        return failure(
            f"`{word}` is reached while `{_opening_label(clean, opening)}` remains unclosed; "
            f"its `{opening[0]}` / `{expected}` pair is incomplete.", opening, mismatch,
            f"Close `{_opening_label(clean, opening)}` with `{expected}`.")
    if stack:
        opening = stack[-1]
        return failure(f"Source ends with unclosed `{opening[0]}`.", opening, None,
                       f"Close the open `{opening[0]}` with `{_PAIRS[opening[0]]}` for "
                       f"`{_opening_label(clean, opening)}`, then recheck the remaining enclosing constructs.")
    return ToolResult("passed", "Supported structural keywords are balanced; syntax and behavior unverified")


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
