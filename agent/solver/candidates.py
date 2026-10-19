"""Extract complete candidate RTL or safely reconstruct one from a repair patch."""

from dataclasses import dataclass
import re

from agent.verification.rtl import complete_module_text


_RTL_BLOCK = re.compile(
    r"```(?:verilog|systemverilog|sv)?\s*\r?\n(.*?)```", re.S | re.I)
_DIFF_BLOCK = re.compile(r"```diff\s*\r?\n(.*?)```", re.S | re.I)
_HUNK_HEADER = re.compile(
    r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?: .*)?$")


class CandidateResponseError(ValueError):
    """A model response cannot produce one complete, trustworthy candidate."""


@dataclass(frozen=True)
class CandidateExtraction:
    """A complete candidate plus the response representation used to obtain it."""

    source: str
    response_format: str
    patch_hunks: int = 0


# 从模型响应中提取并拼接所有 Verilog 代码块（保留辅助子模块，过滤残缺截断）
def extract_rtl(content: str) -> str:
    blocks = _RTL_BLOCK.findall(content)
    code = "\n\n".join(blocks).strip() if blocks else content.strip()
    # 过滤未闭合反引号或 module/endmodule 不匹配的残缺代码
    if "```" in code or not complete_module_text(code):
        return ""
    return code + "\n"


def _range_start(line_number: int, count: int) -> int:
    """Convert a unified-diff one-based range to a zero-based insertion index."""
    if count == 0:
        return line_number
    if line_number == 0:
        raise CandidateResponseError("a nonempty patch range cannot start at line zero")
    return line_number - 1


def _apply_unified_diff(parent: str, patch: str) -> tuple[str, int]:
    """Apply one strict, single-file unified diff without filesystem access."""
    lines = patch.strip("\r\n").splitlines()
    if len(lines) < 3 or lines[:2] != ["--- previous.sv", "+++ revised.sv"]:
        raise CandidateResponseError(
            "the diff must begin with exactly '--- previous.sv' and '+++ revised.sv'")

    original = parent.splitlines()
    rebuilt: list[str] = []
    original_cursor = 0
    index = 2
    hunks = 0
    changed = False
    while index < len(lines):
        header = _HUNK_HEADER.fullmatch(lines[index])
        if not header:
            raise CandidateResponseError("the diff contains text outside a valid hunk")
        old_start, old_count, new_start, new_count = (
            int(header.group(1)),
            int(header.group(2) or "1"),
            int(header.group(3)),
            int(header.group(4) or "1"),
        )
        source_index = _range_start(old_start, old_count)
        destination_index = _range_start(new_start, new_count)
        if source_index < original_cursor or source_index > len(original):
            raise CandidateResponseError("patch hunks overlap or address lines outside the parent")
        rebuilt.extend(original[original_cursor:source_index])
        if len(rebuilt) != destination_index:
            raise CandidateResponseError("the patch new-file range does not match prior hunks")
        original_cursor = source_index
        index += 1
        seen_old = seen_new = 0
        hunk_changed = False
        while index < len(lines) and not lines[index].startswith("@@ "):
            line = lines[index]
            if not line or line[0] not in " +-":
                raise CandidateResponseError(
                    "every patch hunk line needs a space, plus, or minus prefix")
            marker, text = line[0], line[1:]
            if marker in " -":
                if original_cursor >= len(original) or original[original_cursor] != text:
                    expected = (repr(original[original_cursor][:160])
                                if original_cursor < len(original) else "<end of parent>")
                    raise CandidateResponseError(
                        "patch context does not exactly match the archived parent "
                        f"(hunk {hunks + 1}, patch line {index + 1}, "
                        f"parent line {original_cursor + 1}); "
                        f"parent excerpt: {expected}; patch excerpt: {text[:160]!r}")
                original_cursor += 1
                seen_old += 1
            if marker in " +":
                rebuilt.append(text)
                seen_new += 1
            if marker in "+-":
                hunk_changed = True
            index += 1
        if seen_old != old_count or seen_new != new_count:
            raise CandidateResponseError(
                f"patch hunk {hunks + 1} line counts do not match its header: "
                f"declared old/new {old_count}/{new_count}, "
                f"observed {seen_old}/{seen_new}")
        if not hunk_changed:
            raise CandidateResponseError("each patch hunk must change at least one line")
        changed = True
        hunks += 1

    if not hunks or not changed:
        raise CandidateResponseError("the patch contains no changes")
    rebuilt.extend(original[original_cursor:])
    source = "\n".join(rebuilt).rstrip() + "\n"
    # Reconstructed duplicates go through the solver's shared candidate check.
    if not complete_module_text(source):
        raise CandidateResponseError("the reconstructed source is not complete RTL")
    return source, hunks


def extract_candidate(content: str, *, parent_source: str | None = None,
                      allow_patch: bool = False) -> CandidateExtraction:
    """Extract full source, or apply a strict repair diff to an archived parent.

    Patch application is limited to repair calls with an explicit parent. The
    patch never names or writes a workspace file; only the complete reconstructed
    source is allowed to cross into candidate archival and verification tools.
    """
    if not isinstance(content, str):
        raise CandidateResponseError("the model response must be text")
    diff_blocks = _DIFF_BLOCK.findall(content)
    rtl_blocks = _RTL_BLOCK.findall(content)
    if diff_blocks:
        if not allow_patch or parent_source is None:
            raise CandidateResponseError(
                "a patch is only valid for a repair with an archived parent")
        if len(diff_blocks) != 1 or rtl_blocks:
            raise CandidateResponseError(
                "return exactly one diff or one complete RTL source, not both")
        source, hunks = _apply_unified_diff(parent_source, diff_blocks[0])
        return CandidateExtraction(source, "unified_diff", hunks)

    source = extract_rtl(content)
    if not source:
        if allow_patch and parent_source is not None:
            headers = "--- previous.sv\n+++ revised.sv"
            if any(block.replace("\r\n", "\n").strip().startswith(headers)
                   for block in rtl_blocks):
                raise CandidateResponseError(
                    "a unified diff was placed in an RTL code fence; it is not complete RTL "
                    "and was not applied. Return the corrected complete source in one verilog fence")
            if content.replace("\r\n", "\n").strip().startswith(headers):
                raise CandidateResponseError(
                    "a unified diff was returned without a diff code fence and was not applied. "
                    "Return the corrected complete source in one verilog fence")
        expected = ("one fenced unified diff or one fenced complete Verilog source"
                    if allow_patch else "one fenced complete Verilog source")
        raise CandidateResponseError(f"no usable {expected} was found")
    return CandidateExtraction(source, "full_rtl")
