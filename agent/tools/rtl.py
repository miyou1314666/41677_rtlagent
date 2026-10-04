"""Conservative RTL text checks, explicitly not a Verilog parser or simulator."""

import re

from agent.tools.types import ToolResult


IDENT = r"[A-Za-z_][A-Za-z0-9_$]*"


# 剔除 Verilog 单行与多行注释（保留字符串字面量内容）
def strip_comments(text: str) -> str:
    # Preserve quoted strings so comment markers inside strings remain literal.
    return re.sub(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/',
                  lambda m: m[0] if m[0].startswith('"') else " ", text, flags=re.S)


def code_tokens(text: str) -> str:
    """Mask non-code text for conservative keyword checks, preserving offsets.

    This is not preprocessing or parsing. Escaped identifiers are opaque tokens:
    their spelling may contain comment markers, keywords or system-task names.
    Callers needing string contents (such as a simulation pass marker) must
    inspect those separately. Never use this view as the archived RTL source.
    """
    return re.sub(r'"(?:\\[\s\S]|[^"\\])*"|//[^\r\n]*|/\*[\s\S]*?\*/|\\[^\s]+',
                  lambda match: re.sub(r"[^\r\n]", " ", match[0]), text)


# 独立性前置检查：禁止生成的 RTL 依赖外部文件或使用非综合主机操作 ($fopen, `include 等)
def check_standalone(code: str) -> ToolResult:
    """Generated DUTs must not access the host or depend on external files."""
    clean = code_tokens(code)
    denied = re.search(r"\$(?:system|fopen|fclose|fwrite|fread|readmem[bh]|writemem[bh])\b|`include\b|\bDPI\b", clean)
    if denied:
        return ToolResult("failed", "Standalone generated RTL cannot use host operations or external files", True)
    return ToolResult("passed", "No unsupported host operations or external dependencies detected")


# 解析 ANSI 风格端口签名，提取端口方向与位宽
def _ports(code: str, top: str) -> dict[str, tuple[str, int]] | None:
    """Simple ANSI ports only. Symbolic ranges/non-ANSI remain unknown."""
    clean = code_tokens(code)
    match = re.search(r"\bmodule\s+" + re.escape(top) + r"\s*\((.*?)\)\s*;", clean, re.S)
    if not match:
        return None
    ports = {}
    direction, width = None, 1
    if not match[1].strip():
        return ports
    for entry in match[1].split(","):
        item = entry.strip()
        declared = re.match(r"(input|output|inout)\b", item)
        if declared:
            direction, width = declared[1], 1
            item = item[declared.end():].strip()
        if direction is None:
            return None
        item = re.sub(r"\b(?:wire|reg|logic|signed|unsigned)\b", " ", item).strip()
        rng = re.match(r"\[\s*(\d+)\s*:\s*(\d+)\s*\]", item)
        if rng:
            width = abs(int(rng[1]) - int(rng[2])) + 1
            item = item[rng.end():].strip()
        if not re.fullmatch(IDENT, item) or item in ports:
            return None
        ports[item] = (direction, width)
    return ports


# 端口接口一致性检查：比对生成的代码端口与题目规格要求是否吻合
def check_interface(code: str, prompt: str, interface: str, top: str) -> ToolResult:
    clean = code_tokens(code)
    if not re.search(r"\bmodule\s+" + re.escape(top) + r"\b", clean):
        return ToolResult("failed", f"Required module {top} is missing", True)
    actual = _ports(code, top)
    advisory = not interface.strip()
    if advisory:
        rows = re.findall(r"^\s*-\s*(input|output|inout)\s+(" + IDENT +
                          r")\s*,?\s*(?:\(\s*(\d+)\s*(?:bits?|位)\s*\))?\s*$",
                          prompt, re.M)
        expected = {name: (direction, int(width or 1)) for direction, name, width in rows}
        # Never certify a partial parse of an apparent port list.
        lines = re.findall(r"^\s*-\s*(?:input|output|inout)\b.*$", prompt, re.M)
        if not rows or len(rows) != len(lines) or len(expected) != len(rows):
            expected = None
    else:
        expected = _ports(interface, top)
    if expected is None or actual is None:
        return ToolResult("unknown", "Port syntax not fully supported by textual check; requires elaboration")
    if expected == actual:
        return ToolResult("passed", "Textual port check matches; functional behavior unverified",
                          evidence={"source": "prompt_advisory" if advisory else "interface"})
    detail = f"Expected ports {expected}; observed {actual}"
    if advisory:
        return ToolResult("unknown", "Advisory prompt mismatch; inspect prose for typos. " + detail)
    return ToolResult("failed", detail, True)
