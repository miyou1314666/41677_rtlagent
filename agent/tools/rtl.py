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


def _top_declaration(top: str) -> str:
    return (r"\bmodule\s+(?:(?:automatic|static)\s+)?" + re.escape(top)
            + r"(?=\s|[;#(])")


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
    clean = code_tokens(code)
    pattern = re.compile(
        r"(?:\(\s*)?(?P<left>" + IDENT + r")\s*\+\s*(?P<right>" + IDENT + r")"
        r"\s*(?:\))?\s*(?P<operator>>=?)\s*(?P<width>\d+)\s*'\s*"
        r"(?P<base>[bBdDhHoO])\s*(?P<digits>[0-9a-fA-F_xXzZ?]+)")
    if ports is not None:
        for match in pattern.finditer(clean):
            width = int(match["width"])
            value = _sized_literal_value(match["base"], match["digits"])
            operands = (ports.get(match["left"]), ports.get(match["right"]))
            if (width <= 0 or value != (1 << width) - 1
                    or any(port is None or port.signed or port.width != width
                           for port in operands)):
                continue
            line = clean.count("\n", 0, match.start()) + 1
            expression = (f"{match['left']} + {match['right']} "
                          f"{match['operator']} {match['width']}'"
                          f"{match['base']}{match['digits']}")
            return ToolResult(
                "failed",
                f"Unsigned saturating-add comparison at line {line} uses the "
                f"same-width expression `{expression}`; its carry can be discarded "
                f"before the comparison. Zero-extend both {width}-bit operands, add "
                f"them into an explicit {width + 1}-bit intermediate, compare that "
                "full value with the widened maximum, then narrow only the selected result",
                True,
                {"diagnostic_code": "FODEX-STATIC-ARITH-WIDTH-001",
                 "location": {"file": "candidate.sv", "line": line}})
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


def _matched_literal_value(match: re.Match) -> int | None:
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


def _ansi_redeclaration(clean: str, top: str) -> dict | None:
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
    while match := declaration.match(clean, offset):
        for name in re.finditer(IDENT, match["names"]):
            if name[0] in ports:
                position = match.start("names") + name.start()
                port = re.search(r"(?<![A-Za-z0-9_$])" + re.escape(name[0])
                                 + r"(?![A-Za-z0-9_$])", header[1])
                return {"module": top, "port": name[0], "declaration_lines": [
                    clean.count("\n", 0, header.start(1) + port.start()) + 1,
                    clean.count("\n", 0, position) + 1]}
        offset = match.end()
    return None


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


def _specified_prompt_ports(prompt: str, top: str) -> tuple[list[dict] | None, dict] | None:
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


def _interface_differences(expected: dict, actual: dict, *, prose: bool) -> dict:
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
