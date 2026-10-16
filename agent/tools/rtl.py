"""Conservative RTL text checks, explicitly not a Verilog parser or simulator."""

import hashlib
import re
from typing import Any, Iterator, NamedTuple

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


def _top_declaration(top: str) -> str:
    return (r"\bmodule\s+(?:(?:automatic|static)\s+)?" + re.escape(top)
            + r"(?=\s|[;#(])")


def module_code_view(code: str, top: str) -> str | None:
    """Isolate a flat literal module without moving source locations.

    Nested scopes and preprocessing need compiler name resolution. Unsupported
    input skips these optional checks; it is not a candidate failure.
    """
    clean = code_tokens(code)
    if _complex_module_scope(clean):
        return None
    spans: list[tuple[int, int]] = []
    start: int | None = None
    for token in re.finditer(r"\b(?:module|endmodule)\b", clean):
        if token[0] == "module":
            if start is not None:
                return None
            start = token.start()
        else:
            if start is None:
                return None
            if re.match(_top_declaration(top), clean[start:]):
                spans.append((start, token.end()))
            start = None
    if start is not None or len(spans) != 1:
        return None
    start, end = spans[0]
    body = clean[start:end]
    if re.search(r"\b(?:function|task|generate|fork)\b|\bbegin\s*:", body):
        return None
    return (re.sub(r"[^\r\n]", " ", clean[:start]) + body
            + re.sub(r"[^\r\n]", " ", clean[end:]))


def module_ports(code: str, top: str) -> dict[str, _Port] | None:
    """Simple ANSI ports only. Symbolic ranges/non-ANSI remain unknown."""
    clean = code_tokens(code)
    match = re.search(_top_declaration(top) + r"\s*\((.*?)\)\s*;", clean, re.S)
    if not match:
        return None
    return _ansi_ports(match[1])


def _ansi_ports(header: str) -> dict[str, _Port] | None:
    """Parse the existing numeric ANSI subset without inventing a module."""
    ports = {}
    declaration = None
    if not header.strip():
        return ports
    for entry in header.split(","):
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


def interface_ports(code: str, top: str) -> dict[str, _Port] | None:
    """Read an unambiguous literal ANSI or declaration-prefix non-ANSI interface.

    This is a textual contract check, not proof of valid HDL. Keep module_ports
    ANSI-only: automatic declaration repair and arithmetic checks rely on that
    narrower scope. No expression evaluator, preprocessor or type inference is
    involved here; unsupported declarations remain unconfirmed.
    """
    clean = code_tokens(code)
    if _ambiguous_top_header(clean, top):
        return None
    ansi = module_ports(code, top)
    if ansi is not None:
        return ansi
    if (_complex_module_scope(clean)
            or re.search(r"\b(?:typedef|nettype|import|export)\b", clean)):
        return None
    header = re.search(_top_declaration(top) + r"\s*\((.*?)\)\s*;", clean, re.S)
    if header is None:
        return None
    names = [name.strip() for name in header[1].split(",")]
    if (not all(re.fullmatch(IDENT, name) for name in names)
            or len(set(names)) != len(names)):
        return None
    end = re.search(r"\bendmodule\b", clean[header.end():])
    if end is None:
        return None
    body = clean[header.end():header.end() + end.start()]
    # Non-ANSI port declarations can be followed by matching reg/wire types.
    # A split type with different/implicit attributes needs language resolution;
    # do not assume that one declaration overrides or inherits the other.
    declaration = re.compile(
        r"\s*(?P<kind>input|output|inout|wire|reg|logic)\b(?P<tail>[^;]*);")
    ports, types = {}, {}
    offset = 0
    while match := declaration.match(body, offset):
        kind, tail = match["kind"], match["tail"].strip()
        if any(not re.fullmatch(IDENT, part.strip()) for part in tail.split(",")[1:]):
            return None
        is_port = kind in ("input", "output", "inout")
        parsed = _ansi_ports(f"{kind} {tail}" if is_port else f"input {kind} {tail}")
        if parsed is None:
            return None
        for name, port in parsed.items():
            if is_port:
                if name not in names or name in ports:
                    return None
                ports[name] = port
            elif name in names:
                if name in types:
                    return None
                types[name] = (port.packed_range, port.signed)
        offset = match.end()
    # Later/nested declarations must not be mistaken for the completed public
    # interface. Supporting interleaved declarations would require a scope parser.
    if re.search(
            r"\b(?:input|output|inout|wire|reg|logic|bit|byte|shortint|int|longint|"
            r"integer|time|real|shortreal|realtime|typedef|parameter|localparam|"
            r"function|task|generate|module|interface|program|class|let|var|const|"
            r"tri|tri0|tri1|triand|trior|trireg|wand|wor|supply0|supply1|uwire|"
            r"struct|union|enum|nettype|type|interconnect|event|chandle|string|virtual|ref)\b",
            body[offset:]):
        return None
    if set(ports) != set(names) or any(
            attributes != (ports[name].packed_range, ports[name].signed)
            for name, attributes in types.items()):
        return None
    return {name: ports[name] for name in names}


def _sized_literal_value(base: str, digits: str) -> int | None:
    """Parse one known sized-literal payload; X/Z values remain unsupported."""
    normalized = digits.replace("_", "")
    if not normalized or re.search(r"[xz?]", normalized, re.I):
        return None
    radix = {"b": 2, "o": 8, "d": 10, "h": 16}[base.lower()]
    try:
        return int(normalized, radix)
    except ValueError:
        return None


def check_saturating_add_width(code: str, top: str,
                               features=()) -> ToolResult | None:
    """Reject one proven carry-losing idiom in explicit unsigned saturation.

    This deliberately recognizes only direct addition of two simple unsigned
    top-level ports compared with an all-ones literal of that same width. More
    complex expressions are left to elaboration/simulation rather than guessed.
    """
    if "saturating_arithmetic" not in set(features or ()):
        return None
    ports = module_ports(code, top)
    clean = module_code_view(code, top)
    if clean is None:
        return None
    pattern = re.compile(
        r"(?P<sum_open>\(\s*)?(?P<left>" + IDENT + r")\s*\+\s*(?P<right>" + IDENT + r")"
        r"\s*(?(sum_open)\))\s*(?P<operator>>=?)\s*(?P<width>\d+)\s*'\s*"
        r"(?P<base>[bBdDhHoO])\s*(?P<digits>[0-9a-fA-F_xXzZ?]+)")
    if ports is not None:
        for match in pattern.finditer(clean):
            width = int(match["width"])
            value = _sized_literal_value(match["base"], match["digits"])
            operands = (ports.get(match["left"]), ports.get(match["right"]))
            if (width <= 0 or value != (1 << width) - 1
                    or match['left'] == match['right']
                    or any(port is None or port.signed or port.width != width
                           for port in operands)):
                continue
            # Admit complete if conditions / assignment RHS comparisons only.
            # A textual substring can otherwise hide wider operands, casts or
            # surrounding operators that change expression sizing and meaning.
            before, after = clean[:match.start()].rstrip(), clean[match.end():].lstrip()
            while before.endswith("(") and after.startswith(")"):
                before, after = before[:-1].rstrip(), after[1:].lstrip()
            if not ((re.search(r"\bif$", before)
                     and re.match(r"(?:begin\b|;|" + IDENT + r"\s*(?:<=|=(?!=)))", after))
                    or (re.search(r"(?<![<>=!])(?:=|<=)$", before)
                        and after.startswith((";", "?")))):
                continue
            line = clean.count("\n", 0, match.start()) + 1
            expression = (f"{match['left']} + {match['right']} "
                          f"{match['operator']} {match['width']}'"
                          f"{match['base']}{match['digits']}")
            return ToolResult(
                "failed",
                f"Unsigned comparison `{expression}` evaluates the addition at {width} bits. "
                f"For `{match['left']}={value}` and `{match['right']}=1`, the sum wraps to 0: "
                f"the comparison is false although the full sum {value + 1} "
                f"{match['operator']} {value} is true. "
                f"Zero-extend both operands and add into an explicit {width + 1}-bit intermediate. "
                f"Compare that full sum with the original upper bound {value}, represented at "
                f"{width + 1} bits; preserve its numeric value and the `{match['operator']}` operator. "
                "Narrow the sum only in the selected non-saturating result.",
                True,
                {"diagnostic_code": "FODEX-STATIC-ARITH-WIDTH-001",
                 "location": {"file": "candidate.sv", "line": line},
                 "operand_width": width, "upper_bound": value,
                 "counterexample": {match['left']: value, match['right']: 1},
                 "truncated_sum": 0, "full_sum": value + 1})
    return ToolResult(
        "passed",
        "No proven same-width add-versus-maximum saturation comparison detected")


def _internal_aliases_port(signal: str, port: str) -> bool:
    """Recognize only common internal names derived from a port."""
    return signal in {
        port, f"next_{port}", f"{port}_next", f"{port}_reg", f"reg_{port}"}


def _signal_drives_port(clean: str, signal: str, port: str) -> bool:
    """Require an internal alias to have a simple direct assignment to the port."""
    if signal == port:
        return True
    if not _internal_aliases_port(signal, port):
        return False
    return bool(re.search(
        r"\b(?:assign\s+)?" + re.escape(port) + r"\s*(?:<=|=)\s*"
        + re.escape(signal) + r"\s*;", clean))


