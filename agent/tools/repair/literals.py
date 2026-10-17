"""Pure repair for compiler-invalid decimal sized negative literals."""

from dataclasses import dataclass
import re

from agent.tools.rtl import code_tokens


VERSION = "rtl-negative-literal-repair-v1"
_INVALID_DECIMAL = re.compile(
    r"\b(?P<width>\d+)\s*'\s*(?P<signed>[sS]?)"
    r"(?P<base>[dD])\s*-\s*(?P<magnitude>\d+)")


@dataclass(frozen=True)
class LiteralRepair:
    """A proposed complete child, never a claim that verification passed."""

    source: str | None = None
    edits: tuple[dict, ...] = ()
    reason: str = "unsupported diagnostic or literal"


def repair_negative_decimal_literals(source: str) -> LiteralRepair:
    """Move unary minus before every invalid decimal sized literal.

    The transform is intentionally limited to the exact lexical form rejected by
    the static gate. It masks comments and strings, makes all matching edits in
    one child, and widens the positive magnitude before negation when the original
    signed width cannot represent it.
    """
    clean = code_tokens(source)
    edits = []
    for match in _INVALID_DECIMAL.finditer(clean):
        width = int(match["width"])
        magnitude = int(match["magnitude"])
        replacement_width = (
            width + 1 if magnitude >= (1 << max(0, width - 1)) else width)
        replacement = f"-{replacement_width}'sd{magnitude}"
        edits.append({
            "start": match.start(), "end": match.end(),
            "replacement": replacement,
            "operation": "normalize_negative_decimal_literal",
        })
    if not edits:
        return LiteralRepair()
    repaired = source
    for edit in reversed(edits):
        repaired = (repaired[:edit["start"]] + edit["replacement"]
                    + repaired[edit["end"]:])
    return LiteralRepair(
        repaired, tuple(edits),
        "proposed negative-literal repair; fresh verification required")
