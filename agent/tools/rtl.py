"""Conservative RTL text checks, explicitly not a Verilog parser or simulator."""

import re
from typing import NamedTuple

from agent.tools.types import ToolResult


IDENT = r"[A-Za-z_][A-Za-z0-9_$]*"


# 剔除 Verilog 单行与多行注释（保留字符串字面量内容）
def strip_comments(text: str) -> str:
    # Preserve quoted strings so comment markers inside strings remain literal.
    return re.sub(r'"(?:\\.|[^"\\])*"|//[^\n]*|/\*.*?\*/',
                  lambda m: m[0] if m[0].startswith('"') else " ", text, flags=re.S)


# 注释、字符串或转义名称里写着 module、$fopen 等词，不代表代码真的使用了这些语句。
# 检查前把这些内容换成同样长度的空格，保留原来的行号和位置；保存、编译仍用原代码。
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


# 解析已支持的 ANSI 声明，保留公开接口的位序与有符号属性。
class _Port(NamedTuple):
    direction: str
    packed_range: tuple[int, int] | None
    signed: bool

    @property
    def width(self) -> int:
        return (abs(self.packed_range[0] - self.packed_range[1]) + 1
                if self.packed_range is not None else 1)


def module_ports(code: str, top: str) -> dict[str, _Port] | None:
    """Simple ANSI ports only. Symbolic ranges/non-ANSI remain unknown."""
    clean = code_tokens(code)
    match = re.search(r"\bmodule\s+" + re.escape(top) + r"\s*\((.*?)\)\s*;", clean, re.S)
    if not match:
        return None
    ports = {}
    declaration = None
    if not match[1].strip():
        return ports
    for entry in match[1].split(","):
        item = entry.strip()
        declared = re.match(r"(input|output|inout)\b", item)
        if declared:
            item = item[declared.end():].strip()
        if declared is None and declaration is None:
            return None
        qualifiers = re.match(
            r"(?:(?:wire\b\s*(?:logic\b\s*)?|(?:reg|logic)\b\s*))?"
            r"(?:(signed|unsigned)\b\s*)?", item)
        assert qualifiers is not None  # 此正则允许空的类型限定前缀，必定匹配。
        signed = qualifiers[1] == "signed"
        item = item[qualifiers.end():].strip()
        rng = re.match(r"\[\s*(\d+)\s*:\s*(\d+)\s*\]", item)
        packed_range = (int(rng[1]), int(rng[2])) if rng else None
        if rng:
            item = item[rng.end():].strip()
        # 例如 input signed [7:0] a, b：b 沿用 a 的输入方向、8 位宽度和有符号类型。
        # 如果 b 前面写了新的类型或范围，就要重新判断，不能直接复制 a 的全部属性。
        # 规则依据：IEEE 1800-2017 23.2.2.3。
        if declared or qualifiers.end() or rng:
            if declared:
                direction = declared[1]
            else:
                assert declaration is not None  # 缺少方向且不能继承的声明已在前面拒绝。
                direction = declaration.direction
            declaration = _Port(direction, packed_range, signed)
        if not re.fullmatch(IDENT, item) or item in ports:
            return None
        ports[item] = declaration
    return ports


# 端口接口一致性检查：比对生成的代码端口与题目规格要求是否吻合
def prompt_ports(prompt: str) -> list[dict] | None:
    """Read a complete simple specification port list; do not certify partial rows."""
    rows = re.findall(r"^\s*-\s*(input|output|inout)\s+(" + IDENT +
                      r")\s*,?\s*(?:\(\s*(\d+)\s*(?:bits?|位)\s*\))?\s*$", prompt, re.M)
    lines = re.findall(r"^\s*-\s*(?:input|output|inout)\b.*$", prompt, re.M)
    if not rows or len(rows) != len(lines) or len({r[1] for r in rows}) != len(rows):
        return None
    # Prose lists carry name/direction/width only. Consumers must handle signedness;
    # interface checking below deliberately ignores this default for prose comparisons.
    return [{"name": name, "direction": direction, "width": int(width or 1), "signed": False}
            for direction, name, width in rows]


def check_interface(code: str, prompt: str, interface: str, top: str) -> ToolResult:
    clean = code_tokens(code)
    if not re.search(r"\bmodule\s+" + re.escape(top) + r"\b", clean):
        return ToolResult("failed", f"Required module {top} is missing", True)
    actual = module_ports(code, top)
    advisory = not interface.strip()
    if advisory:
        rows = prompt_ports(prompt)
        expected = ({p["name"]: (p["direction"], p["width"]) for p in rows}
                    if rows is not None else None)
    else:
        expected = module_ports(interface, top)
    if expected is None or actual is None:
        # 这里看不懂参数化位宽等复杂写法时，留给后续编译、展开检查，不直接判代码错误。
        return ToolResult("unknown", "Port syntax not fully supported by textual check; requires elaboration")
    if advisory:
        # 题面表格只写了端口名、方向和位宽，就只检查这三项。
        # 只有题目给出了完整端口声明，才进一步检查 [7:0]/[0:7] 和 signed 是否一致。
        actual = {name: (port.direction, port.width) for name, port in actual.items()}
    if expected == actual:
        return ToolResult("passed", "Textual port check matches; functional behavior unverified",
                          evidence={"source": "prompt_advisory" if advisory else "interface"})
    detail = f"Expected ports {expected}; observed {actual}"
    if advisory:
        return ToolResult("unknown", "Advisory prompt mismatch; inspect prose for typos. " + detail)
    return ToolResult("failed", detail, True)