def _matched_literal_value(match: re.Match[str]) -> int | None:
    if match["plain"] is not None:
        return int(match["plain"])
    return _sized_literal_value(match["base"], match["digits"])


def check_counter_transition_pulse(code: str, prompt: str, top: str,
                                   features=()) -> ToolResult | None:
    """Reject an unconditional pulse on every positive decrement for a 1-to-0 pulse.

    Applicability comes from both the affirmed counter feature and explicit prompt
    language requiring one named one-bit output only on the 1-to-0 transition.
    The source pattern is intentionally limited to a flat begin/end branch.
    """
    if "counter_rollover" not in set(features or ()):
        return None
    ports = module_ports(code, top)
    if ports is None:
        return None
    pulse_ports = []
    transition = re.compile(r"\b1\s*(?:-|=)?\s*(?:to|->)\s*0\b", re.I)
    for name, port in ports.items():
        if port.direction != "output" or port.width != 1:
            continue
        for sentence in re.split(r"(?<=[.;])|[\r\n]+", prompt):
            if (re.search(r"(?<![A-Za-z0-9_$])" + re.escape(name)
                          + r"(?![A-Za-z0-9_$])", sentence)
                    and re.search(r"\bonly\b", sentence, re.I)
                    and transition.search(sentence)):
                pulse_ports.append(name)
                break
    if not pulse_ports:
        return None

    clean = code_tokens(code)
    literal = (r"(?:(?P<width>\d+)\s*'\s*(?P<base>[bBdDhHoO])\s*"
               r"(?P<digits>[0-9a-fA-F_xXzZ?]+)|(?P<plain>\d+))")
    branch = re.compile(r"(?:\belse\s+)?\bif\s*\((?P<condition>[^()]*)\)\s*begin\b")
    positive = re.compile(r"(?P<counter>" + IDENT + r")\s*>\s*" + literal)
    true_assignment = re.compile(
        r"\b(?P<signal>" + IDENT + r")\s*(?:<=|=)\s*" + literal + r"\s*;")
    for branch_match in branch.finditer(clean):
        condition_match = positive.search(branch_match["condition"])
        if condition_match is None or _matched_literal_value(condition_match) != 0:
            continue
        counter = condition_match["counter"]
        counter_ports = [name for name, port in ports.items()
                         if port.direction == "output" and port.width > 1
                         and _signal_drives_port(clean, counter, name)]
        if not counter_ports:
            continue
        end_match = re.search(r"\bend\b", clean[branch_match.end():])
        if end_match is None:
            continue
        body_start = branch_match.end()
        body = clean[body_start:body_start + end_match.start()]
        # A nested branch may correctly qualify the pulse; leave it to later tools.
        if re.search(r"\b(?:begin|if|case|fork)\b", body):
            continue
        decrement = re.search(
            r"\b(?P<target>" + IDENT + r")\s*(?:<=|=)\s*"
            + re.escape(counter) + r"\s*-\s*" + literal + r"\s*;", body)
        if (decrement is None or _matched_literal_value(decrement) != 1
                or not any(_signal_drives_port(clean, decrement["target"], name)
                           for name in counter_ports)):
            continue
        for pulse in true_assignment.finditer(body):
            if (_matched_literal_value(pulse) != 1
                    or not any(_signal_drives_port(clean, pulse["signal"], name)
                               for name in pulse_ports)):
                continue
            line = clean.count("\n", 0, body_start + pulse.start()) + 1
            return ToolResult(
                "failed",
                f"Transition pulse assignment at line {line} unconditionally sets "
                f"`{pulse['signal']}` for every positive decrement of `{counter}`. "
                "For a pulse required only on 1-to-0, derive the pulse from the "
                "sampled pre-update count being exactly 1; clear it for larger "
                "decrements, load, hold, reset, and while already at zero",
                True,
                {"diagnostic_code": "FODEX-STATIC-COUNTER-PULSE-001",
                 "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "passed",
        "No proven unconditional pulse-on-every-positive-decrement pattern detected")


def check_reset_event_control(code: str, prompt: str, top: str,
                              features=()) -> ToolResult | None:
    """Reject a reset edge in event control when the task explicitly says synchronous."""
    if "sequential" not in set(features or ()):
        return None
    contract = re.search(
        r"\b(?P<signal>" + IDENT + r")\s+is\s+an?\s+active-(?:low|high)\s+"
        r"(?P<timing>synchronous|asynchronous)\s+reset\b", prompt, re.I)
    if contract is None:
        return None
    reset = contract["signal"]
    timing = contract["timing"].lower()
    clean = code_tokens(code)
    if timing == "synchronous":
        for event in re.finditer(r"\balways(?:_ff)?\s*@\s*\((?P<body>[^)]*)\)", clean):
            reset_edge = re.search(
                r"\b(?:pos|neg)edge\s+" + re.escape(reset) + r"\b", event["body"])
            if reset_edge is None:
                continue
            line = clean.count("\n", 0, event.start()) + 1
            return ToolResult(
                "failed",
                f"Reset `{reset}` is explicitly synchronous, but the event control at "
                f"line {line} contains `{reset_edge[0]}`. Use only the specified clock "
                "edge in event control and test the reset level inside the clocked process",
                True,
                {"diagnostic_code": "FODEX-STATIC-RESET-EVENT-001",
                 "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No reset event-control contradiction was proven")


def source_excerpt_span(source: str, position: int, length: int) -> tuple[int, int]:
    """Return an exact source slice around a diagnostic token, at most 600 chars."""
    start = source.rfind("\n", 0, position) + 1
    end = source.find("\n", position + length)
    end = len(source) if end < 0 else end
    for _ in range(2):
        if start:
            start = source.rfind("\n", 0, start - 1) + 1
        if end < len(source):
            following = source.find("\n", end + 1)
            end = len(source) if following < 0 else following
    if end - start > 600:
        start = max(start, position - (600 - length) // 2)
        end = min(end, start + 600)
    return start, end


def check_source_delimiters(code: str) -> ToolResult | None:
    """Reject unmatched literal delimiters in simple, non-macro candidate source."""
    clean = code_tokens(code)
    if re.search(r"`(?!timescale\b|default_nettype\b)", clean):
        return None
    pairs = {")": "(", "]": "[", "}": "{"}
    closers = {opening: closing for closing, opening in pairs.items()}

    def failure(message, requirement, opening=None, closing=None):
        spans = []
        for token in (opening, closing):
            if token is not None:
                start, end = source_excerpt_span(code, token[1], 1)
                span = {"start": start, "end": end}
                if span not in spans:
                    spans.append(span)
        excerpts = [code[span["start"]:span["end"]] for span in spans]
        requirement += (" Preserve the expression's operands, operator grouping and specified behavior; "
                        "do not delete part of the calculation or change unrelated assignments to balance symbols.")
        return ToolResult("failed", "Error: " + message + "\nCode excerpts:\n"
                          + "\n---\n".join(excerpts) + "\nRequired change: " + requirement, True, {
            "diagnostic_code": "FODEX-STATIC-DELIMITER-001",
            "source_sha256": hashlib.sha256(code.encode("utf-8")).hexdigest(),
            "error_message": message, "required_change": requirement,
            "opening": opening[0] if opening else None,
            "closing": closing[0] if closing else None,
            "opening_span": {"start": opening[1], "end": opening[1] + 1} if opening else None,
            "closing_span": {"start": closing[1], "end": closing[1] + 1} if closing else None,
            "source_spans": spans, "excerpts": excerpts})

    stack = []
    for index, character in enumerate(clean):
        if character in "([{":
            stack.append((character, index))
        elif character in pairs:
            if not stack or stack[-1][0] != pairs[character]:
                opening = stack[-1] if stack else None
                message = f"Unmatched `{character}` in the shown expression."
                requirement = (f"Correct the unmatched `{character}`: remove it only if it is extra, "
                               f"otherwise restore its missing `{pairs[character]}`.")
                if opening:
                    message += f" The open `{opening[0]}` requires `{closers[opening[0]]}`, not `{character}`."
                    requirement += f" Complete the `{opening[0]}` / `{closers[opening[0]]}` pair."
                return failure(message, requirement, opening, (character, index))
            stack.pop()
    if stack:
        character, index = stack[-1]
        return failure(f"Unclosed `{character}` in the shown expression; its matching symbol is `{closers[character]}`.",
                       f"Complete the `{character}` / `{closers[character]}` pair in the shown expression.",
                       (character, index))
    return ToolResult("passed", "Literal source delimiters are balanced")


def _continuous_assignment_spans(clean: str) -> tuple[tuple[int, int], ...]:
    return tuple((match.start(), match.end()) for match in re.finditer(
        r"\bassign\b[\s\S]*?;", clean))


def _balanced_delimiter_end(text: str, start: int, opening: str,
                            closing: str) -> int | None:
    """Return the index after a balanced delimiter, or leave complex text unknown."""
    if start >= len(text) or text[start] != opening:
        return None
    depth = 0
    for index in range(start, len(text)):
        if text[index] == opening:
            depth += 1
        elif text[index] == closing:
            depth -= 1
            if depth == 0:
                return index + 1
    return None


def _if_header(clean: str, start: int) -> tuple[str, int] | None:
    keyword = re.match(r"\bif\b", clean[start:])
    if keyword is None:
        return None
    position = start + keyword.end()
    opening = re.match(r"\s*\(", clean[position:])
    if opening is None:
        return None
    open_index = position + opening.end() - 1
    end = _balanced_delimiter_end(clean, open_index, "(", ")")
    if end is None:
        return None
    return clean[open_index + 1:end - 1], end


def _begin_block(clean: str, start: int) -> tuple[str, int, int] | None:
    """Read a balanced begin/end block and preserve offsets for diagnostics."""
    opening = re.match(r"\s*\bbegin\b", clean[start:])
    if opening is None:
        return None
    body_start = start + opening.end()
    depth = 1
    for token in re.finditer(r"\b(?:begin|end)\b", clean[body_start:]):
        depth += 1 if token[0] == "begin" else -1
        if depth == 0:
            body_end = body_start + token.start()
            return clean[body_start:body_end], body_start, body_start + token.end()
    return None


def _if_begin_branches(clean: str) -> Iterator[
        tuple[int, str, str, int, str | None, tuple[str, int, int] | None]]:
    """Yield structurally balanced if-begin branches and their immediate else arm."""
    for keyword in re.finditer(r"\bif\b", clean):
        header = _if_header(clean, keyword.start())
        if header is None:
            continue
        condition, header_end = header
        first = _begin_block(clean, header_end)
        if first is None:
            continue
        body, body_start, after_body = first
        else_keyword = re.match(r"\s*\belse\b", clean[after_body:])
        if else_keyword is None:
            yield keyword.start(), condition, body, body_start, None, None
            continue
        else_start = after_body + else_keyword.end()
        else_block = _begin_block(clean, else_start)
        if else_block is not None:
            yield keyword.start(), condition, body, body_start, "begin", else_block
            continue
        nested_start = else_start + len(clean[else_start:]) - len(clean[else_start:].lstrip())
        nested_header = _if_header(clean, nested_start)
        arm = ((nested_header[0], nested_start, nested_header[1])
               if nested_header is not None else None)
        yield keyword.start(), condition, body, body_start, "if", arm


def _assignment_pattern(name: str, *, allow_partial: bool = False) -> re.Pattern[str]:
    target = re.escape(name)
    if allow_partial:
        target = (r"(?:" + target + r"(?:\s*\[[^\[\]]+\])*|"
                  r"\{[^{};]*\b" + target + r"\b[^{};]*\})")
    return re.compile(
        r"(?m)(?:^|;|:|\bbegin\b|\belse\b|\)|\bassign\b)\s*"
        + target + r"\s*(?:<=|=(?!=))")


def _procedural_processes(clean: str):
    """Yield literal always-process bodies without claiming full SV parsing."""
    for process in re.finditer(r"\balways(?:_(?:ff|comb|latch))?\b", clean):
        position = process.end()
        event = re.match(r"\s*@\s*", clean[position:])
        if event is not None:
            position += event.end()
            if position < len(clean) and clean[position] == "(":
                event_end = _balanced_delimiter_end(clean, position, "(", ")")
                if event_end is None:
                    continue
                position = event_end
            elif position < len(clean) and clean[position] == "*":
                position += 1
            else:
                continue
        block = _begin_block(clean, position)
        if block is not None:
            body, body_start, after_body = block
            yield process.start(), body, body_start, after_body
            continue
        statement_end = clean.find(";", position)
        if statement_end >= 0:
            yield process.start(), clean[position:statement_end + 1], position, statement_end + 1


def check_mixed_output_drivers(code: str, top: str) -> ToolResult | None:
    """Reject a public output driven continuously and procedurally or by two processes."""
    ports = module_ports(code, top)
    if ports is None:
        return None
    clean = module_code_view(code, top)
    if clean is None:
        return None
    processes = tuple(_procedural_processes(clean))

    def locally_declared(name: str) -> bool:
        # An unrelated temporary does not hide an output's proven writers.
        return any(re.search(r"\b(?:logic|reg|wire|bit|int|integer)\b[^;]*\b"
                             + re.escape(name) + r"\b[^;]*;", body)
                   for _, body, _, _ in processes)
    spans = _continuous_assignment_spans(clean)
    procedural_view = list(clean)
    for start, end in spans:
        procedural_view[start:end] = " " * (end - start)
    procedural = "".join(procedural_view)
    findings = []
    for name, port in ports.items():
        if port.direction != "output":
            continue
        if locally_declared(name):
            continue
        continuous = re.search(
            r"\bassign\s+" + re.escape(name) + r"\s*=", clean)
        assignment = _assignment_pattern(name)
        process = assignment.search(procedural)
        process_writes = [item for item in processes
                          if assignment.search(item[1])]
        if continuous is not None and process is not None:
            line = clean.count("\n", 0, process.start()) + 1
            findings.append((
                name, line,
                f"`{name}` has both a continuous assignment and a procedural write at "
                f"line {line}",
            ))
        elif len(process_writes) >= 2:
            line = clean.count("\n", 0, process_writes[1][0]) + 1
            findings.append((
                name, line,
                f"`{name}` is assigned from multiple procedural processes (another "
                f"process starts at line {line})",
            ))
        else:
            alias = re.search(
                r"\bassign\s+" + re.escape(name) + r"\s*=\s*(?P<alias>"
                + IDENT + r")\s*;", clean)
            if alias is None or alias["alias"] == name:
                continue
            if locally_declared(alias["alias"]):
                continue
            alias_assignment = _assignment_pattern(alias["alias"])
            alias_writes = [item for item in processes
                            if alias_assignment.search(item[1])]
            if len(alias_writes) < 2:
                continue
            line = clean.count("\n", 0, alias_writes[1][0]) + 1
            findings.append((
                name, line,
                f"`{name}` is continuously driven by internal alias `{alias['alias']}`, "
                f"which is assigned from multiple procedural processes (another starts "
                f"at line {line})",
            ))
    if findings:
        details = "; ".join(finding[2] for finding in findings)
        summary = (
            "Public outputs have conflicting owners: " + details + ". Remove every "
            "listed continuous self/alias assignment or extra procedural writer in this "
            "repair. Each retained output must have one driver and one state owner; do "
            "not stop after repairing only the first listed output"
        )
        return ToolResult(
            "failed", summary, True,
            {"diagnostic_code": "FODEX-STATIC-MIXED-DRIVER-001",
             "location": {"file": "candidate.sv", "line": findings[0][1]}})
    return ToolResult("passed", "No mixed or multiple public-output driver was found")


def check_memory_read_write_exclusion(code: str, prompt: str,
                                      features=()) -> ToolResult | None:
    """Reject a proven write-branch/read-else form for an explicit write-first memory."""
    if ("memory_parameter" not in set(features or ())
            or not re.search(r"\bwrite-first\b", prompt, re.I)
            or not re.search(r"\bsynchronous\s+read\b", prompt, re.I)):
        return None
    clean = code_tokens(code)
    for branch_start, condition, write_body, _, else_kind, else_data in \
            _if_begin_branches(clean):
        if else_kind != "begin" or else_data is None:
            continue
        read_body, _, _ = else_data
        if not re.search(r"\b(?:we|write_en(?:able)?)\b", condition, re.I):
            continue
        if not re.search(r"\b" + IDENT + r"\s*\[[^]]+\]\s*<=", write_body):
            continue
        read_assignment = re.search(
            r"\b(?P<target>" + IDENT + r")\s*<=\s*(?P<memory>" + IDENT
            + r")\s*\[[^]]+\]\s*;", read_body)
        if read_assignment is None:
            continue
        target = read_assignment["target"]
        independent_read = re.search(
            r"\b" + re.escape(target) + r"\s*<=\s*" + IDENT + r"\s*\[[^]]+\]\s*;",
            write_body)
        if independent_read is not None:
            continue
        line = clean.count("\n", 0, branch_start) + 1
        return ToolResult(
            "failed",
            f"Write-enable branch at line {line} places the normal synchronous read in "
            "its `else`, so a legal write can suppress a required read at another address. "
            "Compute the read result on every non-reset edge, use an explicit legal "
            "same-address wdata bypass for write-first behavior, and update memory independently",
            True,
            {"diagnostic_code": "FODEX-STATIC-MEM-RW-001",
             "location": {"file": "candidate.sv", "line": line}})
    write = re.search(
        r"\b(?P<memory>" + IDENT + r")\s*\[\s*(?P<waddr>" + IDENT
        + r")\s*\]\s*<=\s*(?P<wdata>" + IDENT + r")\s*;", clean)
    if write is not None:
        direct_read = re.search(
            r"\b(?P<target>" + IDENT + r")\s*<=\s*"
            + re.escape(write["memory"]) + r"\s*\[\s*(?P<raddr>" + IDENT
            + r")\s*\]\s*;", clean)
        if direct_read is not None:
            same_address = re.search(
                r"\b(?:" + re.escape(write["waddr"]) + r"\s*==\s*"
                + re.escape(direct_read["raddr"]) + r"|"
                + re.escape(direct_read["raddr"]) + r"\s*==\s*"
                + re.escape(write["waddr"]) + r")\b", clean)
            data_bypass = re.search(
                r"\b" + re.escape(direct_read["target"]) + r"\s*<=\s*[^;]*\b"
                + re.escape(write["wdata"]) + r"\b[^;]*;", clean)
            if same_address is None or data_bypass is None:
                line = clean.count("\n", 0, direct_read.start()) + 1
                return ToolResult(
                    "failed",
                    f"Direct synchronous read at line {line} returns the memory array, "
                    "but no explicit same-address write-data bypass was found. A nonblocking "
                    "array write leaves that read expression seeing the old value; select "
                    "the accepted write data when legal read and write addresses match",
                    True,
                    {"diagnostic_code": "FODEX-STATIC-MEM-RW-001",
                     "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No proven write-branch/read-else memory hazard detected")


def check_elastic_consume_first(code: str, prompt: str,
                                features=()) -> ToolResult | None:
    """Reject the proven consume-first branch that drops an accepted replacement."""
    if (not ({"handshake", "elastic_buffer"} & set(features or ()))
            or not re.search(r"\bone(?:\s+|-)entry\b", prompt, re.I)
            or not all(re.search(r"\b" + name + r"\b", prompt)
                       for name in ("in_valid", "in_ready", "out_valid", "out_ready"))):
        return None
    clean = code_tokens(code)
    direct_ready = re.search(r"\bassign\s+in_ready\s*=", clean)
    registered_ready = re.search(r"\bin_ready\s*<=", clean)
    if direct_ready is None and registered_ready is not None:
        line = clean.count("\n", 0, registered_ready.start()) + 1
        return ToolResult(
            "failed",
            f"`in_ready` is updated procedurally at line {line}, so it reports a previous "
            "cycle's capacity instead of the required current empty-or-ready condition. "
            "Drive `in_ready` combinationally as empty slot OR downstream ready, and use "
            "that same value to qualify the single slot update",
            True,
            {"diagnostic_code": "FODEX-STATIC-ELASTIC-READY-001",
             "location": {"file": "candidate.sv", "line": line}})
    valid_alias = "out_valid"
    alias = re.search(r"\bassign\s+out_valid\s*=\s*(?P<alias>" + IDENT + r")\s*;", clean)
    if alias is not None:
        valid_alias = alias["alias"]
    ready_alias = re.search(
        r"\bassign\s+in_ready\s*=\s*\(?\s*!\s*(?P<alias>" + IDENT
        + r")\b[^;]*\bout_ready\b[^;]*;", clean)
    if ready_alias is not None:
        valid_alias = ready_alias["alias"]
    mirrors = []
    for public in ("out_valid", "out_data"):
        mirror = re.search(
            r"\b" + public + r"\s*<=\s*(?P<alias>" + IDENT + r")\s*;", clean)
        if (mirror is None or mirror["alias"] == public):
            continue
        internal_update = re.search(
            r"\b" + re.escape(mirror["alias"]) + r"\s*<=", clean)
        if internal_update is not None:
            mirrors.append((public, mirror["alias"], mirror.start()))
    if mirrors:
        line = clean.count("\n", 0, mirrors[0][2]) + 1
        pairs = ", ".join(f"`{public} <= {alias}`"
                          for public, alias, _ in mirrors)
        return ToolResult(
            "failed",
            f"One-entry public slot output mirrors pre-update internal state at line "
            f"{line}: {pairs}. Each internal source is also updated with nonblocking "
            "assignment, so accepted valid or data appears one edge late and same-edge "
            "replacement can expose the consumed item. Remove the internal slot mirrors. "
            "Use `assign in_ready = !out_valid || out_ready;` and one clocked owner whose "
            "non-reset update is `if (in_ready) begin out_valid <= in_valid; if "
            "(in_valid) out_data <= in_data; end`",
            True,
            {"diagnostic_code": "FODEX-STATIC-ELASTIC-MIRROR-001",
             "location": {"file": "candidate.sv", "line": line}})
    branches = tuple(_if_begin_branches(clean))
    for branch_start, consume, body, _, else_kind, else_data in branches:
        valid_terms = [name for name in re.findall(IDENT, consume)
                       if "valid" in name.lower()]
        cleared_valid = any(re.search(
            r"\b" + re.escape(name) + r"\s*<=\s*(?:1\s*'\s*[bB]\s*)?0\s*;",
            body) for name in valid_terms)
        if else_kind == "if" and else_data is not None:
            accept, _, _ = else_data
        elif else_kind == "begin" and else_data is not None:
            else_body, _, _ = else_data
            nested_accept = re.search(
                r"\bif\s*\([^)]*\bin_ready\b[^)]*\bin_valid\b[^)]*\)|"
                r"\bif\s*\([^)]*\bin_valid\b[^)]*\bin_ready\b[^)]*\)",
                else_body)
            accept = nested_accept[0] if nested_accept is not None else ""
        else:
            continue
        if (not re.search(r"\bout_ready\b", consume)
                or not (re.search(r"\b" + re.escape(valid_alias) + r"\b", consume)
                        or cleared_valid)
                or not re.search(r"\bin_valid\b", accept)
                or not re.search(r"\b(?:in_ready|out_ready)\b", accept)):
            continue
        clear = re.search(
            r"\b" + re.escape(valid_alias) + r"\s*<=\s*(?:1\s*'\s*[bB]\s*)?0\s*;",
            body)
        if clear is None and not cleared_valid:
            continue
        line = clean.count("\n", 0, branch_start) + 1
        return ToolResult(
            "failed",
            f"Consume-first branch at line {line} clears `{valid_alias}` before the "
            "input-accept branch. When dequeue and enqueue occur together, this drops the "
            "accepted replacement. Update the one slot from `in_ready`: next valid equals "
            "in_valid and valid input data replaces the consumed item on the same edge",
            True,
            {"diagnostic_code": "FODEX-STATIC-ELASTIC-REPLACE-001",
             "location": {"file": "candidate.sv", "line": line}})
    accepts = []
    consumes = []
    for branch_start, condition, body, _, _, _ in branches:
        if (re.search(r"\bin_ready\b", condition)
                and re.search(r"\b" + re.escape(valid_alias)
                              + r"\s*<=\s*in_valid\s*;", body)):
            accepts.append(branch_start)
        if (re.search(r"\bout_ready\b", condition)
                and re.search(r"\b" + re.escape(valid_alias) + r"\b", condition)
                and re.search(r"\b" + re.escape(valid_alias)
                              + r"\s*<=\s*(?:1\s*'\s*[bB]\s*)?0\s*;", body)):
            consumes.append(branch_start)
    overriding = next((position for position in consumes
                       if any(position > accept for accept in accepts)), None)
    if overriding is not None:
        line = clean.count("\n", 0, overriding) + 1
        return ToolResult(
            "failed",
            f"A later consume branch at line {line} clears `{valid_alias}` after the "
            "`in_ready` update. On simultaneous dequeue and enqueue, the later assignment "
            "overrides the accepted replacement. Use one slot update under `in_ready` and "
            "do not clear it again on the same edge",
            True,
            {"diagnostic_code": "FODEX-STATIC-ELASTIC-REPLACE-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No proven consume-first replacement hazard detected")


def check_two_entry_fifo_structure(code: str, prompt: str, top: str,
                                   features=()) -> ToolResult | None:
    """Reject narrow structural hazards that violate an exact two-entry FIFO."""
    if "two_entry_fifo" not in set(features or ()):
        return None
    clean = code_tokens(code)
    findings = []

    ports = module_ports(code, top)
    if (ports is not None and "level" in ports
            and re.search(r"\bassign\s+level\s*=|\blevel\s*<=|"
                          r"\blevel\s*=(?!=)", clean) is None):
        internal_level = re.search(
            r"\blogic\s+(?:\[[^]]+\]\s*)?(?P<name>(?:level_[A-Za-z0-9_$]+|"
            r"[A-Za-z_][A-Za-z0-9_$]*level[A-Za-z0-9_$]*))\s*;", clean, re.I)
        detail = (f" while internal `{internal_level['name']}` is updated"
                  if internal_level is not None else "")
        findings.append((
            1,
            "public `level` has no driver" + detail
            + "; use the public output as the retained occupancy state or drive it "
              "directly from the sole occupancy state",
        ))

    initialized_event = re.search(
        r"\blogic\s+(?:(?:signed|unsigned)\s+)?(?:\[[^]]+\]\s*)?"
        r"(?P<name>push|pop)\s*=", clean)
    if initialized_event is not None:
        findings.append((
            clean.count("\n", 0, initialized_event.start()) + 1,
            f"handshake event `{initialized_event['name']}` uses a declaration "
            "initializer, which is initialization rather than per-cycle "
            "combinational evaluation. Declare push/pop at module scope and drive "
            "them continuously or in `always_comb` from current valid/ready signals",
        ))

    for _, process_body, process_start, _ in _procedural_processes(clean):
        procedural_assign = re.search(
            r"\bassign\s+(?P<name>push|pop)\s*=", process_body)
        if procedural_assign is None:
            continue
        line = clean.count("\n", 0, process_start + procedural_assign.start()) + 1
        findings.append((
            line,
            f"clocked process contains procedural continuous assignment to "
            f"`{procedural_assign['name']}` at line {line}. Drive push/pop outside "
            "the sequential owner with a module-scope continuous assignment or "
            "`always_comb`",
        ))
        break

    registered_ready = re.search(r"\bin_ready\s*<=", clean)
    if registered_ready is not None:
        findings.append((
            clean.count("\n", 0, registered_ready.start()) + 1,
            "`in_ready` is written with a nonblocking procedural assignment, so "
            "empty/full capacity can be reported one edge late or remain unknown "
            "after reset. Drive it combinationally from current `level`, `out_valid` "
            "and `out_ready`",
        ))

    truncated_two = re.search(r"\b2\s*'\s*[hH]\s*10\b", clean)
    if truncated_two is not None:
        findings.append((
            clean.count("\n", 0, truncated_two.start()) + 1,
            "two-bit literal `2'h10` truncates to zero; use a representable capacity "
            "constant such as `2'd2`",
        ))

    for branch_start, condition, _, _, _, _ in _if_begin_branches(clean):
        if (re.search(r"\bin_valid\b", condition)
                and re.search(r"\bout_ready\b", condition)
                and not (re.search(r"\bin_ready\b", condition)
                         and re.search(r"\bout_valid\b", condition))):
            line = clean.count("\n", 0, branch_start) + 1
            findings.append((
                line,
                f"transfer control at line {line} combines raw `in_valid` and "
                "`out_ready` without both handshake qualifiers. Define push as "
                "`in_valid && in_ready` and pop as `out_valid && out_ready`, then "
                "branch only on those accepted events",
            ))
            break

    for branch_start, condition, body, _, _, _ in _if_begin_branches(clean):
        if not (re.search(r"\bpush\b", condition)
                and re.search(r"\bpop\b", condition)):
            continue
        direct_head = re.search(
            r"\b(?P<head>" + IDENT + r")\s*<=\s*in_data\s*;", body)
        if direct_head is None or re.search(r"\bif\s*\(", body):
            continue
        # An unconditional incoming-data-to-head update is correct for level one,
        # but reverses order at level two. A valid pointer implementation need not
        # contain this recognizable head assignment and is deliberately left alone.
        line = clean.count("\n", 0, branch_start) + 1
        findings.append((
            line,
            f"simultaneous push/pop at line {line} unconditionally writes `in_data` "
            f"to `{direct_head['head']}`. At level two the old tail must become the "
            "new head and `in_data` must become the new tail; keep the level-one "
            "replacement as a separate case",
        ))
        break

    event_branches = tuple(_if_begin_branches(clean))

    def direct_event(condition: str, name: str) -> bool:
        normalized = re.sub(r"[\s()]", "", condition)
        return normalized == name

    def level_branch(body: str, value: int):
        return next((branch for branch in _if_begin_branches(body)
                     if re.search(
                         r"\b(?:level(?:_[A-Za-z0-9_$]+)?|"
                         r"[A-Za-z_][A-Za-z0-9_$]*level[A-Za-z0-9_$]*)"
                         r"\s*==\s*(?:2\s*'\s*[dDhH]\s*)?" + str(value)
                         + r"\b", branch[1], re.I)), None)

    head_name = r"(?:head(?:_[A-Za-z0-9_$]+)?|[A-Za-z_][A-Za-z0-9_$]*head[A-Za-z0-9_$]*)"
    tail_name = r"(?:tail(?:_[A-Za-z0-9_$]+)?|[A-Za-z_][A-Za-z0-9_$]*tail[A-Za-z0-9_$]*)"
    for branch_start, condition, body, _, _, _ in event_branches:
        if not direct_event(condition, "push"):
            continue
        empty = level_branch(body, 0)
        if (empty is None or re.search(
                r"\b" + head_name + r"\s*<=\s*in_data\s*;",
                empty[2], re.I) is None):
            line = clean.count("\n", 0, branch_start) + 1
            findings.append((
                line,
                f"push-only branch at line {line} does not write `in_data` to the "
                "head when level is zero; the first accepted byte would not become "
                "the oldest visible item",
            ))
        break

    for branch_start, condition, body, _, _, _ in event_branches:
        if not direct_event(condition, "pop"):
            continue
        full = level_branch(body, 2)
        if (full is None or re.search(
                r"\b" + head_name + r"\s*<=\s*" + tail_name + r"\s*;",
                full[2], re.I) is None):
            line = clean.count("\n", 0, branch_start) + 1
            findings.append((
                line,
                f"pop-only branch at line {line} does not move the retained tail "
                "into head when level is two; the consumed oldest byte would remain "
                "visible or the newer byte would be lost",
            ))
        break

    for branch_start, condition, body, _, _, _ in _if_begin_branches(clean):
        if not re.search(
                r"\b(?:level(?:_[A-Za-z0-9_$]+)?|"
                r"[A-Za-z_][A-Za-z0-9_$]*level[A-Za-z0-9_$]*)"
                r"\s*==\s*(?:2\s*'\s*[dDhH]\s*)?2\b",
                condition, re.I):
            continue
        reversed_shift = re.search(
            r"\b(?P<tail>[A-Za-z_][A-Za-z0-9_$]*tail[A-Za-z0-9_$]*)\s*"
            r"<=\s*(?P<head>[A-Za-z_][A-Za-z0-9_$]*head[A-Za-z0-9_$]*)\s*;|"
            r"\btail\s*<=\s*head\s*;", body, re.I)
        if reversed_shift is None:
            continue
        line = clean.count("\n", 0, branch_start) + 1
        findings.append((
            line,
            f"full-state branch at line {line} shifts head into tail. Removing the "
            "oldest item must move the retained old tail into head; do not overwrite "
            "the newer item with the consumed head",
        ))
        break

    for branch_start, condition, body, _, _, _ in _if_begin_branches(clean):
        if not re.search(
                r"\b(?:level(?:_[A-Za-z0-9_$]+)?|"
                r"[A-Za-z_][A-Za-z0-9_$]*level[A-Za-z0-9_$]*)"
                r"\s*==\s*(?:2\s*'\s*[dDhH]\s*)?2\b",
                condition, re.I):
            continue
        direct_head = re.search(
            r"\b(?P<head>" + IDENT + r")\s*<=\s*in_data\s*;", body)
        holds = re.findall(
            r"\b(?P<name>" + IDENT + r")\s*<=\s*(?P=name)\s*;", body)
        if direct_head is None or not holds:
            continue
        line = clean.count("\n", 0, branch_start) + 1
        findings.append((
            line,
            f"full-state branch at line {line} writes `in_data` directly to "
            f"`{direct_head['head']}` while holding `{holds[0]}`. On simultaneous "
            "dequeue/enqueue, move the old tail to head and append `in_data` to tail",
        ))
        break

    if findings:
        return ToolResult(
            "failed",
            "Two-entry FIFO structural hazards: "
            + "; ".join(detail for _, detail in findings)
            + ". Repair every listed hazard in the same candidate and keep one "
              "clocked owner for level and both stored bytes",
            True,
            {"diagnostic_code": "FODEX-STATIC-FIFO2-STRUCTURE-001",
             "location": {"file": "candidate.sv", "line": findings[0][0]}})
    return ToolResult("passed", "No proven two-entry FIFO structural hazard detected")


def check_retry_undriven_state(code: str, top: str, features=()) -> ToolResult | None:
    """Reject simple retry-controller internal state that is read but never assigned."""
    if "retry_controller" not in set(features or ()):
        return None
    clean = module_code_view(code, top)
    if clean is None:
        return None
    ports = module_ports(code, top)
    if ports is None:
        return None
    header = re.search(_top_declaration(top) + r"\s*\((.*?)\)\s*;", clean, re.S)
    processes = tuple(_procedural_processes(clean))
    if header is None or not processes:
        return None
    # Only a complete simple declaration prefix supports absence claims. A
    # typedef, initializer, instance, array or local declaration goes to Vivado.
    prefix = clean[header.end():processes[0][0]]
    declaration_pattern = re.compile(
        r"\s*\b(?:logic|reg|wire|bit|int|integer)\s+"
        r"(?:(?:signed|unsigned)\s+)?(?:\[[^]]+\]\s*)?"
        r"(?P<names>" + IDENT + r"(?:\s*,\s*" + IDENT + r")*)\s*;")
    offset = 0
    declarations: list[str] = []
    while match := declaration_pattern.match(prefix, offset):
        declarations.extend(re.findall(IDENT, match["names"]))
        offset = match.end()
    if prefix[offset:].strip() or not declarations:
        return None
    cursor = processes[0][0]
    for start, body, _, end in processes:
        if clean[cursor:start].strip() or re.search(
                r"\b(?:logic|reg|wire|bit|int|integer|typedef)\b", body):
            return None
        cursor = end
    if clean[cursor:].strip() != "endmodule":
        return None
    use_view = (re.sub(r"[^\r\n]", " ", clean[:processes[0][0]])
                + clean[processes[0][0]:])
    undriven: list[tuple[str, int]] = []
    for name in declarations:
        use = re.search(r"\b" + re.escape(name) + r"\b", use_view)
        if name in ports or use is None:
            continue
        if _assignment_pattern(name, allow_partial=True).search(use_view):
            continue
        undriven.append((name, use.start()))
    if undriven:
        line = use_view.count("\n", 0, undriven[0][1]) + 1
        return ToolResult(
            "failed",
            "Retry-controller internal state is read but never assigned: "
            + ", ".join(f"`{name}`" for name, _ in undriven)
            + ". Supply the assignments required by the specification or correct "
              "the reference to the intended driven variable",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-UNDRIVEN-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No simple read-but-undriven retry state detected")


def check_retry_public_state_ownership(code: str, top: str,
                                       features=()) -> ToolResult | None:
    """Record pre-update reads without inferring an unspecified latency contract."""
    if "retry_controller" not in set(features or ()):
        return None
    clean = module_code_view(code, top)
    if clean is None:
        return None
    ports = module_ports(code, top)
    if ports is None:
        return None
    public_names = {
        name for name in ("busy", "attempts_used", "wait_count", "success_out")
        if name in ports and ports[name].direction == "output"
    }
    findings = []
    for public in sorted(public_names):
        for assignment in re.finditer(
                r"\b" + re.escape(public) + r"\s*<=\s*(?P<rhs>[^;]+);", clean):
            rhs_names = set(re.findall(IDENT, assignment["rhs"])) - {public}
            shadow = next((name for name in sorted(rhs_names)
                           if re.search(r"\b" + re.escape(name) + r"\s*<=", clean)),
                          None)
            if shadow is None:
                continue
            line = clean.count("\n", 0, assignment.start()) + 1
            findings.append((public, shadow, line))
            break
    if findings:
        details = "; ".join(
            f"`{public}` samples nonblocking-updated `{shadow}` at line {line}"
            for public, shadow, line in findings)
        return ToolResult(
            "passed",
            "Registered output read found: " + details
            + ". This pattern alone does not establish a latency violation; "
              "path conditions, overriding writes and the task contract require review",
            False,
            {"advisory": True,
             "location": {"file": "candidate.sv", "line": findings[0][2]}})
    return ToolResult("passed", "No registered retry public-state mirror detected")


def check_retry_attempt_bound(code: str, prompt: str,
                              features=()) -> ToolResult | None:
    """Check a strict bound only for an explicitly named total-attempt counter."""
    if ("retry_controller" not in set(features or ())
            or not re.search(r"\b1\s*\+\s*(?:the\s+latched\s+)?max_retries\b",
                             prompt, re.I)):
        return None
    clean = code_tokens(code)
    # Counter meaning comes from an explicit subject in the task, not its name.
    total_counters = set()
    role = (r"\b(?P<name>" + IDENT + r")\s+(?:"
                r"(?:counts?|reports?|tracks?)\s+(?:the\s+)?"
                r"(?:total(?:\s+number\s+of)?|all)\s+attempts\b|"
                r"includes?\s+(?:the\s+)?initial\s+attempt\b)")
    for sentence in re.split(r"[.!?\n]", prompt):
        if not re.search(r"\b(?:not|never|no)\b", sentence, re.I):
            total_counters.update(match["name"] for match in re.finditer(role, sentence, re.I))
    for keyword in re.finditer(r"\bif\b", clean):
        header = _if_header(clean, keyword.start())
        if header is None:
            continue
        comparison = re.fullmatch(
            r"\s*(?P<count>" + IDENT + r")\s*<\s*(?P<limit>" + IDENT + r")\s*",
            header[0])
        if comparison is None or comparison["count"] not in total_counters:
            continue
        count, limit = comparison["count"], comparison["limit"]
        if limit != "max_retries" and not re.search(
                r"\b" + re.escape(limit) + r"\s*<=\s*max_retries\s*;", clean):
            continue
        initialized = re.search(r"\b" + re.escape(count)
                                + r"\s*<=\s*(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", clean)
        block = _begin_block(clean, header[1])
        end = clean.find(";", header[1])
        body = block[0] if block is not None else clean[header[1]:end + 1]
        increment = re.search(r"\b" + re.escape(count) + r"\s*<=\s*" + re.escape(count)
                              + r"\s*\+\s*(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", body)
        if initialized is None or increment is None or re.search(r"\b(?:if|case)\b", body):
            continue
        increments = re.findall(r"\b" + re.escape(count) + r"\s*<=\s*" + re.escape(count)
                                + r"\s*\+\s*(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", clean)
        if len(increments) != 1:
            continue
        line = clean.count("\n", 0, keyword.start()) + 1
        return ToolResult(
            "failed",
            f"Total-attempt counter `{count}` starts at one, but the increment branch "
            f"at line {line} requires `{count} < {limit}`. The task permits "
            "1+max_retries attempts. For a retry limit R, another attempt must remain "
            "available when the total already used equals R; this strict comparison "
            "excludes that last allowed attempt. Preserve the specified counter meaning "
            "and accepted-start/completion events",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-BOUND-001",
             "location": {"file": "candidate.sv", "line": line}})
    return None


def check_retry_latched_limits(code: str, prompt: str,
                               features=()) -> ToolResult | None:
    """Reject absent or bypassed latches for explicitly sampled retry limits."""
    if ("retry_controller" not in set(features or ())
            or not re.search(r"\blatches?\s+both\s+limits\b", prompt, re.I)):
        return None
    clean = code_tokens(code)
    findings = []
    for source in ("max_retries", "timeout_limit"):
        latches = [match for match in re.finditer(
            r"\b(?P<target>" + IDENT + r")\s*<=\s*"
            + re.escape(source) + r"\s*;", clean)
            if match["target"] != source]
        if not latches:
            port = re.search(r"\b" + re.escape(source) + r"\b", clean)
            line = clean.count("\n", 0, port.start()) + 1 if port else 1
            findings.append((line, f"`{source}` is never latched on accepted start"))
            continue
        raw_condition = next((branch for branch in _if_begin_branches(clean)
                              if re.search(r"\b" + re.escape(source) + r"\b",
                                           branch[1])), None)
        if raw_condition is not None:
            line = clean.count("\n", 0, raw_condition[0]) + 1
            findings.append((
                line,
                f"control condition at line {line} uses live `{source}` instead of "
                f"the retained `{latches[0]['target']}` value",
            ))
    if findings:
        return ToolResult(
            "failed",
            "Retry limits are not held for the active transaction: "
            + "; ".join(detail for _, detail in findings)
            + ". Latch both inputs on accepted start and use only those retained "
              "values until completion",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-LIMIT-LATCH-001",
             "location": {"file": "candidate.sv", "line": findings[0][0]}})
    return ToolResult("passed", "Both explicit retry limits are latched and used")


def check_retry_idle_scope(code: str, prompt: str,
                           features=()) -> ToolResult | None:
    """Reject busy-only events placed at the top of an explicit idle-ignore chain."""
    if ("retry_controller" not in set(features or ())
            or not re.search(r"\bidle\s+ignores\s+response\s+and\s+cancel\b",
                             prompt, re.I)):
        return None
    clean = code_tokens(code)
    active_bodies = []
    for _, process_body, _, _ in _procedural_processes(clean):
        reset_branch = next((branch for branch in _if_begin_branches(process_body)
                             if re.search(r"\brst\w*\b", branch[1], re.I)
                             and branch[4] == "begin"), None)
        if reset_branch is not None and reset_branch[5] is not None:
            active_bodies.append(reset_branch[5][0])
    for active_body in active_bodies:
        for branch_start, condition, _, _, _, _ in _if_begin_branches(active_body):
            if not (re.fullmatch(r"\s*cancel\s*", condition)
                    or re.fullmatch(r"\s*response_valid\s*", condition)
                    or (re.search(r"\bwait_count\b", condition)
                        and re.search(r"\b\w*timeout\w*\b", condition))):
                continue
            depth = 0
            for token in re.finditer(r"\b(?:begin|end)\b", active_body[:branch_start]):
                depth += 1 if token[0] == "begin" else -1
            prefix = active_body[max(0, branch_start - 16):branch_start]
            if depth > 0 or re.search(r"\belse\s*$", prefix):
                continue
            line = clean.count("\n", 0, clean.find(active_body) + branch_start) + 1
            return ToolResult(
                "failed",
                f"Busy-only event condition `{condition.strip()}` is an unguarded "
                f"top-level branch at line {line}. Idle must ignore cancel, response "
                "and timeout; branch on idle/start first and place those events only "
                "in the busy arm",
                True,
                {"diagnostic_code": "FODEX-STATIC-RETRY-IDLE-SCOPE-001",
                 "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No proven busy-only event escapes the busy arm")


def check_retry_timeout_path(code: str, prompt: str,
                             features=()) -> ToolResult | None:
    """Reject a timeout branch that always terminates despite allowed retries."""
    if ("retry_controller" not in set(features or ())
            or not re.search(r"failed\s+response\s+or\s+timeout\s+retries",
                             prompt, re.I)):
        return None
    clean = code_tokens(code)
    for branch_start, condition, body, _, _, _ in _if_begin_branches(clean):
        if (not re.search(r"\bwait_count\b", condition)
                or not re.search(r"\b\w*timeout\w*\b", condition)):
            continue
        terminal = (re.search(r"\bbusy\s*<=\s*(?:1\s*'\s*[bB]\s*)?0\s*;", body)
                    and re.search(
                        r"\bdone_pulse\s*<=\s*(?:1\s*'\s*[bB]\s*)?1\s*;", body))
        retry_increment = re.search(
            r"\b(?P<count>" + IDENT + r")\s*<=\s*(?P=count)\s*\+\s*"
            r"(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", body)
        retry_pulse = re.search(
            r"\battempt_pulse\s*<=\s*(?:1\s*'\s*[bB]\s*)?1\s*;", body)
        if not terminal or retry_increment is not None or retry_pulse is not None:
            continue
        line = clean.count("\n", 0, branch_start) + 1
        return ToolResult(
            "failed",
            f"Timeout branch at line {line} always clears busy and pulses done, with "
            "no retry increment or attempt pulse. The explicit contract gives timeout "
            "the same retry-at-bound decision as a failed response",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-TIMEOUT-PATH-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No proven timeout path bypasses available retries")


def check_retry_start_clears_result(code: str, prompt: str,
                                    features=()) -> ToolResult | None:
    """Reject a proven accepted start that leaves the previous success result set."""
    if ("retry_controller" not in set(features or ())
            or not (re.search(
                r"clear(?:s)?\s+success_out\s+on\s+(?:every\s+accepted\s+|new\s+)?start",
                prompt, re.I)
                    or re.search(
                        r"accepted\s+start[^.!?\n]{0,200}\bclear(?:s)?\s+success_out\b",
                        prompt, re.I))):
        return None
    clean = code_tokens(code)
    result_state = "success_out"
    alias = re.search(
        r"\bassign\s+success_out\s*=\s*(?P<alias>" + IDENT + r")\s*;", clean)
    if alias is not None and alias["alias"] != "success_out":
        result_state = alias["alias"]
    for branch_start, condition, body, _, _, _ in _if_begin_branches(clean):
        if not re.search(r"\bstart\b", condition):
            continue
        accepted_start = (
            re.search(r"\bbusy\s*<=\s*(?:1\s*'\s*[bB]\s*)?1\s*;", body)
            and (re.search(r"\battempt_pulse\s*<=\s*(?:1\s*'\s*[bB]\s*)?1\s*;", body)
                 or re.search(
                     r"\b" + IDENT
                     + r"(?:attempt|attempts|used|count)" + IDENT
                     + r"\s*<=\s*(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", body, re.I)))
        if not accepted_start:
            continue
        if re.search(
                r"\b" + re.escape(result_state)
                + r"\s*<=\s*(?:1\s*'\s*[bB]\s*)?0\s*;", body):
            return ToolResult(
                "passed", "Accepted retry start clears the retained success result")
        line = clean.count("\n", 0, branch_start) + 1
        return ToolResult(
            "failed",
            f"Accepted-start branch at line {line} sets busy and issues the initial "
            f"attempt but does not clear retained result `{result_state}`. A successful "
            "previous operation can therefore leak success into the new operation. Clear "
            "that sole result state in the same accepted-start branch",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-START-CLEAR-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No proven accepted-start result-retention hazard detected")


def check_retry_terminal_wait_clear(code: str, prompt: str,
                                    features=()) -> ToolResult | None:
    """Reject a proven terminal retry branch that keeps an explicitly reset wait count."""
    if ("retry_controller" not in set(features or ())
            or not re.search(
                r"\bat\s+the\s+bound\b[^.!?]{0,180}\breset\s+wait_count\s+to\s+"
                r"(?:\d+\s*'\s*[bBdDhH]\s*)?0\b", prompt, re.I)):
        return None
    clean = code_tokens(code)

    def public_state(name: str) -> str:
        alias = re.search(
            r"\bassign\s+" + re.escape(name) + r"\s*=\s*(?P<alias>"
            + IDENT + r")\s*;", clean)
        return (alias["alias"] if alias is not None and alias["alias"] != name
                else name)

    def assigned(body: str, name: str, value: int) -> bool:
        return re.search(
            r"\b" + re.escape(name) + r"\s*<=\s*"
            r"(?:\d+\s*'\s*[bBdDhH]\s*)?0*" + str(value) + r"\s*;",
            body) is not None

    def begin_stack(position: int) -> tuple[int, ...]:
        stack = []
        for token in re.finditer(r"\b(?:begin|end)\b", clean[:position]):
            if token[0] == "begin":
                stack.append(token.start())
            elif stack:
                stack.pop()
        return tuple(stack)

    wait_state = public_state("wait_count")
    busy_state = public_state("busy")
    done_state = public_state("done_pulse")
    zero_assignments = tuple(re.finditer(
        r"\b" + re.escape(wait_state) + r"\s*<=\s*"
        r"(?:\d+\s*'\s*[bBdDhH]\s*)?0+\s*;", clean))

    for branch_start, condition, _, _, else_kind, else_data in \
            _if_begin_branches(clean):
        if (else_kind != "begin" or else_data is None
                or not re.search(r"\b\w*attempt\w*\b", condition, re.I)
                or not re.search(r"\b\w*(?:max_?retries|retr(?:y|ies)|limit)\w*\b",
                                 condition, re.I)):
            continue
        terminal_body, terminal_start, _ = else_data
        if (not assigned(terminal_body, busy_state, 0)
                or not assigned(terminal_body, done_state, 1)):
            continue
        if assigned(terminal_body, wait_state, 0):
            continue

        branch_stack = begin_stack(branch_start)
        inherited_default = False
        for match in zero_assignments:
            if match.start() >= branch_start:
                continue
            assignment_stack = begin_stack(match.start())
            if (assignment_stack
                    and assignment_stack == branch_stack[:len(assignment_stack)]):
                inherited_default = True
                break
        if inherited_default:
            continue
        line = clean.count("\n", 0, terminal_start) + 1
        return ToolResult(
            "failed",
            f"Terminal retry branch at line {line} clears `{busy_state}` and pulses "
            f"`{done_state}` at the attempt bound but does not reset retained wait "
            f"state `{wait_state}`. The task explicitly requires `wait_count=0` on "
            "failed completion; assign that sole wait state in the terminal branch "
            "without changing the retained attempts-used value",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-WAIT-CLEAR-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No proven terminal retry wait-count retention hazard detected")


def _complex_module_scope(clean: str) -> bool:
    return bool(re.search(r"`(?!timescale\b|default_nettype\b)", clean) or re.search(
        r"\b(?:extern|package|interface|program|checker|class)\b", clean))


def _duplicate_module_definition(clean: str) -> tuple[str, int, int] | None:
    """Find a proven duplicate in flat, literal module declarations.

    Do not interpret macros, extern prototypes or nested scopes. Those need the
    compiler; counting their textual names can reject legal alternatives. The
    caller supplies the offset-preserving code view, never the original source.
    """
    if _complex_module_scope(clean):
        return None
    declarations = []
    in_module = False
    for token in re.finditer(r"\b(?:module|endmodule)\b", clean):
        if token[0] == "endmodule":
            if not in_module:
                return None
            in_module = False
            continue
        if in_module:
            return None
        name = re.match(r"\s+(?:(?:automatic|static)\s+)?(" + IDENT +
                        r")(?=\s|[;#(])", clean[token.end():])
        if name is None:
            return None
        declarations.append((name[1], clean.count("\n", 0, token.start()) + 1))
        in_module = True
    if in_module:
        return None
    seen = {}
    for name, line in declarations:
        if name in seen:
            return name, seen[name], line
        seen[name] = line
    return None


def _ansi_redeclaration(clean: str, top: str) -> dict[str, Any] | None:
    """Recognize a simple ANSI port redeclared in the module's declaration prefix.

    Stop at the first unsupported statement or scope. In particular, function,
    task, procedural and generate-local variables may legally shadow ports.
    Non-ANSI and symbolic/parameterized headers are left to the compiler.
    """
    if _complex_module_scope(clean):
        return None
    ports = module_ports(clean, top)
    header = re.search(_top_declaration(top) + r"\s*\((.*?)\)\s*;", clean, re.S)
    if not ports or header is None:
        return None
    offset = header.end()
    declaration = re.compile(
        r"\s*(?:wire|reg|logic)\s+(?:(?:signed|unsigned)\s+)?"
        r"(?:\[\s*\d+\s*:\s*\d+\s*\]\s*)?"
        r"(?P<names>" + IDENT + r"(?:\s*,\s*" + IDENT + r")*)\s*;")
    enum_typedef = re.compile(
        r"\s*typedef\s+enum\b[^{};]*\{[^{}]*\}\s*(?P<name>" + IDENT
        + r")\s*;", re.S)
    typedef_names = set()
    while True:
        match = declaration.match(clean, offset)
        if match is not None:
            for name in re.finditer(IDENT, match["names"]):
                if name[0] in ports:
                    position = match.start("names") + name.start()
                    port = re.search(r"(?<![A-Za-z0-9_$])" + re.escape(name[0])
                                     + r"(?![A-Za-z0-9_$])", header[1])
                    assert port is not None  # The port was parsed from this header.
                    return {"module": top, "port": name[0], "declaration_lines": [
                        clean.count("\n", 0, header.start(1) + port.start()) + 1,
                        clean.count("\n", 0, position) + 1]}
            offset = match.end()
            continue
        enum_match = enum_typedef.match(clean, offset)
        if enum_match is not None:
            typedef_names.add(enum_match["name"])
            offset = enum_match.end()
            continue
        typed = re.match(
            r"\s*(?P<type>" + IDENT + r")\s+(?P<names>" + IDENT
            + r"(?:\s*,\s*" + IDENT + r")*)\s*;", clean[offset:])
        if typed is not None and typed["type"] in typedef_names:
            offset += typed.end()
            continue
        break
    return None


# 端口接口一致性检查：比对生成的代码端口与题目规格要求是否吻合
def prompt_ports(prompt: str) -> list[dict[str, Any]] | None:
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


def _specified_prompt_ports(prompt: str, top: str) -> tuple[
        list[dict[str, Any]] | None, dict[str, Any]] | None:
    """Read only the first explicitly introduced interface block.

    This is a small supported prose format, not a natural-language oracle.
    A recognized but incomplete block must not fall back to scanning examples
    elsewhere in the prompt. Ordinary unlabelled lists stay advisory.
    """
    first = re.search(r"^[ \t]*-[ \t]*(?:input|output|inout)\b", prompt, re.M)
    if first is None:
        return None
    prefix = " ".join(prompt[:first.start()].split())
    introduction = re.fullmatch(
        r"(?i:(?:I would like you to )?(?:implement|design|write) (?:a |the )?"
        r"module (?:named )?)(?P<top>" + IDENT + r")"
        r"(?i: with (?:the following|this) interface)[.:]"
        r"(?: (?P<default>(?i:All input and output ports are (?:one|1) bit "
        r"unless otherwise specified)\.))?", prefix)
    if introduction is None or introduction["top"] != top:
        return None
    lines = prompt[first.start():].splitlines()
    block = []
    for line in lines:
        if line.strip() and not re.match(r"[ \t]*-[ \t]*", line):
            break
        block.append(line)
    while block and not block[-1].strip():
        block.pop()
    start_line = prompt.count("\n", 0, first.start()) + 1
    evidence = {"source": "prompt_specification",
                "specification_lines": [start_line, start_line + len(block) - 1]}
    rows = prompt_ports("\n".join(block))
    if (rows is None or len(rows) != sum(bool(line.strip()) for line in block)
            or any(p["width"] <= 0 for p in rows)):
        return None, {**evidence, "reason": "incomplete_prompt_interface"}
    if not introduction["default"] and any(
            not re.search(r"\(\s*\d+\s*(?:bits?|位)\s*\)\s*$", line)
            for line in block if line.strip()):
        return None, {**evidence, "reason": "unspecified_prompt_width"}
    # A second, incompatible declaration of this top is contradictory evidence,
    # not permission to choose whichever interface happens to fit the candidate.
    declarations = re.findall(_top_declaration(top) + r"\s*(?=[(#;])", code_tokens(prompt))
    if len(declarations) > 1:
        return None, {**evidence, "reason": "conflicting_prompt_interface"}
    declared = interface_ports(prompt, top)
    if declarations and declared is None:
        return None, {**evidence, "reason": "expected_interface_unresolved"}
    expected = {p["name"]: (p["direction"], p["width"]) for p in rows}
    if declared is not None and expected != {
            name: (p.direction, p.width) for name, p in declared.items()}:
        return None, {**evidence, "reason": "conflicting_prompt_interface"}
    return rows, evidence


def _interface_differences(expected: dict[str, Any], actual: dict[str, Any], *,
                           prose: bool) -> dict[str, Any]:
    """Keep machine-readable fields instead of asking repair to parse repr()."""
    def fields(port):
        if prose:
            return {"direction": port[0], "width": port[1]}
        return {"direction": port.direction, "width": port.width,
                "packed_range": list(port.packed_range) if port.packed_range else None,
                "signed": port.signed}

    return {"missing_ports": sorted(expected.keys() - actual.keys()),
            "extra_ports": sorted(actual.keys() - expected.keys()),
            "changed_ports": [
                {"name": name, "expected": fields(expected[name]),
                 "actual": fields(actual[name])}
                for name in sorted(expected.keys() & actual.keys())
                if expected[name] != actual[name]]}


def _ambiguous_top_header(clean: str, top: str) -> bool:
    """Do not select one textual branch or a nested declaration as the top."""
    declarations = list(re.finditer(_top_declaration(top) + r"\s*(?=[(#;])", clean))
    if len(declarations) != 1:
        return True
    prefix = clean[:declarations[0].start()]
    depth = 0
    for directive in re.finditer(r"`(?:ifdef|ifndef|endif)\b", prefix):
        depth += -1 if directive[0] == "`endif" else 1
        if depth < 0:
            return True
    if depth:
        return True
    # Count opening/closing scopes even when a name is masked (escaped), uses
    # a macro, or precedes imports. A closed helper must not obscure the top;
    # an unclosed outer module must. Ordinary prose uses of 'module' do neither.
    opening = re.compile(
        r"\s+(?:(?:automatic|static)\s+)?" + IDENT + r"\s*(?=[(#;])|"
        r"\s*(?=[`(#;])|"
        r"\s+(?:automatic|static)\s*(?=[`(#;])|"
        r"\s+(?:(?:automatic|static)\s+)?(?:" + IDENT + r"\s+)?import\b")
    module_depth = 0
    for token in re.finditer(r"\b(?:module|endmodule)\b", prefix):
        if token[0] == "endmodule":
            if module_depth == 0:
                return True
            module_depth -= 1
        elif opening.match(prefix, token.end()):
            module_depth += 1
    return module_depth != 0


def check_interface(code: str, prompt: str, interface: str, top: str) -> ToolResult:
    clean = code_tokens(code)
    duplicate = _duplicate_module_definition(clean)
    if duplicate:
        name, first, second = duplicate
        return ToolResult(
            "failed", f"Duplicate module definition '{name}' at lines {first} and {second}; "
            "return one definition per module, preserving distinct helper modules", True,
            evidence={"module": name, "declaration_lines": [first, second]})
    top_unresolved = not re.search(_top_declaration(top), clean)
    if top_unresolved and not _complex_module_scope(clean):
        return ToolResult("failed", f"Required module {top} is missing", True)
    ambiguous = _ambiguous_top_header(clean, top)
    redeclaration = None if ambiguous else _ansi_redeclaration(clean, top)
    if redeclaration:
        first, second = redeclaration["declaration_lines"]
        return ToolResult(
            "failed", f"ANSI port '{redeclaration['port']}' declared at line {first} "
            f"is redeclared in the module body at line {second}; preserve the required "
            "interface. For a procedural output, declare the variable once in the ANSI "
            "header if allowed; if the port must remain a net, use a distinct internal "
            "variable and a continuous assignment to the port. Remove the duplicate "
            "body declaration while preserving its drivers and behavior", True,
            evidence=redeclaration)
    actual = interface_ports(code, top)
    advisory = not interface.strip()
    evidence = {"source": "prompt_advisory" if advisory else "interface"}
    if advisory:
        specification = _specified_prompt_ports(prompt, top)
        if specification is not None:
            rows, evidence = specification
        else:
            rows = prompt_ports(prompt)
        expected = ({p["name"]: (p["direction"], p["width"]) for p in rows}
                    if rows is not None else None)
    else:
        expected = interface_ports(interface, top)
        if _ambiguous_top_header(code_tokens(interface), top):
            expected = None
            evidence["reason"] = "expected_interface_unresolved"
    if expected is None or actual is None or ambiguous:
        # A compiler may establish syntax, but cannot resolve an ambiguous task.
        # Neither uncertainty is a passed interface or an actionable RTL failure.
        reason = (evidence.get("reason", "expected_interface_unparsed")
                  if expected is None else "candidate_top_unresolved" if top_unresolved
                  else "candidate_interface_unresolved" if ambiguous
                  else "candidate_interface_unparsed")
        return ToolResult(
            "unknown", ("Required interface cannot be established from the supplied specification"
                        if expected is None else
                        "Candidate port syntax is outside the textual check; interface confirmation required"),
            evidence={**evidence, "diagnostic_code": reason,
                      "expected_supported": expected is not None,
                      "actual_supported": actual is not None and not ambiguous,
                      "requires_candidate_diagnostics": (
                          expected is not None and evidence["source"] != "prompt_advisory")})
    if advisory:
        # 题面表格只写了端口名、方向和位宽，就只检查这三项。
        # 只有题目给出了完整端口声明，才进一步检查 [7:0]/[0:7] 和 signed 是否一致。
        actual = {name: (port.direction, port.width) for name, port in actual.items()}
    if expected == actual:
        return ToolResult("passed", "Textual port check matches; functional behavior unverified",
                          evidence=evidence)
    if _complex_module_scope(clean) or len(re.findall(_top_declaration(top), clean)) != 1:
        return ToolResult(
            "unknown", "Textual mismatch needs preprocessing or scope resolution before attribution",
            evidence={**evidence, "diagnostic_code": "candidate_interface_unresolved",
                      "expected_supported": True, "actual_supported": False,
                      "requires_candidate_diagnostics": evidence["source"] != "prompt_advisory"})
    detail = f"Expected ports {expected}; observed {actual}"
    differences = _interface_differences(expected, actual, prose=advisory)
    evidence = {**evidence, **differences, "diagnostic_code": "interface_mismatch"}
    if advisory and evidence["source"] == "prompt_advisory":
        return ToolResult("unknown", "Advisory prompt mismatch; inspect prose for typos. " + detail,
                          evidence={**evidence, "diagnostic_code": "advisory_interface_mismatch"})
    summary = (f"Missing ports: {differences['missing_ports']}; "
               f"extra ports: {differences['extra_ports']}; "
               f"changed ports: {differences['changed_ports']}")
    return ToolResult(
        "failed", detail + ". Public interface mismatch. " + summary
        + ". Preserve required ports and internal state behavior; internal signals "
        "belong in the module body, not the public port list.", True, evidence=evidence)
