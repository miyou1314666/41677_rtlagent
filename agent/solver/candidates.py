"""Recover RTL containers; syntax and behavior remain the existing checks' job."""

from dataclasses import dataclass
import re
from typing import Literal

from agent.verification.rtl import code_tokens


_UNITS = "module|package|interface|program|primitive|checker|config"
_UNIT = re.compile(r"(?<![\w$])(?:" + _UNITS + r"|end(?:" + _UNITS + r"))(?![\w$])")
_FENCE = re.compile(r"```(?P<language>[A-Za-z][\w+-]*)?[ \t]*(?:\r?\n|$)")
_SUPPORT = re.compile(
    r"(?m)^[ \t]*(?:`[A-Za-z_]\w*|import\b|typedef\b|function\b|task\b|"
    r"class\b|extern\b|parameter\b|localparam\b|wire\b|logic\b|reg\b|\(\*)")
_LABEL = re.compile(r"\s*:\s*(?:[A-Za-z_][\w$]*|\\[^\s]+)")
_DECLARATION = re.compile(r"\s+(?:(?:automatic|static)\s+)?(?:[A-Za-z_][\w$]*|\\[^\s]+)\s*(?=[#(;]|$)")


@dataclass(frozen=True)
class CandidateExtraction:
    """Only complete results expose source; a draft has never undergone checks."""

    source: str
    response_format: str
    status: Literal["complete", "partial", "empty"] = "complete"
    draft: str = ""
    reason: str = ""


def _empty(reason: str) -> CandidateExtraction:
    return CandidateExtraction("", "invalid", "empty", reason=reason)


def _fragment(text: str, opened: list[str]) -> tuple[str, list[str], bool]:
    """Trim exterior prose and track RTL boundaries in one lexical scan."""
    clean = code_tokens(text)
    # A macro's body does not declare a unit until the compiler expands it.
    unit_view = re.sub(r"(?m)^[ \t]*`define\b(?:[^\r\n]*\\\r?\n)*[^\r\n]*",
                       lambda m: re.sub(r"[^\r\n]", " ", m[0]), clean)
    tokens = [token for token in _UNIT.finditer(unit_view)
              if token[0].startswith("end") or _DECLARATION.match(clean, token.end())
              or _DECLARATION.match(text, token.end())]
    support = _SUPPORT.search(clean)
    starts = [t.start() for t in tokens if not t[0].startswith("end")]
    if support:
        starts.append(support.start())
    if not starts and not opened:
        return "", opened, False
    start = 0 if opened else min(starts)
    if not clean[:start].strip():
        start = 0
    opened, has_module, boundary = list(opened), False, None
    for token in tokens:
        if token.start() < start:
            continue
        if not token[0].startswith("end"):
            opened.append(token[0])
            has_module |= token[0] == "module"
        else:
            boundary = token.end()
            if opened and token[0] == "end" + opened[-1]:
                opened.pop()
    end = len(text)
    if boundary is not None and not opened:
        label = _LABEL.match(text, boundary)
        if label:
            boundary = label.end()
        tail = clean[boundary:]
        if tail.strip() and not _SUPPORT.search(tail):
            end = boundary
    return text[start:end], opened, has_module


def extract_candidate(content: str) -> CandidateExtraction:
    """Classify complete / partial / empty without inventing code or applying patches."""
    if not isinstance(content, str):
        raise ValueError("the model response must be text")
    # Explicit leading reasoning is prose, so unmatched RTL quotes/comments in
    # it must not mask the answer boundary. Lexical masking starts after it.
    if re.match(r"\s*<think\s*>", content, re.I):
        boundary = re.search(r"</think\s*>", content, re.I)
        if boundary is None:
            return _empty("No final RTL answer after the reasoning region.")
        content = content[boundary.end():]
    clean = code_tokens(content)
    reasoning_ends = list(re.finditer(r"</think\s*>", clean, re.I))
    if reasoning_ends:
        content = content[reasoning_ends[-1].end():]
        clean = code_tokens(content)
    elif re.search(r"<think\s*>", clean, re.I):
        return _empty("No final RTL answer after the reasoning region.")
    if re.search(r"(?m)^\s*```diff\b|^--- |^\+\+\+ |^@@ ", clean):
        return _empty("Return the complete corrected RTL in one verilog code block.")

    # Fences delimit text; missing/extra fences do not determine RTL completeness.
    pieces, cursor = [], 0
    for fence in _FENCE.finditer(clean):
        if (fence["language"] or "").lower() not in ("", "verilog", "systemverilog", "sv"):
            return _empty("Return only RTL, without other language blocks.")
        pieces.append(content[cursor:fence.start()])
        cursor = fence.end()
    pieces.append(content[cursor:])
    fragments, opened, has_module = [], [], False
    for piece in pieces:
        if not piece.strip():
            continue
        fragment, opened, found_module = _fragment(piece, opened)
        has_module |= found_module
        if fragment.strip():
            fragments.append(fragment)
    source = "\n\n".join(fragments).strip()
    if not has_module:
        return _empty("No RTL module was found. Return complete RTL for the specification.")
    source += "\n"
    if opened:
        return CandidateExtraction("", "partial_rtl", "partial", draft=source,
                                   reason="Unclosed RTL unit(s): " + ", ".join(opened) + ".")
    return CandidateExtraction(source, "full_rtl")
