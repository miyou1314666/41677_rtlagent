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


def _simple_packed_declarations(clean: str):
    """Yield literal-width bare declarations; unsupported forms stay unknown."""
    for declaration in re.finditer(
            r"\b(?:logic|wire|reg)\s+(?:(?P<sign>signed|unsigned)\s+)?"
            r"\[\s*(?P<msb>\d+)\s*:\s*(?P<lsb>\d+)\s*\]\s*"
            r"(?P<names>[^;]+);", clean):
        try:
            width = abs(int(declaration["msb"]) - int(declaration["lsb"])) + 1
        except ValueError:
            continue
        names = [name.strip() for name in declaration["names"].split(",")]
        if all(re.fullmatch(IDENT, name) for name in names):
            for name in names:
                yield name, width, declaration["sign"] == "signed"


def check_saturating_add_width(code: str, top: str,
                               features=()) -> ToolResult | None:
    """Reject one proven carry-losing idiom in explicit unsigned saturation.

    Recognize direct same-width carry loss, or a sole widened sum compared with
    its own maximum before truncation into a narrower clamped public result.
    Other arithmetic/data-flow shapes remain for elaboration and simulation.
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
                f"full value against {width + 1}'d{value}. The numeric saturation "
                f"limit remains {value}, not {width + 1}'d{2 * value + 1}; widening "
                "its representation must not raise the destination's limit. Then "
                "narrow only the selected result",
                True,
                {"diagnostic_code": "FODEX-STATIC-ARITH-WIDTH-001",
                 "location": {"file": "candidate.sv", "line": line}})
        declarations = {}
        for name, declared_width, signed in _simple_packed_declarations(clean):
            declarations.setdefault(name, []).append((declared_width, signed))
        for position, condition, body, _, else_kind, else_block in _if_begin_branches(clean):
            comparison = re.fullmatch(
                r"\s*(?P<sum>" + IDENT + r")\s*>\s*(?P<bits>\d+)\s*'\s*"
                r"(?P<base>[bBdDhHoO])\s*(?P<digits>[0-9a-fA-F_xXzZ?]+)\s*",
                condition)
            if comparison is None or else_kind != "begin":
                continue
            name = comparison["sum"]
            declared = declarations.get(name, [])
            if len(declared) != 1 or declared[0][1]:
                continue
            wide_width = declared[0][0]
            bound = _sized_literal_value(comparison["base"], comparison["digits"])
            try:
                bound_width = int(comparison["bits"])
            except ValueError:
                continue
            if (wide_width < 2 or bound is None or bound <= 0
                    or bound_width != wide_width or bound.bit_length() != wide_width
                    or bound & (bound + 1)):
                continue
            # Four uses only: declaration, unique extended add, comparison and
            # low-bit result. Other carry/range checks can make this redundant
            # branch harmless, so their additional uses leave it unclassified.
            if len(re.findall(r"\b" + re.escape(name) + r"\b", clean)) != 4:
                continue
            writes = re.findall(r"\b" + re.escape(name) + r"\s*(?:<=|=(?!=))", clean)
            addition = re.search(
                r"\b" + re.escape(name) + r"\s*=(?!=)\s*\{\s*1'[bB]0\s*,\s*"
                r"(?P<left>" + IDENT + r")\s*\}\s*\+\s*\{\s*1'[bB]0\s*,\s*"
                r"(?P<right>" + IDENT + r")\s*\}\s*;", clean)
            width = wide_width - 1
            if len(writes) != 1 or addition is None or any(
                    ports.get(addition[operand]) is None
                    or ports[addition[operand]].signed
                    or ports[addition[operand]].width != width
                    for operand in ("left", "right")):
                continue
            otherwise = else_block[0]
            if re.search(r"\b(?:if|case|for|while|function|task)\b", body + otherwise):
                continue
            narrowed = re.search(
                r"\b(?P<target>" + IDENT + r")\s*=(?!=)\s*" + re.escape(name)
                + r"\s*\[\s*" + str(width - 1) + r"\s*:\s*0\s*\]\s*;", otherwise)
            if narrowed is None:
                continue
            target = narrowed["target"]
            if not any(port.direction == "output" and not port.signed
                       and port.width == width and _signal_drives_port(clean, target, output)
                       for output, port in ports.items()):
                continue
            clamp = re.search(
                r"\b" + re.escape(target) + r"\s*=(?!=)\s*(?P<bits>\d+)\s*'\s*"
                r"(?P<base>[bBdDhHoO])\s*(?P<digits>[0-9a-fA-F_xXzZ?]+)\s*;", body)
            if clamp is None or clamp["bits"] != str(width):
                continue
            limit = (1 << width) - 1
            if _sized_literal_value(clamp["base"], clamp["digits"]) != limit:
                continue
            line = clean.count("\n", 0, position) + 1
            return ToolResult(
                "failed", f"Widened sum `{name}` near line {line} compares against "
                f"{bound}, the {wide_width}-bit temporary maximum, before truncation "
                f"into a {width}-bit result clamped at {limit}. That comparison "
                "cannot detect destination overflow. Preserve the original numeric "
                f"limit: compare against {wide_width}'d{limit}, not {wide_width}'d{bound}. "
                "Widen the representation, not the saturation value; preserve all "
                "specified modes, control priorities and exact-boundary behavior",
                True, {"diagnostic_code": "FODEX-STATIC-ARITH-LIMIT-001",
                       "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "passed",
        "No direct unsigned saturation width or limit contradiction was found")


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


def check_reset_event_control(code: str, prompt: str, top: str,
                              features=()) -> ToolResult | None:
    """Reject a reset edge in event control when the task explicitly says synchronous."""
    if "sequential" not in set(features or ()):
        return None
    contract = re.search(
        r"\b(?P<signal>" + IDENT + r")\s+is\s+an?\s+active-(?:low|high)\s+"
        r"(?P<timing>synchronous|asynchronous)\s+reset\b", prompt, re.I)
    if contract is not None:
        reset = contract["signal"]
        timing = contract["timing"].lower()
    else:
        timing_only = re.search(
            r"\bactive-(?:low|high)\s+"
            r"(?P<timing>synchronous|asynchronous)\s+reset\b", prompt, re.I)
        ports = module_ports(code, top)
        reset_ports = tuple(
            name for name, port in (ports or {}).items()
            if (port.direction == "input"
                and re.fullmatch(r"(?:rst|reset)(?:_n)?", name, re.I)))
        if timing_only is None or len(reset_ports) != 1:
            return None
        reset = reset_ports[0]
        timing = timing_only["timing"].lower()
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


def check_cleared_output_values(code: str, prompt: str, top: str,
                                features=()) -> ToolResult | None:
    """Reject a proven nonzero reset/clear value for outputs explicitly cleared."""
    if "sequential" not in set(features or ()):
        return None
    contract = re.search(
        r"\beither\s+clears\s+(?P<targets>[A-Za-z0-9_$,\s]+)\.",
        prompt, re.I)
    ports = module_ports(code, top)
    if contract is None or ports is None:
        return None
    targets = {
        name for name in re.findall(IDENT, contract["targets"])
        if name.lower() != "and" and name in ports
        and ports[name].direction == "output"
    }
    controls = {
        name for name, port in ports.items()
        if port.direction == "input"
        and re.fullmatch(r"(?:rst|reset)(?:_n)?|clear", name, re.I)
    }
    if not targets or not controls:
        return None

    clean = code_tokens(code)
    aliases = {name: name for name in targets}
    for output in targets:
        alias = re.search(
            r"\bassign\s+" + re.escape(output) + r"\s*=\s*(?P<alias>"
            + IDENT + r")\s*;", clean)
        if alias is not None:
            aliases[output] = alias["alias"]

    literal_pattern = (
        r"(?P<value>(?:\d+\s*)?'\s*[bBdDhHoO]\s*[0-9a-fA-F_xXzZ?]+|"
        r"'\s*[01]|\d+)"
    )

    def literal_value(text: str) -> int | None:
        value = re.sub(r"\s+", "", text)
        if re.fullmatch(r"'[01]", value):
            return int(value[-1])
        if value.isdigit():
            return int(value)
        sized = re.fullmatch(
            r"(?P<size>\d+)'(?P<base>[bBdDhHoO])(?P<digits>[0-9a-fA-F_xXzZ?]+)",
            value)
        if sized is None:
            return None
        return _sized_literal_value(sized["base"], sized["digits"])

    for _, process_body, process_start, _ in _procedural_processes(clean):
        for _, condition, branch_body, branch_start, _, _ in _if_begin_branches(
                process_body):
            if not any(re.search(r"\b" + re.escape(control) + r"\b", condition)
                       for control in controls):
                continue
            for output in sorted(targets):
                storage = aliases[output]
                assignment = re.search(
                    r"\b" + re.escape(storage) + r"\s*(?:<=|=(?!=))\s*"
                    + literal_pattern + r"\s*;", branch_body)
                if assignment is None:
                    continue
                value = literal_value(assignment["value"])
                if value in (None, 0):
                    continue
                line = clean.count(
                    "\n", 0, process_start + branch_start + assignment.start()) + 1
                return ToolResult(
                    "failed",
                    f"The task explicitly clears output `{output}`, but its direct "
                    f"state `{storage}` receives nonzero `{assignment['value']}` in "
                    f"the reset/clear branch at line {line}. Replace every "
                    f"`{storage} <= {assignment['value']}` (or blocking equivalent) "
                    f"in all reset and clear branches with `{storage} <= '0`. Do "
                    "not retain an all-ones sentinel: the first valid sample "
                    "already initializes the tracked state. Apply the same exact "
                    "zero assignment to every listed cleared output/state",
                    True,
                    {"diagnostic_code": "FODEX-STATIC-CLEAR-VALUE-001",
                     "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "passed", "No explicit cleared output was proven to receive a nonzero value")


def check_unreferenced_cleared_outputs(code: str, prompt: str, top: str,
                                      features=()) -> ToolResult | None:
    """Reject an explicitly reset-cleared output never used beyond its header.

    This is deliberately not general driver analysis: any body reference leaves
    the signal for compilation/simulation. Implicit connections, preprocessing,
    escaped names and multiple modules are outside this narrow proof.
    """
    if "sequential" not in set(features or ()):
        return None
    contract = re.search(
        r"\breset(?:\s+assertion)?\s+(?:immediately\s+)?clears?\s+"
        r"(?P<targets>[A-Za-z_$][A-Za-z0-9_$,\s]+)\.", prompt, re.I)
    ports = module_ports(code, top)
    if contract is None or ports is None:
        return None
    clean = code_tokens(code)
    if (re.search(r"`|\.\s*\*", clean)
            or re.search(r"\\[^\s]+", strip_comments(code))
            or len(re.findall(r"\bmodule\b", clean)) != 1):
        return None
    module = re.search(
        r"\bmodule\s+" + re.escape(top)
        + r"\s*\((?P<header>.*?)\)\s*;(?P<body>.*?)\bendmodule\b",
        clean, re.S)
    if module is None:
        return None
    output_names = {name for name, port in ports.items() if port.direction == "output"}
    targets = (output_names if re.fullmatch(r"(?:every|all)\s+outputs?",
                                          contract["targets"].strip(), re.I)
               else output_names & set(re.findall(IDENT, contract["targets"])))
    missing = sorted(name for name in targets
                     if not re.search(r"\b" + re.escape(name) + r"\b", module["body"]))
    if not missing:
        return ToolResult("passed", "No explicitly cleared output is absent from the module body")
    first = re.search(r"\b" + re.escape(missing[0]) + r"\b", module["header"])
    line = clean.count("\n", 0, module.start("header") + first.start()) + 1
    return ToolResult(
        "failed",
        "The task explicitly requires reset to clear "
        + ", ".join(f"`{name}`" for name in missing)
        + ", but these public outputs are never referenced after the ANSI header "
        "and have no RTL driver. Updating a similarly named internal register "
        "does not drive the public port. Write each public output in its single "
        "clocked owner, or connect it exactly once to the correctly reset internal "
        "state with a continuous assignment; preserve the specified edge and latency",
        True,
        {"diagnostic_code": "FODEX-STATIC-UNDRIVEN-CLEARED-OUTPUT-001",
         "location": {"file": "candidate.sv", "line": line}})


def check_arithmetic_right_shift_signedness(code: str, prompt: str, top: str,
                                            features=()) -> ToolResult | None:
    """Reject direct arithmetic shifts of an unsigned port in a signed-shift task."""
    if ("arithmetic_signedness" not in set(features or ())
            or not re.search(
                r"\b(?:arithmetic(?:ally)?\s+(?:right\s+)?shift|"
                r"shift\s+right\s+arithmetically)\b", prompt, re.I)
            or not re.search(r"\b(?:signed|two['’]?s\s+complement)\b", prompt, re.I)):
        return None
    ports = module_ports(code, top)
    if ports is None:
        return None
    clean = code_tokens(code)
    dual_mode = bool(re.search(
        r"\b(?:logical(?:ly)?\s+(?:right\s+)?shift|"
        r"shift\s+right\s+logically|zero\s+fill)\b", prompt, re.I))

    def shifted_atom(pattern: str) -> bool:
        for expression in re.finditer(pattern, clean):
            start, end = expression.span()
            # Only balanced grouping preserves the atom's signed type. A
            # function/type cast such as $unsigned($signed(data)) does not.
            while True:
                before = clean[:start].rstrip()
                after = end
                while after < len(clean) and clean[after].isspace():
                    after += 1
                if not before.endswith("(") or clean[after:after + 1] != ")":
                    break
                opening = len(before) - 1
                if (re.search(r"[\w$)\]']\s*$", clean[:opening])
                        or _balanced_delimiter_end(clean, opening, "(", ")") != after + 1):
                    break
                start, end = opening, after + 1
            if (not re.search(r"[!&|^~]\s*$", clean[:start])
                    and re.match(r"\s*>>>", clean[end:])):
                return True
        return False

    def has_signed_form(operand: str, width: int) -> bool:
        if shifted_atom(r"\$signed\s*\(\s*" + re.escape(operand) + r"\s*\)"):
            return True
        for alias, alias_width, is_signed in _simple_packed_declarations(clean):
            if alias_width != width:
                continue
            if alias in ports:
                continue
            # A cast of a unique same-width copy has the same sign bit as
            # casting the port. Other shapes do not establish equivalence.
            writes = re.findall(r"\b" + re.escape(alias) + r"\s*(?:<=|=(?!=))", clean)
            if len(writes) != 1 or not re.search(
                    r"\b" + re.escape(alias) + r"\s*=(?!=)\s*"
                    + re.escape(operand) + r"\s*;", clean):
                continue
            if shifted_atom(r"\$signed\s*\(\s*" + re.escape(alias) + r"\s*\)"):
                return True
            if is_signed and shifted_atom(r"\b" + re.escape(alias) + r"\b"):
                return True
        return False

    for shift in re.finditer(
            r"\b(?P<operand>" + IDENT + r")\s*>>>", clean):
        operand = shift["operand"]
        port = ports.get(operand)
        if port is None or port.direction != "input" or port.signed:
            continue
        # An unsigned left operand intentionally gives zero fill. In a task that
        # explicitly has both logical- and arithmetic-right modes, a separate
        # signed form proves that the author distinguished those modes. Do not
        # reject the unsigned expression merely because it also uses `>>>`.
        if dual_mode and has_signed_form(operand, port.width):
            continue
        line = clean.count("\n", 0, shift.start()) + 1
        return ToolResult(
            "failed",
            f"Arithmetic right shift at line {line} uses unsigned input "
            f"`{operand}` directly. In SystemVerilog, `>>>` takes its sign-fill "
            "behavior from the left operand, so this expression zero-fills. "
            f"Cast the shifted operand itself, for example `$signed({operand}) >>> "
            "amount`, while preserving the public port declaration",
            True,
            {"diagnostic_code": "FODEX-STATIC-ARSHIFT-SIGNEDNESS-001",
             "location": {"file": "candidate.sv", "line": line}})

    if dual_mode:
        for shift in re.finditer(
                r"\b(?P<operand>" + IDENT + r")\s*>>(?!>)", clean):
            operand = shift["operand"]
            port = ports.get(operand)
            if port is None or port.direction != "input" or port.signed:
                continue
            sign_bit_fill = re.search(
                r"\b" + re.escape(operand) + r"\s*\[\s*"
                + str(port.width - 1) + r"\s*\]", clean)
            if has_signed_form(operand, port.width) or sign_bit_fill is not None:
                continue
            line = clean.count("\n", 0, shift.start()) + 1
            return ToolResult(
                "failed",
                f"Dual-mode right shifter uses logical `>>` on unsigned input "
                f"`{operand}` at line {line}, but no signed arithmetic shift or "
                "explicit sign-bit fill was found. Keep `>>` for the logical "
                f"mode and use `$signed({operand}) >>> amount` (or an equivalent "
                "explicit sign fill) for the arithmetic mode",
                True,
                {"diagnostic_code": "FODEX-STATIC-ARSHIFT-SIGNEDNESS-001",
                 "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "passed", "No direct arithmetic shift of an unsigned input port was found")


def check_same_edge_next_shadow(code: str, prompt: str, top: str,
                                features=()) -> ToolResult | None:
    """Reject a narrow same-process NBA next-shadow that delays its public output."""
    if ("sequential" not in set(features or ())
            or re.search(r"\b(?:pipeline|pipelined|latency|previous\s+cycle|"
                         r"one[- ]cycle\s+delay)\b", prompt, re.I)
            or re.search(r"\bprevious\s+(?:accepted\s+)?sample\b", prompt, re.I)):
        return None
    ports = module_ports(code, top)
    if ports is None:
        return None
    first_sample = re.search(
        r"\bfirst\s+(?:valid|accepted)\s+sample\b[^.\n]{0,160}?"
        r"\binitiali[sz]es?\b(?P<targets>[^.\n]+)", prompt, re.I)
    sampled_outputs = {
        name for name, port in ports.items()
        if (first_sample is not None and port.direction == "output"
            and re.search(r"\b" + re.escape(name) + r"\b", first_sample["targets"]))}
    if not sampled_outputs and not re.search(
            r"\b(?:on\s+(?:each|a|the)\b.{0,40}\bedge|"
            r"all\s+state\s+changes\s+occur\s+on\b|"
            r"all\s+updates\s+(?:occur|are)\s+on\s+(?:the\s+)?"
            r"(?:rising|falling)\b)", prompt, re.I | re.S):
        return None
    clean = code_tokens(code)
    top_module = re.search(r"\bmodule\s+" + re.escape(top)
                           + r"\b.*?\bendmodule\b", clean, re.S)
    declarations = {}
    if top_module is not None and not re.search(r"`|\b(?:function|task)\b", top_module[0]):
        for name, width, _ in _simple_packed_declarations(top_module[0]):
            declarations.setdefault(name, []).append(width)
    state_outputs = {
        name: name for name, port in ports.items() if port.direction == "output"
    }
    for output in tuple(state_outputs.values()):
        alias = re.search(
            r"\bassign\s+" + re.escape(output) + r"\s*=\s*(?P<alias>"
            + IDENT + r")\s*;", clean)
        if alias is not None:
            state_outputs[alias["alias"]] = output
    findings = []
    for process_start, body, body_start, _ in _procedural_processes(clean):
        assigned_next = {
            match["shadow"]
            for match in re.finditer(
                r"\b(?P<shadow>(?:next_" + IDENT + r"|" + IDENT
                + r"_next))\s*<=\s*[^;]+;", body)
        }
        sampled_pairs = set()
        if (sampled_outputs and top_module is not None
                and top_module.start() <= process_start < top_module.end()
                and re.search(r"\b(?:pos|neg)edge\b", clean[process_start:body_start])):
            for consumer in re.finditer(
                    r"\b(?P<state>" + IDENT + r")\s*<=\s*(?P<shadow>" + IDENT + r")\s*;",
                    body):
                state, shadow = consumer["state"], consumer["shadow"]
                if (state not in sampled_outputs or shadow in ports
                        or declarations.get(shadow) != [ports[state].width]):
                    continue
                # Recognize only same-process NBA copies of a sampled input.
                # Blocking updates, alternative direct initializers and other
                # data-flow shapes remain unknown, not a general latency proof.
                if re.search(r"\b" + re.escape(shadow) + r"\s*=(?!=)", body):
                    continue
                producers = re.findall(r"\b" + re.escape(shadow)
                                       + r"\s*<=\s*(" + IDENT + r")\s*;", body)
                if not any(name in ports and ports[name].direction == "input"
                           and ports[name].width == ports[state].width for name in producers):
                    continue
                writes = re.findall(r"\b" + re.escape(state) + r"\s*<=\s*([^;]+);", body)
                if any(value.strip() != shadow and not re.fullmatch(
                        r"\s*(?:0|'0|\d+\s*'\s*[bBdDhHoO]\s*0+)\s*", value)
                       for value in writes):
                    continue
                sampled_pairs.add((state, shadow))
        assigned_next.update(shadow for _, shadow in sampled_pairs)
        for shadow in sorted(assigned_next):
            consumers = re.finditer(
                r"\b(?P<state>" + IDENT + r")\s*<=\s*"
                + re.escape(shadow) + r"\s*;", body)
            for consumer in consumers:
                state = consumer["state"]
                output = state_outputs.get(state)
                if output is None:
                    continue
                expected_shadows = {
                    f"next_{state}", f"{state}_next",
                    f"next_{output}", f"{output}_next",
                }
                if shadow not in expected_shadows and (state, shadow) not in sampled_pairs:
                    continue
                line = clean.count("\n", 0, body_start + consumer.start()) + 1
                findings.append((output, state, shadow, line))
    if findings:
        details = "; ".join(
            (f"`{output} <= {shadow}` at line {line}" if output == state else
             f"`{output}` state `{state} <= {shadow}` at line {line}")
            for output, state, shadow, line in findings)
        return ToolResult(
            "failed",
            "Same-edge nonblocking next-state shadow delays a required public "
            f"update: {details}. Every nonblocking right-hand side sees the "
            "pre-edge value, so compute next state with blocking assignments in "
            "a combinational process or assign each public register directly in "
            "its single clocked owner. Alternatively, retain one internal state owner "
            "and publish a continuous alias, not another nonblocking register copy. "
            "Reset/clear the retained owner and preserve the first-sample update, "
            "control priorities and invalid-edge holds",
            True,
            {"diagnostic_code": "FODEX-STATIC-NBA-NEXT-SHADOW-001",
             "location": {"file": "candidate.sv", "line": findings[0][3]}})
    return ToolResult(
        "passed", "No same-process nonblocking next-shadow public update was found")


def check_priority_selection_encoding(code: str, prompt: str, top: str,
                                      features=()) -> ToolResult | None:
    """Reject two narrow priority/round-robin encodings that reverse or misencode choice."""
    if not ({"combinational", "mixed"} & set(features or ())):
        return None
    ports = module_ports(code, top)
    if ports is None:
        return None
    clean = code_tokens(code)

    if re.search(r"\bhighest\s+numbered\s+asserted\s+bit\b", prompt, re.I):
        request = next((name for name, port in ports.items()
                        if port.direction == "input" and port.width > 1
                        and re.search(r"req|request", name, re.I)), None)
        index = next((name for name, port in ports.items()
                      if port.direction == "output"
                      and re.search(r"index|idx", name, re.I)), None)
        if request and index:
            tests = []
            pattern = re.compile(
                r"\bif\s*\(\s*" + re.escape(request)
                + r"\s*\[\s*(?P<bit>\d+)\s*\]\s*"
                  r"(?:(?:==|===)\s*1\s*'\s*b\s*(?P<value>[01])\s*)?"
                  r"\)\s*(?:begin\b\s*)?"
                + re.escape(index) + r"\s*=\s*[^;]+;", re.I)
            for match in pattern.finditer(clean):
                prefix = clean[max(0, match.start() - 8):match.start()]
                if re.search(r"\belse\s*$", prefix, re.I):
                    continue
                tests.append((int(match["bit"]), match.start(), match["value"]))
            if (len(tests) >= 2
                    and all(tests[i][0] > tests[i + 1][0]
                            for i in range(len(tests) - 1))):
                line = clean.count("\n", 0, tests[1][1]) + 1
                zero_fallback = all(item[2] == "0" for item in tests)
                return ToolResult(
                    "failed",
                    f"Independent priority tests ending near line {line} examine "
                    f"`{request}` from high to low while repeatedly overwriting "
                    f"`{index}`. "
                    + ("Testing successive bits for zero does not encode the highest "
                       "asserted bit. " if zero_fallback else
                       "The last lower asserted bit wins. ")
                    + "Use a high-to-low `if/else if` chain, or scan low-to-high "
                      "so the required highest numbered match is the final assignment",
                    True,
                    {"diagnostic_code": "FODEX-STATIC-PRIORITY-ORDER-001",
                     "location": {"file": "candidate.sv", "line": line}})

    if (re.search(r"\bcyclic\s+order\s+starting\s+at\s+the\s+pointer\b",
                  prompt, re.I)
            and re.search(r"\bimmediately\s+after\s+the\s+granted\s+one\b",
                          prompt, re.I)):
        request = ports.get("request")
        grant = ports.get("grant")
        if (request is not None and grant is not None
                and request.direction == "input" and grant.direction == "output"
                and request.width == grant.width and grant.width > 1):
            whole_index = re.search(
                r"\bgrant\s*=\s*(?P<index>idx|index)\s*;", clean, re.I)
            pointer_step = re.search(
                r"\b(?P<pointer>" + IDENT + r")\s*<=\s*"
                r"(?P=pointer)\s*\+\s*[^;]+;", clean)
            if whole_index is not None or pointer_step is not None:
                first = whole_index or pointer_step
                assert first is not None
                line = clean.count("\n", 0, first.start()) + 1
                findings = []
                if whole_index is not None:
                    findings.append(
                        "the one-hot `grant` vector receives a binary index instead "
                        "of setting `grant[index]`")
                if pointer_step is not None:
                    findings.append(
                        f"`{pointer_step['pointer']}` advances from its old start "
                        "rather than from the selected requester")
                return ToolResult(
                    "failed",
                    "Round-robin selection is misencoded: " + "; ".join(findings)
                    + ". Keep the first cyclic match, drive exactly its one-hot bit, "
                      "and retain that winning index in a combinational "
                      "`selected_idx`. On accepted advance assign "
                      "`pointer <= selected_idx + 1`, never `pointer <= pointer + 1`. "
                      "Set `selected_idx = idx` in the same first-match branch "
                      "that sets `grant[idx] = 1`",
                    True,
                    {"diagnostic_code": "FODEX-STATIC-ROUND-ROBIN-SELECT-001",
                     "location": {"file": "candidate.sv", "line": line}})
            pointer_declaration = re.search(
                r"\b(?:logic|reg)\b[^;]*\b(?P<pointer>(?:"
                r"[A-Za-z_][A-Za-z0-9_$]*(?:pointer|ptr)[A-Za-z0-9_$]*|"
                r"pointer|ptr))\b[^;]*;", clean, re.I)
            accesses = list(re.finditer(
                r"\brequest\s*\[\s*(?P<index>[^\]]+)\]", clean, re.I))
            if pointer_declaration is not None and accesses:
                pointer = pointer_declaration["pointer"]
                pointer_pattern = r"\b" + re.escape(pointer) + r"\b"
                selected_advance = re.search(
                    pointer_pattern + r"\s*<=\s*(?P<selected>" + IDENT
                    + r")\s*\+\s*[^;]+;", clean)
                old_pointer_wrap = re.search(
                    r"\bif\s*\(\s*" + re.escape(pointer)
                    + r"\s*(?:==|===)\s*[^)]+\)\s*begin\b[\s\S]*?\b"
                    + re.escape(pointer) + r"\s*<=\s*"
                    r"(?:\d+\s*'\s*[bBdDhH]\s*)?0+\s*;", clean)
                if selected_advance is not None and old_pointer_wrap is not None:
                    line = clean.count("\n", 0, old_pointer_wrap.start()) + 1
                    return ToolResult(
                        "failed",
                        f"Round-robin pointer update near line {line} first advances "
                        f"from `{selected_advance['selected']}` but then conditionally "
                        f"overwrites it based on sampled-old `{pointer}`. Remove the "
                        "old-pointer wrap branch; for four requesters the two-bit "
                        "`selected_idx + 1` result wraps requester 3 to 0 naturally",
                        True,
                        {"diagnostic_code": "FODEX-STATIC-ROUND-ROBIN-WRAP-001",
                         "location": {"file": "candidate.sv", "line": line}})
                pointer_in_selection = False
                for _, body, _, _ in _procedural_processes(clean):
                    body_accesses = list(re.finditer(
                        r"\brequest\s*\[\s*(?P<index>[^\]]+)\]", body, re.I))
                    if not body_accesses:
                        continue
                    pointer_in_selection = any(
                        re.search(pointer_pattern, access["index"])
                        for access in body_accesses)
                    for access in body_accesses:
                        index = access["index"].strip()
                        if pointer_in_selection or not re.fullmatch(IDENT, index):
                            continue
                        pointer_in_selection = bool(re.search(
                            r"\b" + re.escape(index)
                            + r"\s*=(?!=)[^;]*" + pointer_pattern, body))
                    pointer_in_selection = pointer_in_selection or bool(re.search(
                        r"\b(?:case\s*\(\s*" + re.escape(pointer)
                        + r"\b|if\s*\([^)]*" + pointer_pattern + r")", body))
                    if pointer_in_selection:
                        break
                if not pointer_in_selection:
                    line = clean.count("\n", 0, accesses[0].start()) + 1
                    return ToolResult(
                        "failed",
                        f"Round-robin request selection at line {line} never uses "
                        f"the starting pointer `{pointer}`; scanning `request[idx]` "
                        "from fixed index zero implements fixed priority. Derive a "
                        "cyclic index such as `(pointer + offset) % requester_count`, "
                        "test `request[cyclic_idx]`, retain only the first match, and "
                        "save that same cyclic index as `selected_idx` for the "
                        "accepted pointer update",
                        True,
                        {"diagnostic_code": "FODEX-STATIC-ROUND-ROBIN-POINTER-001",
                         "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "passed", "No reversed priority overwrite or round-robin encoding hazard was found")


def check_bcd_increment_encoding(code: str, prompt: str, top: str,
                                 features=()) -> ToolResult | None:
    """Reject direct contradictions in an explicit packed-BCD increment."""
    if ("combinational" not in set(features or ())
            or not re.search(r"\bbcd\s*\[\s*7\s*:\s*4\s*\].*"
                             r"\bbcd\s*\[\s*3\s*:\s*0\s*\]",
                             prompt, re.I | re.S)
            or not re.search(r"\b09\s+becomes\s+10\b", prompt, re.I)
            or not re.search(r"\bgreater\s+than\s+9\b.*\bclear\s+carry\b",
                             prompt, re.I | re.S)):
        return None
    ports = module_ports(code, top)
    if ports is None or "bcd" not in ports or "carry" not in ports:
        return None
    clean = code_tokens(code)
    module = re.search(r"\bmodule\s+" + re.escape(top)
                       + r"\b(?P<body>.*?)\bendmodule\b", clean, re.S)
    if module is not None and not re.search(
            r"`|\b(?:function|task)\b", module["body"]):
        body = module["body"]
        declarations = {}
        for name, width, _ in _simple_packed_declarations(body):
            declarations.setdefault(name, []).append(width)
        for extraction in re.finditer(
                r"\b(?P<digit>" + IDENT + r")\s*(?:<=|=(?!=))\s*"
                r"bcd\s*\[\s*(?:7\s*:\s*4|3\s*:\s*0)\s*\]\s*;", body):
            digit = extraction["digit"]
            widths = declarations.get(digit, [])
            if (len(widths) != 1 or widths[0] >= 4 or not re.search(
                    r"\b" + re.escape(digit)
                    + r"\s*(?:[<>]=?|==|!=)\s*(?:\d+\s*'\s*[dD]\s*)?0*9\b",
                    body)):
                continue
            line = clean.count("\n", 0, module.start("body")
                               + extraction.start()) + 1
            return ToolResult(
                "failed",
                f"BCD digit `{digit}` at line {line} copies a four-bit nibble "
                f"into a {widths[0]}-bit variable before comparing it to nine. "
                "This truncates both valid and invalid digits. Use at least four "
                "bits for each decimal digit and its next value; validate the "
                "original nibbles before enable/pass-through and preserve decimal "
                "09/99 rollover and the specified invalid carry value",
                True,
                {"diagnostic_code": "FODEX-STATIC-BCD-DIGIT-WIDTH-001",
                 "location": {"file": "candidate.sv", "line": line}})
    carry_state = "carry"
    alias = re.search(
        r"\bassign\s+carry\s*=\s*(?P<alias>" + IDENT + r")\s*;", clean)
    if alias is not None:
        carry_state = alias["alias"]

    # A computed next digit exceeding nine is not the original invalid-input
    # predicate: its carry can be legitimate or its branch unreachable. Only
    # recognize raw nibbles and single-assignment continuous aliases of them.
    original_digits = [r"bcd\[7:4\]", r"bcd\[3:0\]"]
    if module is not None and not re.search(r"`|\b(?:function|task)\b", module["body"]):
        for digit_alias in re.finditer(
                r"\bassign\s+(?P<name>" + IDENT + r")\s*=\s*"
                r"bcd\s*\[\s*(?:7\s*:\s*4|3\s*:\s*0)\s*\]\s*;", module["body"]):
            name = digit_alias["name"]
            writes = re.findall(r"\b" + re.escape(name) + r"\s*(?:<=|=(?!=))",
                                module["body"])
            if len(writes) == 1:
                original_digits.append(re.escape(name))
    invalid_digit = re.compile(
        r"(?:" + "|".join(original_digits) + r")>(?:\d+'[dD])?0*9")
    for _, condition, body, body_start, _, _ in _if_begin_branches(clean):
        terms = re.sub(r"[\s()]", "", condition).split("||")
        if not all(invalid_digit.fullmatch(term) for term in terms):
            continue
        bad_carry = re.search(
            r"\b" + re.escape(carry_state)
            + r"\s*(?:<=|=(?!=))\s*(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;",
            body)
        if bad_carry is None:
            continue
        line = clean.count("\n", 0, body_start + bad_carry.start()) + 1
        return ToolResult(
            "failed",
            f"The invalid-BCD branch near line {line} asserts `{carry_state}`, "
            "but the task requires any digit above nine to produce 00 with carry "
            "cleared. Clear carry for invalid digits, then implement decimal "
            "ones rollover (09 to 10) and assert carry only for 99 to 00",
            True,
            {"diagnostic_code": "FODEX-STATIC-BCD-INVALID-CARRY-001",
             "location": {"file": "candidate.sv", "line": line}})

    binary_increment = re.search(
        r"\b(?P<target>" + IDENT + r")\s*(?:<=|=(?!=))\s*"
        r"bcd\s*\+\s*(?:\d+\s*'\s*[dDhHbB]\s*)?0*1\s*;", clean, re.I)
    if binary_increment is not None:
        line = clean.count("\n", 0, binary_increment.start()) + 1
        return ToolResult(
            "failed",
            f"Packed BCD is incremented as a binary byte at line {line}. That "
            "makes 09 become 0A instead of 10. Update the ones nibble, roll it "
            "from nine to zero while incrementing tens, and map 99 to 00 with "
            "carry; preserve invalid-digit and disabled behavior",
            True,
            {"diagnostic_code": "FODEX-STATIC-BCD-BINARY-INCREMENT-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No direct packed-BCD increment contradiction was found")


def check_gray_uses_new_binary(code: str, prompt: str, top: str,
                               features=()) -> ToolResult | None:
    """Reject a registered Gray output derived from the pre-edge binary value."""
    if ("sequential" not in set(features or ())
            or not re.search(r"\breflected\s+Gray\s+encoding\b", prompt, re.I)
            or not re.search(r"\bnew\s+binary\s+value\b", prompt, re.I)):
        return None
    ports = module_ports(code, top)
    if (ports is None or "binary" not in ports or "gray" not in ports
            or ports["binary"].direction != "output"
            or ports["gray"].direction != "output"):
        return None
    clean = code_tokens(code)
    for _, body, body_start, _ in _procedural_processes(clean):
        branch_bodies = [(body, 0)] + [
            (branch, branch_start)
            for _, _, branch, branch_start, _, _ in _if_begin_branches(body)
        ]
        for branch, branch_start in branch_bodies:
            binary_update = re.search(
                r"\bbinary\s*<=\s*(?P<next>[^;]+);", branch)
            gray_update = re.search(r"\bgray\s*<=\s*(?P<value>[^;]+);", branch)
            if binary_update is None or gray_update is None:
                continue
            next_value = binary_update["next"].strip()
            if re.fullmatch(
                    r"\s*(?:'0|\d+(?:\s*'\s*[bBdDhH]\s*0+)?)\s*",
                    next_value):
                continue
            if not re.search(r"\bbinary\b", gray_update["value"]):
                continue
            if (re.fullmatch(IDENT, next_value)
                    and re.search(r"\b" + re.escape(next_value) + r"\b",
                                  gray_update["value"])):
                continue
            line = clean.count(
                "\n", 0, body_start + branch_start + gray_update.start()) + 1
            return ToolResult(
                "failed",
                f"Registered `gray` at line {line} is derived from sampled-old "
                "`binary` while `binary` is updated on the same edge. Compute one "
                "new-binary expression and assign both `binary` and "
                "`gray = new_binary ^ (new_binary >> 1)` from that expression",
                True,
                {"diagnostic_code": "FODEX-STATIC-GRAY-OLD-BINARY-001",
                 "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No sampled-old binary Gray update was found")


def check_invalid_procedural_syntax(code: str) -> ToolResult:
    """Reject narrow compiler-invalid forms, without claiming to parse SV."""
    clean = code_tokens(code)
    event = re.search(r"\balways_(?P<kind>comb|latch)\s*@", clean)
    if event is not None:
        line = clean.count("\n", 0, event.start()) + 1
        return ToolResult(
            "failed",
            f"`always_{event['kind']}` at line {line} cannot have an explicit "
            "event control. Remove the `@(...)`; the specialized procedure "
            "already defines its sensitivity semantics",
            True,
            {"diagnostic_code": "FODEX-STATIC-ALWAYS-EVENT-001",
             "location": {"file": "candidate.sv", "line": line}})
    negative = re.search(
        r"\b(?P<width>\d+)\s*'\s*(?P<signed>[sS]?)"
        r"(?P<base>[bBdDhHoO])\s*-\s*(?P<magnitude>\d+)", clean)
    if negative is not None:
        line = clean.count("\n", 0, negative.start()) + 1
        width = int(negative["width"])
        magnitude = int(negative["magnitude"])
        replacement_width = (
            width + 1 if magnitude >= (1 << max(0, width - 1)) else width)
        replacement = (
            f"-{replacement_width}'s{negative['base'].lower()}{magnitude}")
        return ToolResult(
            "failed",
            f"Sized literal at line {line} puts the minus sign after the base "
            "specifier, which is invalid SystemVerilog. Replace this exact token "
            f"with `{replacement}`: the unary minus must precede the sized "
            "signed literal. Do not retain any `<width>'sd-<magnitude>` spelling. "
            "Widen first when the positive magnitude is not representable in the "
            "original signed width; narrowing the final negative result may occur "
            "only at its destination",
            True,
            {"diagnostic_code": "FODEX-STATIC-NEGATIVE-LITERAL-001",
             "location": {"file": "candidate.sv", "line": line}})
    for module in re.finditer(r"\bmodule\b.*?\bendmodule\b", clean, re.S):
        body = module[0]
        # Only inspect procedure-free, macro-free modules. Complex scopes and
        # event/process parsing remain the compiler's responsibility.
        if re.search(r"`|\b(?:always(?:_(?:ff|comb|latch))?|initial|final|"
                     r"function|task|generate|endgenerate|clocking|property|"
                     r"sequence|class)\b", body):
            continue
        assignment = re.search(
            r";\s*(?P<target>" + IDENT + r")\s*(?:\[[^;\]]+\]\s*)?"
            r"(?:<=|=(?!=))", body)
        if assignment is None:
            continue
        line = clean.count("\n", 0, module.start()
                           + assignment.start("target")) + 1
        return ToolResult(
            "failed",
            f"Assignment to `{assignment['target']}` at line {line} is a bare "
            "procedural assignment at module scope, with no always/initial "
            "process. Put combinational assignments and if/else branches inside "
            "one `always_comb begin ... end` with complete defaults, or use "
            "legal continuous `assign` statements. Do not leave procedural "
            "assignments or runtime conditionals directly in the module body",
            True,
            {"diagnostic_code": "FODEX-STATIC-MODULE-PROCEDURAL-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No directly proven invalid procedural syntax found")


def check_transparent_latch_structure(code: str, prompt: str) -> ToolResult | None:
    """Reject a proven edge-triggered substitute for a required transparent latch."""
    if not re.search(
            r"\b(?:transparent\s+(?:[A-Za-z0-9_-]+\s+){0,3}latch|"
            r"level-sensitive\s+(?:storage|latch))\b", prompt, re.I):
        return None
    clean = code_tokens(code)
    edge_process = re.search(
        r"\b(?P<kind>always_ff|always)\b\s*@\s*\([^)]*"
        r"\b(?P<edge>posedge|negedge)\b[^)]*\)", clean, re.S)
    if edge_process is not None:
        line = clean.count("\n", 0, edge_process.start()) + 1
        return ToolResult(
            "failed",
            f"A required transparent latch is implemented by an edge-triggered "
            f"`{edge_process['kind']}` process at line {line}. Replace the whole "
            "storage process with level-sensitive logic: use `always_latch` without "
            "an event control (or an equivalent complete level-sensitive event list), "
            "handle asynchronous reset first, assign the data while the gate is "
            "asserted, and omit the final else so the value is held. Never use "
            "`posedge` or `negedge` of the gate as a transparency condition",
            True,
            {"diagnostic_code": "FODEX-STATIC-LATCH-EDGE-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "passed", "No edge-triggered substitute for the required transparent latch was found")


def check_uncommitted_next_state(code: str, features=()) -> ToolResult | None:
    """Reject the narrow FSM form that computes next_state but never commits it."""
    if "sequential" not in set(features or ()):
        return None
    clean = code_tokens(code)
    declaration = re.search(
        r"\b(?:logic|reg|[A-Za-z_][A-Za-z0-9_$]*_t)\b[^;]*"
        r"\bstate\s*,\s*next_state\b[^;]*;", clean)
    if declaration is None:
        return None
    next_write = _assignment_pattern("next_state").search(clean)
    state_used = re.search(r"\b(?:if\s*\(\s*state\b|case\s*\(\s*state\b)", clean)
    state_commit = re.search(r"\bstate\s*(?:<=|=(?!=))\s*next_state\b", clean)
    if next_write is None or state_used is None or state_commit is not None:
        return ToolResult(
            "passed", "No uncommitted `next_state` FSM pattern was found")
    line = clean.count("\n", 0, next_write.start()) + 1
    return ToolResult(
        "failed",
        f"`next_state` is assigned at line {line} and `state` controls the FSM, but "
        "the candidate never commits `state <= next_state`. Add exactly one clocked "
        "state update after synchronous reset, or remove `next_state` and update "
        "`state` directly in the transition branches; do not leave `state` held at "
        "its reset value",
        True,
        {"diagnostic_code": "FODEX-STATIC-NEXT-STATE-COMMIT-001",
         "location": {"file": "candidate.sv", "line": line}})


def check_one_cycle_done_pulse_clear(code: str, prompt: str,
                                     top: str) -> ToolResult | None:
    """Reject two proven ways an explicitly one-cycle done pulse cannot behave."""
    if not (re.search(
            r"\bclear\s+done_pulse\s+on\s+(?:all|every)\s+other\s+"
            r"(?:(?:non-reset|nonreset)\s+)?(?:edge|cycle)s?\b", prompt, re.I)
            or re.search(r"\bclear\s+done_pulse\s+by\s+default\b", prompt, re.I)):
        return None
    ports = module_ports(code, top)
    if ports is None or "done_pulse" not in ports:
        return None
    clean = code_tokens(code)
    pulse = "done_pulse"
    alias = re.search(
        r"\bassign\s+done_pulse\s*=\s*(?P<alias>" + IDENT + r")\s*;", clean)
    if alias is not None and alias["alias"] != pulse:
        pulse = alias["alias"]
    high = re.compile(
        r"\b" + re.escape(pulse) + r"\s*<=\s*"
        r"(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;")
    low = re.compile(
        r"\b" + re.escape(pulse) + r"\s*<=\s*"
        r"(?:\d+\s*'\s*[bBdDhH]\s*)?0+\s*;")

    def block_depth(text: str, position: int) -> int:
        depth = 0
        for token in re.finditer(r"\b(?:begin|end)\b", text[:position]):
            depth += 1 if token[0] == "begin" else -1
        return depth

    def top_level_assignment(text: str, pattern: re.Pattern) -> bool:
        return any(block_depth(text, match.start()) == 0
                   for match in pattern.finditer(text))

    branches = list(_if_begin_branches(clean))
    for index, first in enumerate(branches):
        if high.search(first[2]) is None:
            continue
        for later in branches[index + 1:]:
            if (later[1].strip() == first[1].strip()
                    and low.search(later[2]) is not None):
                line = clean.count("\n", 0, later[0]) + 1
                return ToolResult(
                    "failed",
                    f"The same condition `{first[1].strip()}` assigns `{pulse}` high "
                    f"and then low again near line {line}; the later nonblocking "
                    "assignment wins, so the required done pulse is never observed. "
                    "Default the pulse low once at the top of the non-reset edge and "
                    "override it high only in the completion branch",
                    True,
                    {"diagnostic_code": "FODEX-STATIC-DONE-PULSE-OVERWRITE-001",
                     "location": {"file": "candidate.sv", "line": line}})

    busy = "busy"
    busy_alias = re.search(
        r"\bassign\s+busy\s*=\s*(?P<alias>" + IDENT + r")\s*;", clean)
    if busy_alias is not None and busy_alias["alias"] != busy:
        busy = busy_alias["alias"]
    for _, process_body, process_start, _ in _procedural_processes(clean):
        if high.search(process_body) is None:
            continue
        reset_branch = next((branch for branch in _if_begin_branches(process_body)
                             if re.search(r"\brst\w*\b", branch[1], re.I)
                             and branch[4] == "begin"), None)
        if reset_branch is None or reset_branch[5] is None:
            continue
        active_body, active_start, _ = reset_branch[5]
        if top_level_assignment(active_body, low):
            return ToolResult(
                "passed", "The one-cycle done pulse has a non-reset default clear")
        idle_body = None
        idle_offset = 0
        for branch in _if_begin_branches(active_body):
            if block_depth(active_body, branch[0]) != 0:
                continue
            condition = branch[1]
            if re.fullmatch(r"\s*!\s*" + re.escape(busy) + r"\s*", condition):
                idle_body, idle_offset = branch[2], branch[3]
                break
            if (re.fullmatch(r"\s*" + re.escape(busy) + r"\s*", condition)
                    and branch[4] == "begin" and branch[5] is not None):
                idle_body, idle_offset, _ = branch[5]
                break
        if idle_body is None:
            continue
        start_branch = next((
            branch for branch in _if_begin_branches(idle_body)
            if block_depth(idle_body, branch[0]) == 0
            and re.search(r"\bstart\b", branch[1], re.I)), None)
        if start_branch is None or top_level_assignment(idle_body, low):
            continue
        else_clears = (start_branch[4] == "begin"
                       and start_branch[5] is not None
                       and top_level_assignment(start_branch[5][0], low))
        if else_clears:
            continue
        line = clean.count("\n", 0, process_start + active_start + idle_offset) + 1
        return ToolResult(
            "failed",
            f"`{pulse}` can retain its completed high value on an idle edge with "
            f"start=0 near line {line}. Assign `{pulse} <= 1'b0` unconditionally "
            "at the top of every non-reset clock edge, before busy/start branches, "
            "and override it high only on completion",
            True,
            {"diagnostic_code": "FODEX-STATIC-DONE-PULSE-CLEAR-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No proven one-cycle done-pulse clear hazard was found")


def _zero_timeout_elapsed_clear(clean: str, prompt: str, top: str,
                                elapsed_state: str) -> ToolResult | None:
    """Prove a terminal zero-limit clear in a bounded, last busy-arm chain."""
    if not re.search(r"\b(?:retain|hold)\s+elapsed\b[^.;\n]{0,100}"
                     r"\bafter\s+completion\b", prompt, re.I):
        return None
    if re.search(r"\b(?:zero[- ]limit|timeout_limit\s+zero)\b[^.;\n]{0,100}"
                 r"\b(?:clear|reset|zero)\b[^.;\n]{0,30}\belapsed\b", prompt, re.I):
        return None
    module = re.search(r"\bmodule\s+" + re.escape(top) + r"\b.*?\bendmodule\b", clean, re.S)
    if module is None or re.search(r"`|\b(?:function|task)\b", module[0]):
        return None
    busy = "busy"
    alias = re.search(r"\bassign\s+busy\s*=\s*(" + IDENT + r")\s*;", module[0])
    if alias:
        busy = alias[1]
    zero = r"(?:'0|0|\d+\s*'\s*[bBdDhHoO]\s*0[0_]*)"
    zero_condition = re.compile(r"(?:timeout_limit\s*===?\s*" + zero
                                + r"|" + zero + r"\s*===?\s*timeout_limit)\Z")
    write = re.compile(r"\b" + re.escape(elapsed_state) + r"\s*<=\s*([^;]+);")
    for process_start, process, process_body_start, _ in _procedural_processes(clean):
        if not module.start() <= process_start < module.end():
            continue
        if re.search(r"\bposedge\s+clk\b", clean[process_start:process_body_start]) is None:
            continue
        for _, condition, body, body_start, else_kind, else_block in _if_begin_branches(process):
            predicate = re.sub(r"\s+", "", condition).strip("()")
            if predicate == busy:
                busy_body, busy_start = body, body_start
            elif predicate == "!" + busy and else_kind == "begin":
                busy_body, busy_start, _ = else_block
            else:
                continue
            # A later process write could override this branch; leave it unknown.
            if write.search(process[busy_start + len(busy_body):]):
                continue
            for _, test, branch, branch_start, next_kind, next_block in _if_begin_branches(busy_body):
                if zero_condition.fullmatch(test.strip().strip("()")) is None:
                    continue
                if next_kind != "begin" or write.search(busy_body[next_block[2]:]):
                    continue
                if re.search(r"\b(?:if|case|for|while)\b", branch):
                    continue
                assignments = list(write.finditer(branch))
                if len(assignments) != 1 or re.fullmatch(zero, assignments[0][1].strip()) is None:
                    continue
                if re.search(r"\b" + re.escape(busy) + r"\s*<=\s*" + zero + r"\s*;", branch) is None:
                    continue
                line = clean.count("\n", 0, process_body_start + busy_start
                                   + branch_start + assignments[0].start()) + 1
                return ToolResult(
                    "failed",
                    f"Zero-limit completion clears `{elapsed_state}` near line {line}, "
                    "but accumulated elapsed must be retained until reset or a new start. "
                    "The live timeout_limit can become zero after progress. Remove the "
                    f"zero-limit `{elapsed_state} <= 0` write and hold current elapsed "
                    "(omit that assignment or self-assign). Ack also holds elapsed. "
                    "Nonzero busy/completion edges must still publish elapsed + 1; "
                    "clear elapsed only on reset or accepted start",
                    True, {"diagnostic_code": "FODEX-STATIC-TIMEOUT-ZERO-ELAPSED-HOLD-001",
                           "location": {"file": "candidate.sv", "line": line}})
    return None


def check_handshake_timeout_progress(code: str, prompt: str,
                                     top: str) -> ToolResult | None:
    """Reject a sampled-old shadow counter for an explicit next-elapsed timeout."""
    if not (re.search(r"\bnext\s+elapsed\s+value\b", prompt, re.I)
            and re.search(r"\btimeout_limit\b", prompt)
            and re.search(r"\belapsed\b", prompt)):
        return None
    ports = module_ports(code, top)
    if ports is None or not {"timeout_limit", "elapsed"} <= set(ports):
        return None
    clean = code_tokens(code)
    elapsed_state = "elapsed"
    alias = re.search(
        r"\bassign\s+elapsed\s*=\s*(?P<alias>" + IDENT + r")\s*;", clean)
    if alias is not None and alias["alias"] != elapsed_state:
        elapsed_state = alias["alias"]
    zero_clear = _zero_timeout_elapsed_clear(clean, prompt, top, elapsed_state)
    if zero_clear is not None:
        return zero_clear
    elapsed_updates = [
        match["value"].strip()
        for match in re.finditer(
            r"\b" + re.escape(elapsed_state)
            + r"\s*<=\s*(?P<value>[^;]+);", clean)
    ]
    nonprogress = re.compile(
        r"(?:" + re.escape(elapsed_state) + r"|'0|"
        r"\d+\s*'\s*[bBdDhHoO]\s*0+|0)\Z")
    if elapsed_updates and all(nonprogress.fullmatch(value)
                               for value in elapsed_updates):
        first = re.search(r"\b" + re.escape(elapsed_state) + r"\s*<=", clean)
        line = clean.count("\n", 0, first.start()) + 1 if first else 1
        return ToolResult(
            "failed",
            f"`{elapsed_state}` is only cleared or held, so it never increments on "
            f"a busy edge as required (first assignment near line {line}). Compute "
            "a widened `next_elapsed = elapsed + 1`, assign the output state from "
            "that value on every non-ack, nonzero-limit busy edge, and compare the same next value "
            "to `timeout_limit`. On ack or zero-limit completion, retain elapsed; "
            "clear it only on reset or accepted start",
            True,
            {"diagnostic_code": "FODEX-STATIC-TIMEOUT-ELAPSED-HOLD-001",
             "location": {"file": "candidate.sv", "line": line}})
    # A counter initialized to zero on start cannot supply next elapsed by an
    # old-value copy on the first busy edge, regardless of textual write order.
    for _, body, body_start, _ in _procedural_processes(clean):
        for copied in re.finditer(
                r"\b" + re.escape(elapsed_state)
                + r"\s*<=\s*(?P<count>" + IDENT + r")\s*;", body):
            counter = copied["count"]
            if counter == elapsed_state:
                continue
            increments = re.search(
                r"\b" + re.escape(counter) + r"\s*<=\s*"
                + re.escape(counter) + r"\s*\+\s*"
                r"(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", body)
            if increments is None:
                continue
            starts_at_zero = any(
                re.search(r"\bstart\b", branch[1]) is not None
                and re.search(r"\b" + re.escape(counter) + r"\s*<=\s*"
                              r"(?:\d+\s*'\s*[bBdDhH]\s*)?0+\s*;",
                              branch[2]) is not None
                for branch in _if_begin_branches(body))
            if not starts_at_zero:
                continue
            line = clean.count("\n", 0, body_start + copied.start()) + 1
            return ToolResult(
                "failed",
                f"`{elapsed_state} <= {counter}` near line {line} copies sampled-old "
                "shadow state. The shadow starts at zero and increments on a busy "
                "edge, so elapsed still shows zero on that first edge instead of "
                "one. Delete the shadow register and its assignments. Clear the "
                "public elapsed on accepted start; in each non-ack, nonzero-limit "
                f"busy branch assign `{elapsed_state} <= {elapsed_state} + 1'b1` "
                f"and complete failure when `{elapsed_state} + 1'b1 == "
                "timeout_limit`. That nonzero-limit completion branch is required. "
                "On ack or zero-limit completion, retain elapsed; clear it only on "
                "reset or accepted start",
                True,
                {"diagnostic_code": "FODEX-STATIC-TIMEOUT-NEXT-ELAPSED-001",
                 "location": {"file": "candidate.sv", "line": line}})
    shadow = re.search(
        r"\b(?P<count>" + IDENT + r")\s*<=\s*"
        + re.escape(elapsed_state) + r"\s*\+\s*"
        r"(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;[\s\S]{0,600}?\b"
        + re.escape(elapsed_state) + r"\s*<=\s*(?P=count)\s*;", clean)
    if shadow is None:
        shadow = re.search(
        r"\b(?P<count>" + IDENT + r")\s*<=\s*(?P=count)\s*\+\s*"
        r"(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;[\s\S]{0,400}?\b"
        + re.escape(elapsed_state) + r"\s*<=\s*(?P=count)\s*;", clean)
    if shadow is None:
        old_elapsed_comparison = re.search(
            r"\b" + re.escape(elapsed_state)
            + r"\s*(?:==|===)\s*timeout_limit\b", clean)
        elapsed_increment = re.search(
            r"\b" + re.escape(elapsed_state) + r"\s*<=\s*"
            + re.escape(elapsed_state) + r"\s*\+", clean)
        if old_elapsed_comparison is None or elapsed_increment is None:
            return ToolResult(
                "passed", "No sampled-old timeout progress comparison was found")
        line = clean.count("\n", 0, old_elapsed_comparison.start()) + 1
        return ToolResult(
            "failed",
            f"Timeout decision near line {line} compares sampled-old "
            f"`{elapsed_state}` with `timeout_limit` before incrementing it. "
            "Use this exact priority inside the busy branch: `if (ack)` complete "
            "success; `else if (timeout_limit == 0)` complete failure; otherwise "
            f"assign `{elapsed_state} <= {elapsed_state} + 1'b1` and complete "
            f"failure on the same edge when `{elapsed_state} + 1'b1 == "
            "timeout_limit`. On ack or zero-limit completion, retain elapsed; "
            "clear it only on reset or accepted start. Do not add or compare a shadow timeout counter",
            True,
            {"diagnostic_code": "FODEX-STATIC-TIMEOUT-OLD-ELAPSED-001",
             "location": {"file": "candidate.sv", "line": line}})
    comparison = re.search(
        r"\b" + re.escape(shadow["count"])
        + r"\s*(?:\+\s*(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*)?"
          r"(?:==|===)\s*timeout_limit\b", clean)
    if comparison is None:
        return ToolResult(
            "passed", "No sampled-old timeout shadow counter was found")
    line = clean.count("\n", 0, shadow.start()) + 1
    return ToolResult(
        "failed",
        f"Timeout progress at line {line} writes `{shadow['count']}` nonblocking "
        f"but then assigns `{elapsed_state}` from its sampled-old value and uses "
        "that old shadow in the limit decision. Delete the shadow counter. Use this exact priority "
        "inside the busy branch: `if (ack)` complete success; `else if "
        "(timeout_limit == 0)` complete failure; otherwise assign "
        f"`{elapsed_state} <= {elapsed_state} + 1'b1` and complete failure on "
        f"the same edge when `{elapsed_state} + 1'b1 == timeout_limit`. Do not "
        "compare the sampled-old elapsed value by itself. On ack or zero-limit "
        "completion, retain elapsed; clear it only on reset or accepted start",
        True,
        {"diagnostic_code": "FODEX-STATIC-TIMEOUT-NEXT-ELAPSED-001",
         "location": {"file": "candidate.sv", "line": line}})


def check_handshake_timeout_limit_use(code: str, prompt: str,
                                      top: str) -> ToolResult | None:
    """Prove one missing nonzero timeout path when the limit is only tested for zero."""
    if re.search(r"\bnext\s+elapsed\s+value\b", prompt, re.I) is None:
        return None
    ports = module_ports(code, top)
    if ports is None or not {"timeout_limit", "elapsed"} <= set(ports):
        return None
    clean = code_tokens(code)
    if "`" in clean:
        return None
    body_start = clean.find(");")
    if body_start < 0:
        return None
    body = clean[body_start + 2:]
    aliases = {"timeout_limit"}
    copies = re.compile(r"\b(?:assign\s+)?(?P<target>" + IDENT
                        + r")\s*(?:<=|=(?!=))\s*(?P<source>" + IDENT + r")\s*;")
    for _ in range(32):
        expanded = aliases | {match["target"] for match in copies.finditer(body)
                              if match["source"] in aliases}
        if expanded == aliases:
            break
        aliases = expanded
    else:
        return None
    # Remove only uninitialized simple declarations, transparent copies and
    # comparisons to zero. Any other expression using a limit alias defers the
    # encoding to behavioral verification rather than guessing its meaning.
    remaining = re.sub(
        r"\b(?:logic|wire|reg)\s+(?:signed\s+)?(?:\[[\d\s:]+\]\s*)?"
        + IDENT + r"(?:\s*,\s*" + IDENT + r")*\s*;", "", body)
    remaining = copies.sub(
        lambda match: "" if match["source"] in aliases else match[0], remaining)
    zero = r"(?:\d+\s*'\s*[bBdDhH]\s*)?0+\b"
    for alias in sorted(aliases, key=len, reverse=True):
        name = r"\b" + re.escape(alias) + r"\b"
        remaining = re.sub(name + r"\s*(?:===?|!==?)\s*" + zero,
                           "", remaining)
        remaining = re.sub(zero + r"\s*(?:===?|!==?)\s*" + name,
                           "", remaining)
    if any(re.search(r"\b" + re.escape(name) + r"\b", remaining)
           for name in aliases):
        return ToolResult("passed", "Nonzero-limit dataflow remains for behavioral verification")
    return ToolResult(
        "failed",
        "The timeout limit and its simple aliases are used only in zero tests "
        "or copies. Limits one and two therefore cannot produce their required "
        "different completion edges. Add the nonzero busy-edge path: update "
        "elapsed to elapsed + 1 and complete failure on that same edge when "
        "elapsed + 1 == timeout_limit, after ack priority and the zero-limit case",
        True,
        {"diagnostic_code": "FODEX-STATIC-TIMEOUT-NONZERO-PATH-001"})


def check_handshake_timeout_busy_hold(code: str, prompt: str,
                                      top: str) -> ToolResult | None:
    """Reject an unconditional non-reset busy clear with no busy-arm reassertion."""
    if not (re.search(r"\bnext\s+elapsed\s+value\b", prompt, re.I)
            and re.search(r"\bwhile\s+busy\s*,\s*ignore\s+start\b", prompt, re.I)):
        return None
    ports = module_ports(code, top)
    if ports is None or "busy" not in ports:
        return None
    clean = code_tokens(code)
    busy = "busy"
    alias = re.search(
        r"\bassign\s+busy\s*=\s*(?P<alias>" + IDENT + r")\s*;", clean)
    if alias is not None:
        busy = alias["alias"]
    low = re.compile(r"\b" + re.escape(busy) + r"\s*<=\s*"
                     r"(?:\d+\s*'\s*[bBdDhH]\s*)?0+\s*;")
    any_write = _assignment_pattern(busy)

    def depth(text, offset):
        return sum(1 if token[0] == "begin" else -1
                   for token in re.finditer(r"\b(?:begin|end)\b", text[:offset]))

    for _, body, body_start, _ in _procedural_processes(clean):
        for reset in _if_begin_branches(body):
            if (depth(body, reset[0]) != 0
                    or re.search(r"\brst\w*\b", reset[1], re.I) is None
                    or reset[4] != "begin" or reset[5] is None):
                continue
            active, active_start, _ = reset[5]
            default = next((m for m in low.finditer(active)
                            if depth(active, m.start()) == 0), None)
            if default is None:
                continue
            for idle in _if_begin_branches(active):
                if (depth(active, idle[0]) != 0
                        or re.fullmatch(r"\s*!\s*" + re.escape(busy) + r"\s*",
                                        idle[1]) is None
                        or idle[4] != "begin" or idle[5] is None):
                    continue
                busy_body = idle[5][0]
                # Only constant-zero writes (or no write) prove the loss of busy.
                masked = low.sub("", busy_body)
                if any_write.search(masked) is not None:
                    continue
                line = clean.count("\n", 0, body_start + active_start + default.start()) + 1
                return ToolResult(
                    "failed",
                    f"The unconditional non-reset `{busy} <= 0` near line {line} "
                    "clears an active operation on every waiting edge; the busy "
                    "arm contains no assignment that can retain it high. Remove "
                    "that busy default. Only done_pulse defaults low each edge; "
                    "busy holds until ack or the specified timeout completion",
                    True,
                    {"diagnostic_code": "FODEX-STATIC-TIMEOUT-BUSY-HOLD-001",
                     "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No unconditional waiting-state busy clear was found")


def check_serial_transmitter_progress(code: str, prompt: str,
                                      top: str) -> ToolResult | None:
    """Reject old-payload launch and undriven bit selection in a bounded serial send."""
    if not (re.search(r"\bLSB-first\b", prompt, re.I)
            and re.search(r"\bimmediately\s+presents?\s+data\s*\[\s*0\s*\]",
                          prompt, re.I)
            and re.search(r"\bcaptur(?:e|es|ed|ing)\s+data\b", prompt, re.I)):
        return None
    ports = module_ports(code, top)
    if ports is None or not {"start", "data", "tx", "busy"} <= set(ports):
        return None
    clean = code_tokens(code)
    tx_state = "tx"
    tx_alias = re.search(
        r"\b(?:assign\s+)?tx\s*=\s*(?P<alias>" + IDENT + r")\s*;", clean)
    if tx_alias is not None and tx_alias["alias"] != tx_state:
        tx_state = tx_alias["alias"]

    for _, process_body, process_start, _ in _procedural_processes(clean):
        for branch in _if_begin_branches(process_body):
            if re.search(r"\bstart\b", branch[1], re.I) is None:
                continue
            capture = re.search(
                r"\b(?P<payload>" + IDENT + r")\s*<=\s*data\s*;",
                branch[2])
            if capture is None:
                continue
            old_launch = re.search(
                r"\b" + re.escape(tx_state) + r"\s*<=\s*"
                + re.escape(capture["payload"]) + r"\s*\[\s*(?P<index>[^\]]+)\s*\]",
                branch[2])
            if old_launch is None:
                continue
            line = clean.count(
                "\n", 0, process_start + branch[3] + old_launch.start()) + 1
            return ToolResult(
                "failed",
                f"The accepted-start branch near line {line} captures `data` into "
                f"`{capture['payload']}` and drives `{tx_state}` from that register "
                "on the same edge. The nonblocking read uses the previous payload, "
                "so launch with `tx <= data[0]` directly. Set a representable next "
                "bit index/count to one on start; on each busy edge below eight, "
                "drive `tx <= captured_data[index]` and increment it; only after "
                "bit 7 has occupied its full cycle return tx high, clear busy, and "
                "pulse done. Remove any unused or undriven second bit index",
                True,
                {"diagnostic_code": "FODEX-STATIC-SERIAL-OLD-PAYLOAD-001",
                 "location": {"file": "candidate.sv", "line": line}})

    captures = {
        match["payload"]
        for match in re.finditer(
            r"\b(?P<payload>" + IDENT + r")\s*<=\s*data\s*;", clean)
    }
    for payload in sorted(captures):
        for selected in re.finditer(
                r"\b" + re.escape(payload)
                + r"\s*\[\s*(?P<index>" + IDENT + r")\s*\]", clean):
            index = selected["index"]
            if _assignment_pattern(index).search(clean) is not None:
                continue
            line = clean.count("\n", 0, selected.start()) + 1
            return ToolResult(
                "failed",
                f"Serial payload `{payload}` is selected by `{index}` near line "
                f"{line}, but `{index}` is never assigned. Use one initialized and "
                "incremented bit index/count: set it to one when start launches "
                "`data[0]`, use it to present captured bits 1 through 7, then "
                "complete only after bit 7 has occupied a full cycle",
                True,
                {"diagnostic_code": "FODEX-STATIC-SERIAL-INDEX-UNDRIVEN-001",
                 "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "passed", "No old-payload launch or undriven serial bit index was found")


def check_source_delimiters(code: str) -> ToolResult | None:
    """Reject unmatched literal delimiters in simple, non-macro candidate source."""
    clean = code_tokens(code)
    if re.search(r"`(?!timescale\b|default_nettype\b)", clean):
        return None
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for index, character in enumerate(clean):
        if character in "([{":
            stack.append((character, index))
        elif character in pairs:
            if not stack or stack[-1][0] != pairs[character]:
                line = clean.count("\n", 0, index) + 1
                return ToolResult(
                    "failed",
                    f"Unmatched `{character}` at line {line}. Balance literal "
                    "parentheses, brackets and braces before compilation",
                    True,
                    {"diagnostic_code": "FODEX-STATIC-DELIMITER-001",
                     "location": {"file": "candidate.sv", "line": line}})
            stack.pop()
    if stack:
        character, index = stack[-1]
        line = clean.count("\n", 0, index) + 1
        return ToolResult(
            "failed",
            f"Unclosed `{character}` from line {line}. Balance literal parentheses, "
            "brackets and braces before compilation",
            True,
            {"diagnostic_code": "FODEX-STATIC-DELIMITER-001",
             "location": {"file": "candidate.sv", "line": line}})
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


def _case_block(clean: str, start: int) -> tuple[str, int, int] | None:
    """Read a balanced case/endcase body after a simple case header."""
    body_start = start
    depth = 1
    for token in re.finditer(r"\b(?:case|casex|casez|endcase)\b", clean[body_start:]):
        depth += 1 if token[0].lower() != "endcase" else -1
        if depth == 0:
            body_end = body_start + token.start()
            return clean[body_start:body_end], body_start, body_start + token.end()
    return None


def _if_begin_branches(clean: str):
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
        nested_if = re.match(r"\s*", clean[else_start:])
        nested_start = else_start + nested_if.end()
        nested_header = _if_header(clean, nested_start)
        yield keyword.start(), condition, body, body_start, "if", nested_header


def _assignment_pattern(name: str) -> re.Pattern:
    return re.compile(
        r"(?m)(?:^|;|\bbegin\b|\belse\b|\)|\bassign\b)\s*"
        + re.escape(name) + r"\s*(?:<=|=(?!=))")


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
    """Reject public-output conflicts and simple retained signals with two writers."""
    ports = module_ports(code, top)
    if ports is None:
        return None
    clean = code_tokens(code)
    spans = _continuous_assignment_spans(clean)
    procedural_view = list(clean)
    for start, end in spans:
        procedural_view[start:end] = " " * (end - start)
    procedural = "".join(procedural_view)
    findings = []
    for name, port in ports.items():
        if port.direction != "output":
            continue
        continuous = re.search(
            r"\bassign\s+" + re.escape(name) + r"\s*=", clean)
        assignment = _assignment_pattern(name)
        process = assignment.search(procedural)
        process_writes = [item for item in _procedural_processes(clean)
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
            alias_assignment = _assignment_pattern(alias["alias"])
            alias_writes = [item for item in _procedural_processes(clean)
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
    internal_names = set()
    for declaration in re.finditer(r"\b(?:logic|reg)\b(?P<body>[^;]*);", clean):
        body = re.sub(r"\b(?:signed|unsigned)\b|\[[^\]]+\]", " ",
                      declaration["body"])
        for item in body.split(","):
            name = item.strip()
            if re.fullmatch(IDENT, name):
                internal_names.add(name)
    already_reported = {finding[0] for finding in findings}
    for name in sorted(internal_names - set(ports) - already_reported):
        assignment = _assignment_pattern(name)
        process_writes = [item for item in _procedural_processes(clean)
                          if assignment.search(item[1])]
        if len(process_writes) < 2:
            continue
        line = clean.count("\n", 0, process_writes[1][0]) + 1
        findings.append((
            name, line,
            f"retained internal signal `{name}` is assigned from multiple procedural "
            f"processes (another process starts at line {line})",
        ))
    if findings:
        details = "; ".join(finding[2] for finding in findings)
        retained_aliases = {}
        for name, _, _ in findings:
            if name not in ports or ports[name].direction != "output":
                continue
            alias = re.search(r"\bassign\s+" + re.escape(name)
                              + r"\s*=\s*(?P<state>" + IDENT + r")\s*;", clean)
            if (alias is None or alias["state"] not in internal_names
                    or alias["state"] in ports):
                continue
            writers = [item for item in _procedural_processes(clean)
                       if _assignment_pattern(alias["state"]).search(item[1])]
            public_writers = [item for item in _procedural_processes(clean)
                              if _assignment_pattern(name).search(item[1])]
            if (len(writers) != 1 or len(public_writers) != 1
                    or writers[0][0] != public_writers[0][0]
                    or not re.search(r"\b(?:pos|neg)edge\b",
                                     clean[writers[0][0]:writers[0][2]])):
                continue
            body = writers[0][1]
            literal_writes = list(re.finditer(
                r"\b" + re.escape(name) + r"\s*(?:<=|=(?!=))\s*"
                r"(?:\d+\s*'\s*[bBdDhHoO]\s*[0-9a-fA-F_]+|'[01]|\d+)\s*;", body))
            if len(literal_writes) != len(list(_assignment_pattern(name).finditer(body))):
                continue
            controls = [signal for signal, port in ports.items()
                        if port.direction == "input" and re.fullmatch(
                            r"(?:rst|reset)(?:_n)?|clear", signal, re.I)]
            reset_spans = [(start, start + len(branch))
                           for _, condition, branch, start, _, _ in _if_begin_branches(body)
                           if any(re.fullmatch(
                               (r"\s*!\s*" + re.escape(control) + r"\s*|\s*"
                                + re.escape(control) + r"\s*===?\s*(?:1\s*'[bB]\s*0|0)\s*")
                               if control.lower().endswith("_n") else
                               (r"\s*" + re.escape(control)
                                + r"\s*(?:===?\s*(?:1\s*'[bB]\s*1|1))?\s*"), condition)
                               for control in controls)]
            if literal_writes and all(any(start <= write.start() < end
                                          for start, end in reset_spans)
                                      for write in literal_writes):
                retained_aliases[name] = alias["state"]
        summary = (
            "Signals have conflicting owners: " + details + ". Remove every "
            "listed continuous self/alias assignment or extra procedural writer in this "
            "repair. Each retained signal/output must have one driver and one state owner; do "
            "not stop after repairing only the first listed output. For a clocked design, "
            "the direct repair is to put all retained state and output writes in one "
            "`always_ff`, delete writes to those signals from `always_comb`, and default "
            "each one-cycle pulse to zero at the start of every non-reset clock edge. "
            "Drive a public output directly, or continuously alias it to one internal "
            "register exactly once; never do both. If retaining internal registers, "
            "reset/clear and update those registers, remove procedural writes to their "
            "public aliases, and keep one continuous connection. Do not replace that "
            "connection with a separate clocked `output <= internal_state` when the "
            "internal state also updates nonblocking on that edge: it adds an old-value "
            "cycle and can restore stale data after clear. If using public registers, "
            "remove the redundant internal storage/copies instead"
        )
        if len(retained_aliases) == len(findings):
            plan = " ".join(
                f"Keep `assign {output} = {state};` and remove every procedural write "
                f"to `{output}`. In reset, clear and update branches write only `{state}` "
                "using the values required by the problem."
                for output, state in sorted(retained_aliases.items()))
            summary = (
                "Signals have conflicting owners: " + details + ". The existing "
                "internal states already have one clocked owner; use this concrete "
                "one-owner repair for every listed output: " + plan + " Do not remove "
                "these continuous connections or add a clocked public copy. Do not "
                "retain even reset-only procedural writes to the public aliases. "
                "Clocked registers hold implicitly; do not append self-copies that "
                "override an accepted update. Preserve first-sample initialization, "
                "specified reset/clear values, control priorities and invalid-edge holds")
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
            accept, _ = else_data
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
    clean = code_tokens(code)
    ports = module_ports(code, top)
    port_names = set(ports or {})
    declarations = []
    declaration_pattern = re.compile(
        r"\b(?:logic|reg)\s+(?:(?:signed|unsigned)\s+)?(?:\[[^]]+\]\s*)?"
        r"(?P<names>" + IDENT + r"(?:\s*,\s*" + IDENT + r")*)\s*;")
    masked = list(clean)
    for declaration in declaration_pattern.finditer(clean):
        declarations.extend(re.findall(IDENT, declaration["names"]))
        masked[declaration.start():declaration.end()] = " " * (declaration.end() - declaration.start())
    use_view = "".join(masked)
    semantic_shadows = set(re.findall(
        r"\b(?:current|latched|saved)_[A-Za-z0-9_$]*"
        r"(?:attempt|retry|wait|busy|success)[A-Za-z0-9_$]*\b",
        use_view, re.I))
    undeclared = sorted(semantic_shadows - set(declarations) - port_names)
    if undeclared:
        first = re.search(r"\b" + re.escape(undeclared[0]) + r"\b", use_view)
        line = use_view.count("\n", 0, first.start()) + 1
        return ToolResult(
            "failed",
            "Retry-controller state identifier is used without a declaration: "
            + ", ".join(f"`{name}`" for name in undeclared)
            + ". Remove the stale shadow reference or declare and drive exactly one "
              "retained state object; prefer the existing public output when it owns "
              "that state",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-UNDECLARED-001",
             "location": {"file": "candidate.sv", "line": line}})
    undriven = []
    for name in declarations:
        if name in port_names or not re.search(r"\b" + re.escape(name) + r"\b", use_view):
            continue
        if re.search(
                r"(?m)(?:^|;|\bbegin\b|\belse\b|\bassign\b)\s*"
                + re.escape(name) + r"\s*(?:<=|=(?!=))", use_view):
            continue
        undriven.append(name)
    if undriven:
        first = re.search(r"\b" + re.escape(undriven[0]) + r"\b", use_view)
        line = use_view.count("\n", 0, first.start()) + 1
        return ToolResult(
            "failed",
            "Retry-controller internal state is read but never assigned: "
            + ", ".join(f"`{name}`" for name in undriven)
            + ". Drive one retained state value from reset and all relevant events, or use "
              "the public registered output directly; do not compare an uninitialized mirror",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-UNDRIVEN-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult("passed", "No simple read-but-undriven retry state detected")


def check_retry_public_state_ownership(code: str, top: str,
                                       features=()) -> ToolResult | None:
    """Reject registered public retry outputs that lag nonblocking shadow state."""
    if "retry_controller" not in set(features or ()):
        return None
    clean = code_tokens(code)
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
            "failed",
            "Retry public state has a one-edge shadow/mirror path: " + details
            + ". Use each public output as its sole retained state in the one clocked "
              "process, remove the shadow and any trailing mirror assignment, and "
              "write start/retry/completion effects directly. ANSI output logic "
              "ports are already declared variables; do not redeclare them in the "
              "module body",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-PUBLIC-MIRROR-001",
             "location": {"file": "candidate.sv", "line": findings[0][2]}})
    return ToolResult("passed", "No registered retry public-state mirror detected")


def check_sequence_match_state_reachability(code: str, prompt: str, top: str,
                                            features=()) -> ToolResult | None:
    """Reject a provably delayed history match or unassignable literal match state.

    This is deliberately narrower than FSM reachability analysis. It acts only
    when a sequence detector uses a simple identifier as the case selector and
    every assignment to that identifier has a known integer literal RHS. In that
    supported shape, a case label absent from every assignment is provably
    unreachable. Symbolic, computed, enum and next-state encodings are deferred.
    """
    if "sequence_detector" not in set(features or ()):
        return None
    ports = module_ports(code, top)
    if ports is None:
        return None
    match_outputs = tuple(
        name for name, port in ports.items()
        if (port.direction == "output" and port.width == 1
            and re.search(r"(?:match|detect).*pulse|pulse.*(?:match|detect)",
                          name, re.I)))
    if not match_outputs:
        return None

    clean = code_tokens(code)
    literal = (r"(?:\d+\s*'\s*[bBdDhHoO]\s*[0-9a-fA-F_xXzZ?]+|\d+)")

    def literal_value(text: str) -> int | None:
        value = text.strip()
        while (value.startswith("(") and value.endswith(")")
               and value.count("(") == value.count(")")):
            value = value[1:-1].strip()
        plain = re.fullmatch(r"\d+", value)
        if plain is not None:
            return int(value)
        sized = re.fullmatch(
            r"\d+\s*'\s*(?P<base>[bBdDhHoO])\s*"
            r"(?P<digits>[0-9a-fA-F_xXzZ?]+)", value)
        if sized is None:
            return None
        return _sized_literal_value(sized["base"], sized["digits"])

    delayed_condition = re.compile(
        r"^\s*(?P<history>" + IDENT + r")\s*(?:==|===)\s*(?P<pattern>"
        + literal + r")\s*$", re.I)
    for _, condition, body, body_start, _, _ in _if_begin_branches(clean):
        delayed = delayed_condition.match(condition)
        if (delayed is None
                or not re.search(r"(?:history|prefix)", delayed["history"], re.I)):
            continue
        asserting_output = next((output for output in match_outputs if re.search(
            r"\b" + re.escape(output) + r"\s*(?:<=|=(?!=))\s*"
            r"(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", body)), None)
        if asserting_output is None:
            continue
        line = clean.count("\n", 0, body_start) + 1
        return ToolResult(
            "failed",
            f"Sequence match branch at line {line} asserts `{asserting_output}` "
            f"only after `{delayed['history']}` already equals the full literal "
            f"pattern `{delayed['pattern'].strip()}`. This delays the pulse until "
            "a later accepted edge. Retain only the previous L-1 accepted bits "
            "and compare `{history, current_bit}` with the L-bit pattern on the "
            "edge that accepts its final bit",
            True,
            {"diagnostic_code":
             "FODEX-STATIC-SEQUENCE-MATCH-OMITS-CURRENT-001",
             "location": {"file": "candidate.sv", "line": line}})

    case_header = re.compile(
        r"\bcase\s*\(\s*(?P<state>" + IDENT + r")\s*\)", re.I)
    item_pattern = re.compile(
        r"(?m)^[ \t]*(?P<label>" + literal
        + r")[ \t]*:[ \t]*(?:begin\b)?")
    for header in case_header.finditer(clean):
        case = _case_block(clean, header.end())
        if case is None:
            continue
        body, body_start, _ = case
        items = tuple(item_pattern.finditer(body))
        if not items:
            continue
        state = header["state"]
        assignments = tuple(re.finditer(
            r"\b" + re.escape(state)
            + r"\s*(?:<=|=(?!=))\s*(?P<rhs>[^;]+);", clean))
        if not assignments:
            continue
        assigned_values = []
        unsupported = False
        for assignment in assignments:
            value = literal_value(assignment["rhs"])
            if value is None:
                unsupported = True
                break
            assigned_values.append(value)
        if unsupported:
            continue

        for index, item in enumerate(items):
            label_value = literal_value(item["label"])
            if label_value is None:
                continue
            item_end = items[index + 1].start() if index + 1 < len(items) else len(body)
            item_body = body[item.end():item_end]
            raises_match = False
            for output in match_outputs:
                for assignment in re.finditer(
                        r"\b" + re.escape(output)
                        + r"\s*(?:<=|=(?!=))\s*(?P<value>" + literal + r")\s*;",
                        item_body):
                    if literal_value(assignment["value"]) == 1:
                        raises_match = True
                        break
                if raises_match:
                    break
            if raises_match and label_value not in assigned_values:
                line = clean.count("\n", 0, body_start + item.start()) + 1
                return ToolResult(
                    "failed",
                    f"Sequence match branch at line {line} uses literal state "
                    f"`{item['label'].strip()}`, but every assignment to "
                    f"`{state}` has a known literal RHS and none can write that "
                    "value. The only branch that asserts the match pulse is "
                    "therefore unreachable. Use an accepted-history window, or "
                    "give every matched-prefix state an actually reachable "
                    "transition from reset",
                    True,
                    {"diagnostic_code":
                     "FODEX-STATIC-SEQUENCE-UNREACHABLE-MATCH-001",
                     "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "passed", "No proven delayed-history or unreachable literal sequence match detected")


def check_retry_attempt_bound(code: str, prompt: str,
                              features=()) -> ToolResult | None:
    """Reject a proven one-short retry comparison for an explicit 1+R contract."""
    if ("retry_controller" not in set(features or ())
            or not re.search(r"\b1\s*\+\s*(?:the\s+latched\s+)?max_retries\b",
                             prompt, re.I)):
        return None
    clean = code_tokens(code)
    one = r"(?:\d+\s*'\s*[dD]\s*)?1"
    comparisons = tuple(re.finditer(
        r"\b(?P<count>" + IDENT + r")\s*(?P<operator><=?)\s*\(?\s*(?:"
        r"(?P<limit>" + IDENT + r")\b(?P<plus_one>\s*\+\s*" + one + r")?"
        r"|(?P<leading_one>" + one + r")\s*\+\s*"
        r"(?P<commuted_limit>" + IDENT + r")\b)\s*\)?",
        clean, re.I))
    def semantic_count(name: str) -> bool:
        lowered = name.lower()
        return ("pulse" not in lowered
                and any(term in lowered for term in ("attempt", "retry", "used")))

    comparison = next((item for item in comparisons
                       if semantic_count(item["count"])
                       and any(term in (item["limit"] or item["commuted_limit"]).lower()
                               for term in ("retry", "retries", "limit"))), None)
    if comparison is None:
        initialized = next((match for match in re.finditer(
            r"\b(?P<count>" + IDENT + r")\s*<=\s*"
            r"(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", clean)
            if semantic_count(match["count"])), None)
        if (initialized is not None
                and re.search(
                    r"\b" + re.escape(initialized["count"])
                    + r"\s*<=\s*" + re.escape(initialized["count"])
                    + r"\s*\+\s*(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;",
                    clean) is None):
            line = clean.count("\n", 0, initialized.start()) + 1
            return ToolResult(
                "failed",
                f"Used-attempt state `{initialized['count']}` is initialized to one "
                f"at line {line}, but no increment for a retry exists. The explicit "
                "1+max_retries contract requires a failed response or timeout to "
                "issue another attempt while below the latched bound",
                True,
                {"diagnostic_code": "FODEX-STATIC-RETRY-PATH-MISSING-001",
                 "location": {"file": "candidate.sv", "line": line}})
        return ToolResult("passed", "No proven one-short retry comparison detected")
    initialized_one = re.search(
        r"\b" + re.escape(comparison["count"])
        + r"\s*<=\s*(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", clean)
    if initialized_one is None:
        line = clean.count("\n", 0, comparison.start()) + 1
        return ToolResult(
            "failed",
            f"Retry decision at line {line} reads `{comparison['count']}`, but that "
            "used-attempt counter is never initialized to the initial attempt. Use one "
            "counter for the public attempts-used value, initialize it to one on accepted "
            "start, and compare and increment that same counter",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-COUNT-INIT-001",
             "location": {"file": "candidate.sv", "line": line}})
    has_public_attempts = re.search(
        r"\boutput\b[^;)]*\battempts_used\b", clean, re.S)
    if comparison["count"] != "attempts_used" and has_public_attempts is not None:
        public_alias = re.search(
            r"\bassign\s+attempts_used\s*=\s*"
            + re.escape(comparison["count"]) + r"\s*;", clean)
        public_initialized = re.search(
            r"\battempts_used\s*<=\s*(?:\d+\s*'\s*[bBdDhH]\s*)?0*1\s*;", clean)
        if public_alias is None and public_initialized is None:
            line = clean.count("\n", 0, initialized_one.start()) + 1
            return ToolResult(
                "failed",
                f"Internal used-attempt counter `{comparison['count']}` is initialized at "
                f"line {line}, but public `attempts_used` is neither that counter's direct "
                "alias nor initialized to one on accepted start. Use `attempts_used` as the "
                "single retained counter, or update the public value on the same events",
                True,
                {"diagnostic_code": "FODEX-STATIC-RETRY-COUNT-MIRROR-001",
                 "location": {"file": "candidate.sv", "line": line}})
    comparison_limit = comparison["limit"] or comparison["commuted_limit"]
    if "max_retries" not in comparison_limit.lower():
        return ToolResult("passed", "No proven one-short retry comparison detected")
    adjusted_limit = bool(comparison["plus_one"] or comparison["leading_one"])
    operator = comparison["operator"]
    if ((operator == "<" and adjusted_limit)
            or (operator == "<=" and not adjusted_limit)):
        return ToolResult("passed", "No proven off-by-one retry comparison detected")
    line = clean.count("\n", 0, comparison.start()) + 1
    if operator == "<=" and adjusted_limit:
        return ToolResult(
            "failed",
            f"Retry count `{comparison['count']}` starts at one, but line {line} "
            f"permits another attempt while it is less than or equal to the "
            f"already adjusted `1 + {comparison_limit}` bound. This allows one "
            "extra retry, including a second attempt when max_retries is zero. "
            "Use either `used <= latched_max_retries` or the equivalent "
            "`used < 1 + latched_max_retries`, not `<= 1 + limit`",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-BOUND-001",
             "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "failed",
        f"Retry count `{comparison['count']}` starts at one, but line {line} issues a "
        f"retry only while it is strictly less than `{comparison_limit}`. This permits "
        "too few attempts (including no retry when max_retries is one). Compare used "
        "attempts with the latched retry limit using the stated 1+R boundary",
        True,
        {"diagnostic_code": "FODEX-STATIC-RETRY-BOUND-001",
         "location": {"file": "candidate.sv", "line": line}})


def check_retry_latched_limits(code: str, prompt: str,
                               features=()) -> ToolResult | None:
    """Reject absent or bypassed latches for explicitly sampled retry limits."""
    if "retry_controller" not in set(features or ()):
        return None
    required_sources = []
    if re.search(r"\blatches?\s+both\s+limits\b", prompt, re.I):
        required_sources.extend(("max_retries", "timeout_limit"))
    for source in ("max_retries", "timeout_limit"):
        if (source not in required_sources
                and re.search(
                    r"\blatch(?:es|ed|ing)?\s+(?:the\s+)?`?"
                    + re.escape(source) + r"`?\b", prompt, re.I)):
            required_sources.append(source)
    if not required_sources:
        return None
    clean = code_tokens(code)
    findings = []
    for source in required_sources:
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
            "Explicit retry limits are not held for the active transaction: "
            + "; ".join(detail for _, detail in findings)
            + ". Latch each required input on accepted start and use only its retained "
              "value until completion",
            True,
            {"diagnostic_code": "FODEX-STATIC-RETRY-LIMIT-LATCH-001",
             "location": {"file": "candidate.sv", "line": findings[0][0]}})
    return ToolResult("passed", "Every explicit retry limit is latched and used")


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
        if reset_branch is not None:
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


def check_retry_event_pulse_defaults(code: str, prompt: str, top: str,
                                     features=()) -> ToolResult | None:
    """Reject retry event pulses that can retain high on an idle no-start edge."""
    if ("retry_controller" not in set(features or ())
            or not re.search(
                r"attempt_pulse\s+and\s+done_pulse\s+default\s+to\s+"
                r"(?:1\s*'\s*[bB]\s*)?0\s+on\s+each\s+non-reset\s+edge",
                prompt, re.I)):
        return None
    ports = module_ports(code, top)
    if ports is None:
        return None
    pulses = tuple(name for name in ("attempt_pulse", "done_pulse")
                   if name in ports and ports[name].direction == "output")
    if not pulses:
        return None
    clean = code_tokens(code)

    def block_depth(text: str, position: int) -> int:
        depth = 0
        for token in re.finditer(r"\b(?:begin|end)\b", text[:position]):
            depth += 1 if token[0] == "begin" else -1
        return depth

    def assigned_at_top(text: str, name: str, value: int) -> bool:
        assignments = re.finditer(
            r"\b" + re.escape(name) + r"\s*<=\s*"
            r"(?:\d+\s*'\s*[bBdDhH]\s*)?0*" + str(value) + r"\s*;",
            text)
        return any(block_depth(text, item.start()) == 0 for item in assignments)

    idle_condition = re.compile(
        r"\s*(?:!\s*busy|busy\s*(?:==|===)\s*"
        r"(?:1\s*'\s*[bB]\s*)?0)\s*", re.I)
    findings = []
    for _, process_body, process_body_start, _ in _procedural_processes(clean):
        reset_branch = next((
            branch for branch in _if_begin_branches(process_body)
            if re.search(r"\brst\w*\b", branch[1], re.I)
            and branch[4] == "begin"), None)
        if reset_branch is None:
            continue
        active_body, active_start, _ = reset_branch[5]
        active_high = {
            pulse for pulse in pulses
            if re.search(
                r"\b" + re.escape(pulse) + r"\s*<=\s*"
                r"(?:\d+\s*'\s*[bB]\s*)?1\s*;", active_body)
        }
        if not active_high:
            continue
        global_defaults = {
            pulse for pulse in active_high
            if assigned_at_top(active_body, pulse, 0)
        }
        idle_branch = next((
            branch for branch in _if_begin_branches(active_body)
            if block_depth(active_body, branch[0]) == 0
            and idle_condition.fullmatch(branch[1])), None)
        if idle_branch is None:
            continue
        idle_body = idle_branch[2]
        start_branch = next((
            branch for branch in _if_begin_branches(idle_body)
            if block_depth(idle_body, branch[0]) == 0
            and re.search(r"\bstart\b", branch[1], re.I)), None)
        if start_branch is None:
            continue
        for pulse in sorted(active_high - global_defaults):
            if assigned_at_top(idle_body, pulse, 0):
                continue
            no_start_clears = (start_branch[4] == "begin"
                               and start_branch[5] is not None
                               and assigned_at_top(start_branch[5][0], pulse, 0))
            if no_start_clears:
                continue
            findings.append(pulse)
        if findings:
            line = clean.count(
                "\n", 0, process_body_start + active_start + idle_branch[0]) + 1
            return ToolResult(
                "failed",
                "Retry event pulse can retain its previous high value on an idle "
                f"edge with start=0 at line {line}: "
                + ", ".join(f"`{name}`" for name in findings)
                + ". Assign both event pulses low unconditionally at the top of "
                  "every non-reset edge, before branching on busy/start, then "
                  "override them only in the specified event branches",
                True,
                {"diagnostic_code": "FODEX-STATIC-RETRY-PULSE-CLEAR-001",
                 "location": {"file": "candidate.sv", "line": line}})
    return ToolResult(
        "passed", "No proven idle no-start retry-pulse retention hazard detected")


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


def _ansi_redeclaration(clean: str, top: str) -> dict | None:
    """Recognize a simple ANSI port redeclared in the module's declaration prefix.

    Stop at the first unsupported statement or scope. In particular, function,
    task, procedural and generate-local variables may legally shadow ports.
    Non-ANSI and symbolic/parameterized headers are left to the compiler.
    """
    if _complex_module_scope(clean):
        return None
    ports = module_ports(clean, top)
    header = re.search(r"\bmodule\s+" + re.escape(top) + r"\s*\((.*?)\)\s*;", clean, re.S)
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
    duplicate = _duplicate_module_definition(clean)
    if duplicate:
        name, first, second = duplicate
        return ToolResult(
            "failed", f"Duplicate module definition '{name}' at lines {first} and {second}; "
            "return one definition per module, preserving distinct helper modules", True,
            evidence={"module": name, "declaration_lines": [first, second]})
    if not re.search(r"\bmodule\s+" + re.escape(top) + r"\b", clean):
        return ToolResult("failed", f"Required module {top} is missing", True)
    redeclaration = _ansi_redeclaration(clean, top)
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
