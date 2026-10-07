"""Compile small assembly requests into the existing reference-model configuration.

Only specification facts cross the model boundary. Recipes own wiring, vectors and
checks; validate/evaluate/build remain the sole semantic gates and numeric engine.
This module reads neither RTL candidates nor files and invokes no model or simulator.
"""
import hashlib
import json
import re

from agent.tools import rtl
from agent.tools.testbench.validate import BUDGET_DEFAULTS, SUPPORTED_LIBRARY_VERSION
from agent.tools.types import ToolResult

VERSION = "assembly-v1"
# Each recipe describes a complete operation, rather than a programmable component graph.
RECIPES = {
    "truth_table": ({"a": "input", "y": "output"}, {"table": "array"}),
    "binary": ({"a": "input", "b": "input", "y": "output"},
               {"op": ["add", "sub", "and", "or", "xor"]}),
    "segmented_carry": ({"a": "input", "b": "input", "cin": "input",
                          "break_carry": "input", "y": "output", "cout": "output"},
                         {"mode": "integer", "break_mask": "integer"}),
    "qualified_priority": ({"req": "input", "inhibit": "input", "index": "output",
                            "valid": "output", "multiple": "output"},
                           {"polarity": "integer", "order": "array", "inhibited": "array"}),
    "register": ({"d": "input", "q": "output"}, {"stages": "integer"}),
    "counter": ({"enable": "input", "q": "output"}, {"step": "integer", "direction": ["up", "down"],
                                     "low": "integer", "high": "integer",
                                     "on_limit": ["wrap", "hold", "saturate"]}),
    "qualified_filter": ({"cmd": "input", "data": "input", "sample": "input",
                           "q": "output", "streak": "output"},
                          {"decode": ["binary", "bit_reverse", "gray_decode", "gray_encode",
                                      "nibble_swap"],
                           "mode": ["symmetric", "rising_qualified", "sticky_high", "evidence_integrator"]}),
}


def request_schema():
    """Small model view, derived from the same recipe declarations the compiler uses."""
    branches = []
    for name, (ports, params) in RECIPES.items():
        mappings = {role: {"type": "string"} for role in ports}
        if name in ("register", "counter"):
            mappings["enable"] = {"type": "string"}
        fields = {key: ({"enum": kind} if isinstance(kind, list) else
                        {"type": kind, **({"items": {"type": "integer", "minimum": 0}}
                                         if kind == "array" else {"minimum": 0})})
                  for key, kind in params.items()}
        properties = {"type": {"const": name},
                      "ports": {"type": "object", "required": list(ports),
                                "properties": mappings, "additionalProperties": False},
                      "params": {"type": "object", "required": list(params),
                                 "properties": fields, "additionalProperties": False}}
        required = ["type", "ports", "params"]
        if name in ("register", "counter", "qualified_filter"):
            properties["clock"] = {
                "type": "object", "additionalProperties": False,
                "required": ["port", "edge", "reset", "polarity", "mode", "value"],
                "properties": {"port": {"type": "string"}, "edge": {"enum": ["posedge", "negedge"]},
                               "reset": {"type": "string"},
                               "polarity": {"enum": ["active_high", "active_low"]},
                               "mode": {"enum": ["sync", "async"]},
                               "value": {"type": "integer", "minimum": 0}}}
            required.append("clock")
        branches.append({"type": "object", "properties": properties, "required": required,
                         "additionalProperties": False})
    branches.append({"type": "object", "required": ["type", "reason"],
                     "properties": {"type": {"const": "unsupported"},
                                    "reason": {"type": "string", "minLength": 1}},
                     "additionalProperties": False})
    return {"$schema": "http://json-schema.org/draft-07/schema#", "oneOf": branches}


ASSEMBLY_SYSTEM = """Return one small JSON object, without reasoning or RTL. Select an existing test
assembly and copy only facts from the specification: port names, numbers, clock/reset semantics,
only. Port widths and source quotations come from the supplied specification.
Do not write components, nets, stimulus, constants or assertions; the tool supplies them.
Types: truth_table (explicit table, never invent rows); binary (one unsigned operation);
segmented_carry (bitwise b XOR mode, then add a/cin, break_mask clears outgoing carries);
qualified_priority (req XOR polarity, inhibited lanes disabled, order is first-to-last,
zero index if none, multiple means at least two); register (enabled pipeline);
counter (constant step, limits and limit policy); qualified_filter (command 0 hold,
1 load decoded limit and clear q/streak, 2 qualify sample with max(1,limit),
3 force q=sample/clear streak; symmetric qualifies both directions, rising_qualified
qualifies only rising and drops immediately, sticky_high never drops on command 2,
evidence_integrator decrements matching streak toward zero instead of clearing it).
Sequential types require clock facts; no default reset/edge/value is assumed. Omit enable
only for always-enabled registers. Counter requires enable. If a type cannot express EVERY specified behavior,
return {"type":"unsupported","reason":"missing behavior"}. Do not approximate or solve a
complex circuit by inventing a truth table. Use only the supplied schema. Output JSON only."""


class _Refusal(ValueError):
    def __init__(self, code, path, detail):
        self.finding = {"rule_id": "ASSEMBLY", "error_code": code, "path": path,
                        "diagnostic_class": "unsupported" if code == "unsupported" else "config_invalid",
                        "detail": detail}


def _refuse(code, path, detail):
    raise _Refusal(code, path, detail)


def specification_ports(prompt, interface, top):
    """Shared textual interface reader; a partial or unsupported interface stays unknown."""
    if interface.strip():
        parsed = rtl.module_ports(interface, top)
        if parsed:
            return [{"name": n, "direction": p.direction, "width": p.width, "signed": p.signed}
                    for n, p in parsed.items()]
        return None
    parsed = rtl.module_ports(prompt, top)
    if parsed:
        return [{"name": n, "direction": p.direction, "width": p.width, "signed": p.signed}
                for n, p in parsed.items()]
    if re.search(r"\bsigned\b", prompt, re.I):
        return None  # A prose exception must not be silently cast to unsigned.
    return rtl.prompt_ports(prompt)


class _Assembly:
    def __init__(self, request, prompt, ports, top, origin):
        self.roles = request["ports"]
        self.params = request["params"]
        self.ports = {p["name"]: p for p in ports}
        digest = hashlib.sha256(prompt.encode()).hexdigest()
        self.c = {"schema_version": 2, "config_id": "assembly." + digest[:16],
                  "design_class": "sequential" if "clock" in request else "combinational",
                  "provenance": {"prompt_text_sha256": digest, "interface_origin": origin,
                                 "interface_confidence": "complete",
                                 "generated_by": {"model_id": "assembly compiler NOT invoked",
                                                  "actually_invoked": False},
                                 "evaluation_side_material_accessed": False,
                                 "builder": {"name": "fodex-assembly", "version": VERSION,
                                             "library_version": SUPPORTED_LIBRARY_VERSION}},
                  "requirements": [],
                  "interface": {"design_top": top, "ports": ports}, "constants": [],
                  "nets": [], "components": [], "stimulus": {"sources": [], "schedule": [],
                                                             "drain_cycles": 0},
                  "checks": [], "budgets": dict(BUDGET_DEFAULTS)}
        # The host owns exact source passages; long specifications need several groups
        # because the existing contract permits at most four 1000-character quotes each.
        for start in range(0, len(prompt), 4000):
            self.c["requirements"].append({
                "id": "R%d" % (len(self.c["requirements"])+1),
                "text": "Behavior claimed by " + request["type"] + "; parameter facts: " +
                        json.dumps({k: v for k, v in request["params"].items() if k != "table"},
                                   sort_keys=True) + "; coverage unreviewed",
                "mandatory": True, "evidence_kind": "runtime_check", "derived": False,
                "source": {"kind": "prompt_sentence", "quotes": [
                    {"text": prompt[i:min(i+1000, start+4000)],
                     "locator": "caller-supplied-prompt#chars%d" % i}
                    for i in range(start, min(start+4000, len(prompt)), 1000)]}})
        self.widths = {}
        self.output_nets = {}
        self.constant_nets = {}
        self.pins = {}
        for role, name in self.roles.items():
            port = self.ports[name]
            if port["signed"]:
                _refuse("unsupported", ["ports", role], "Assemblies currently require unsigned ports")
            if port["direction"] == "input":
                self.pins[role] = self.net(port["width"], {"kind": "port_input", "port": name})
        self.clock = request.get("clock")
        if "enable" in self.roles:
            self.require_width("enable", 1)
        if self.clock:
            k = self.clock
            self.c["clocking"] = {"clock_port": k["port"], "active_edge": k["edge"], "period_ns": 10,
                                   "reset": {"port": k["reset"], "polarity": k["polarity"],
                                             "mode": k["mode"], "value": k["value"],
                                             "assert_cycles": 2, "release_phase": "inactive_edge"},
                                   "drive_phase": "inactive_edge",
                                   "compare_phase": "after_active_edge_settle"}

    def net(self, width, driver):
        identifier = "n%d" % len(self.c["nets"])
        self.c["nets"].append({"id": identifier, "width": width, "signed": False, "driver": driver})
        self.widths[identifier] = width
        return identifier

    def const(self, value, width):
        key = (value, width)
        if key not in self.constant_nets:
            identifier = "k%d" % len(self.c["constants"])
            self.c["constants"].append({"id": identifier, "value": value, "width": width, "signed": False})
            self.constant_nets[key] = self.net(width, {"kind": "const", "constant": identifier})
        return self.constant_nets[key]

    def comb(self, kind, width, inputs, **params):
        identifier = "u%d" % len(self.c["components"])
        self.c["components"].append({"id": identifier, "kind": kind, "out_width": width,
                                     "signed": False, "inputs": inputs, "params": params})
        return self.net(width, {"kind": "component_output", "instance": identifier, "output": "out"})

    def op(self, kind, op, width, a, b=None):
        return self.comb(kind, width, {"a": a, **({"b": b} if b is not None else {})}, op=op)

    def bit(self, a, high, low=None):
        low = high if low is None else low
        return self.comb("bits", high-low+1, {"a": a}, op="slice", high=high, low=low)

    def mux(self, select, no, yes, width):
        return self.comb("mux", width, {"sel": select, "in0": no, "in1": yes}, select_width=1)

    def concat(self, nets):
        return self.comb("bits", sum(self.widths[n] for n in nets),
                         {("a" if i == 0 else "b" if i == 1 else "p%03d" % i): n
                          for i, n in enumerate(nets)}, op="concat")

    def reg(self, width, *, reset_value=None):
        identifier = "u%d" % len(self.c["components"])
        component = {"id": identifier, "kind": "reg", "params": {"width": width}, "inputs": {},
                     "initial": "x", "reset": {"mode": self.clock["mode"],
                       "polarity": self.clock["polarity"],
                       "value": self.clock["value"] if reset_value is None else reset_value},
                     "priority": ["reset", "enable", "hold"],
                     "outputs": [{"name": "q", "timing": "committed"},
                                 {"name": "q_prev", "timing": "prior"}]}
        self.c["components"].append(component)
        q = self.net(width, {"kind": "component_output", "instance": identifier, "output": "q"})
        prior = self.net(width, {"kind": "component_output", "instance": identifier, "output": "q_prev"})
        return component, q, prior

    def output(self, role, net):
        port = self.ports[self.roles[role]]
        if port["width"] != self.widths[net]:
            _refuse("width_mismatch", ["ports", role], "Output width disagrees with the assembly")
        self.output_nets[port["name"]] = net

    def width(self, role):
        return self.ports[self.roles[role]]["width"]

    def require_width(self, role, width):
        if self.width(role) != width:
            _refuse("width_mismatch", ["ports", role], "Required width is %d" % width)

    def patterns(self, vectors):
        names = sorted(vectors)
        cycles = len(vectors[names[0]])
        self.c["stimulus"]["sources"] = [{"id": "s%d" % i, "port": name} for i, name in enumerate(names)]
        self.c["stimulus"]["schedule"] = [{"cycles": cycles, "assign": {
            "s%d" % i: {"kind": "sequence", "values": vectors[name]} for i, name in enumerate(names)}}]
        for name, net in self.output_nets.items():
            for requirement in self.c["requirements"]:
                suffix = "" if requirement["id"] == "R1" else "_" + requirement["id"]
                self.c["checks"].append({"id": "chk_" + name + suffix, "requirement_id": requirement["id"],
                                     "kind": "output_equals", "target_port": name,
                                     "expect": {"kind": "net", "ref": net},
                                     "when": {"every_cycle": True, "from_cycle": 0, "to_cycle": cycles-1},
                                     "latency_cycles": 0, "in_flight_cycles": 0,
                                     "on_fail": "fatal", "message": "Assembly specification comparison"})
        if self.clock:
            # A mid-run pulse tests both reset semantics and recovery. Never drive reset as data.
            self.c["stimulus"]["reset_pulses"] = [{"at_cycle": cycles//2, "cycles": 1}]
        return self.c

    def generic_vectors(self):
        data = {role: name for role, name in self.roles.items()
                if self.ports[name]["direction"] == "input"}
        widths = [self.ports[n]["width"] for n in data.values()]
        bits = sum(widths)
        cycles = (1 << bits) if not self.clock and bits <= 8 else 256
        if not data: cycles = 256
        vectors = {name: [] for name in data.values()}
        seed = 20261006
        for cycle in range(cycles):
            offset = 0
            for name in data.values():
                width = self.ports[name]["width"]
                mask = (1 << width)-1
                if not self.clock and bits <= 8:
                    value = (cycle >> offset) & mask
                else:
                    seed = (6364136223846793005*seed+1442695040888963407) & ((1 << 64)-1)
                    value = [0, mask, 1, max(0, mask-1)][cycle] if cycle < 4 else (seed >> 24) & mask
                vectors[name].append(value)
                offset += width
        return self.patterns(vectors)


def _truth_table(a):
    table = a.params["table"]
    if len(table) != 1 << a.width("a") or len(table) > 256:
        _refuse("unsupported", ["params", "table"], "Requires an explicit complete table of at most 256 rows")
    if any(v >= (1 << a.width("y")) for v in table):
        _refuse("value_out_of_range", ["params", "table"], "Table output exceeds its port width")
    a.output("y", a.comb("lut", a.width("y"), {"a": a.pins["a"]}, in_width=a.width("a"), table=table))
    return a.patterns({a.roles["a"]: list(range(len(table)))})


def _binary(a):
    op = a.params["op"]
    a.output("y", a.op("arith" if op in ("add", "sub") else "logic", op,
                       a.width("y"), a.pins["a"], a.pins["b"]))
    return a.generic_vectors()


def _segmented_carry(a):
    width = a.width("a")
    if width > 6: _refuse("unsupported", ["ports", "a"], "Carry assembly exceeds the 64-component budget")
    a.require_width("b", width); a.require_width("y", width)
    a.require_width("cin", 1); a.require_width("cout", 1); a.require_width("break_carry", 1)
    for key in ("mode", "break_mask"):
        if a.params[key] >= 1 << width: _refuse("value_out_of_range", ["params", key], "Mask exceeds width")
    carry = a.pins["cin"]
    ys = []
    for i in range(width):
        ai, bi = a.bit(a.pins["a"], i), a.bit(a.pins["b"], i)
        if (a.params["mode"] >> i) & 1: bi = a.op("logic", "not", 1, bi)
        pair = a.op("arith", "add", 2, ai, bi)
        total = a.op("arith", "add", 2, pair, carry)
        ys.append(a.bit(total, 0))
        carry = a.bit(total, 1)
        if (a.params["break_mask"] >> i) & 1:
            carry = a.mux(a.pins["break_carry"], carry, a.const(0, 1), 1)
    a.output("y", a.concat(list(reversed(ys)))); a.output("cout", carry)
    # Exhaust both control settings and long carry chains, plus bounded seeded vectors.
    result = a.generic_vectors()
    schedule = result["stimulus"]["schedule"][0]
    for i in range(16):
        for j, name in enumerate(sorted(a.roles[r] for r in ("a", "b", "cin", "break_carry"))):
            # Sources are sorted by port name; role lookup avoids assuming canonical signal names.
            role = next(r for r in a.roles if a.roles[r] == name)
            value = {"a": (1 << width)-1, "b": a.params["mode"], "cin": i & 1,
                     "break_carry": (i >> 1) & 1}[role]
            schedule["assign"]["s%d" % j]["values"][i] = value
    return result


def _qualified_priority(a):
    width = a.width("req")
    if width > 8: _refuse("unsupported", ["ports", "req"], "At most eight priority lanes")
    order, blocked = a.params["order"], a.params["inhibited"]
    if sorted(order) != list(range(width)) or len(set(blocked)) != len(blocked) or any(i >= width for i in blocked):
        _refuse("invalid_lanes", ["params"], "Order must be a permutation; inhibited lanes must be unique and in range")
    if a.params["polarity"] >= 1 << width: _refuse("value_out_of_range", ["params", "polarity"], "Mask exceeds width")
    a.require_width("inhibit", 1); a.require_width("valid", 1); a.require_width("multiple", 1)
    if a.width("index") < max(1, (width-1).bit_length()):
        _refuse("width_mismatch", ["ports", "index"], "Cannot represent the lane index")
    no_inhibit = a.op("logic", "not", 1, a.pins["inhibit"])
    active = {}
    any_active, multiple = a.const(0, 1), a.const(0, 1)
    for i in range(width):
        lane = a.bit(a.pins["req"], i)
        if (a.params["polarity"] >> i) & 1: lane = a.op("logic", "not", 1, lane)
        if i in blocked: lane = a.op("logic", "and", 1, lane, no_inhibit)
        active[i] = lane
        two = a.op("logic", "and", 1, any_active, lane)
        multiple = a.op("logic", "or", 1, multiple, two)
        any_active = a.op("logic", "or", 1, any_active, lane)
    inputs = {"else": a.const(0, a.width("index"))}
    for rank, lane in enumerate(order):
        inputs["c%d" % rank] = active[lane]
        inputs["in%d" % rank] = a.const(lane, a.width("index"))
    a.output("index", a.comb("priority_select", a.width("index"), inputs, n=width, polarity="high"))
    a.output("valid", any_active); a.output("multiple", multiple)
    return a.generic_vectors()


def _register(a):
    stages = a.params["stages"]
    if not 1 <= stages <= 16: _refuse("unsupported", ["params", "stages"], "Pipeline stages must be 1..16")
    a.require_width("q", a.width("d"))
    source = a.pins["d"]
    for _ in range(stages):
        reg, q, prior = a.reg(a.width("d"))
        reg["inputs"] = {"d": source, "enable": a.pins.get("enable") or a.const(1, 1)}
        source = prior  # All stages sample the pre-edge snapshot, never a just-committed value.
    a.output("q", q)
    return a.generic_vectors()


def _counter(a):
    p = a.params
    if not 0 <= p["low"] <= p["high"] < 1 << a.width("q") or p["step"] < 1:
        _refuse("invalid_limits", ["params"], "Explicit bounds must fit the counter")
    reg, q, _ = a.reg(a.width("q"))
    reg["kind"] = "counter"
    reg["params"] = {"width": a.width("q"), "step": p["step"], "direction": p["direction"],
                      "limit_low": p["low"], "limit_high": p["high"], "on_limit": p["on_limit"]}
    reg["inputs"] = {"enable": a.pins.get("enable") or a.const(1, 1)}
    reg["priority"] = ["reset", "count", "hold"]
    a.output("q", q)
    # Long enabled stretches can reach an 8-bit limit; interleave short holds and reset
    # early so a halfway reset cannot erase the boundary run.
    config = a.patterns({a.roles["enable"]: [i & 1 for i in range(16)] + [1]*496})
    config["stimulus"]["reset_pulses"][0]["at_cycle"] = 16
    return config


def _decode_word(a, word, decode):
    width = a.widths[word]
    if decode == "binary": return word
    if decode == "nibble_swap":
        if width != 8: _refuse("width_mismatch", ["params", "decode"], "Nibble swap needs eight bits")
        return a.concat([a.bit(word, 3, 0), a.bit(word, 7, 4)])
    bits = [a.bit(word, i) for i in range(width)]
    if decode == "bit_reverse": return a.concat(bits)
    if decode == "gray_decode":
        for i in range(width-2, -1, -1): bits[i] = a.op("logic", "xor", 1, bits[i], bits[i+1])
    else:
        for i in range(width-1): bits[i] = a.op("logic", "xor", 1, bits[i], bits[i+1])
    return a.concat(list(reversed(bits)))


def _qualified_filter(a):
    a.require_width("cmd", 2); a.require_width("data", 8); a.require_width("streak", 8)
    a.require_width("sample", 1); a.require_width("q", 1)
    if a.clock["value"] != 0: _refuse("invalid_reset", ["clock", "value"], "Filter reset must clear q, streak and limit")
    q_reg, q, qp = a.reg(1)
    s_reg, streak, sp = a.reg(8)
    l_reg, _, lp = a.reg(8)
    z1, z8, one = a.const(0, 1), a.const(0, 8), a.const(1, 8)
    cmd1 = a.op("compare", "eq", 1, a.pins["cmd"], a.const(1, 2))
    cmd2 = a.op("compare", "eq", 1, a.pins["cmd"], a.const(2, 2))
    cmd3 = a.op("compare", "eq", 1, a.pins["cmd"], a.const(3, 2))
    non_hold = a.op("compare", "ne", 1, a.pins["cmd"], a.const(0, 2))
    different = a.op("logic", "xor", 1, qp, a.pins["sample"])
    next_streak = a.op("arith", "add", 8, sp, one)
    threshold = a.op("arith", "max", 8, lp, one)
    reached = a.op("compare", "ge", 1, next_streak, threshold)
    update = a.op("logic", "and", 1, different, reached)
    sd = a.mux(update, next_streak, z8, 8)
    matching = z8
    if a.params["mode"] == "evidence_integrator":
        nonzero = a.op("compare", "ne", 1, sp, z8)
        decrement = a.op("arith", "sub", 8, sp, one)
        matching = a.mux(nonzero, z8, decrement, 8)
    sd = a.mux(different, matching, sd, 8)
    qd = a.mux(update, qp, a.pins["sample"], 1)
    if a.params["mode"] == "rising_qualified":
        qd = a.mux(a.pins["sample"], z1, qd, 1)
        sd = a.mux(a.pins["sample"], z8, sd, 8)
    elif a.params["mode"] == "sticky_high":
        qd = a.mux(qp, qd, qp, 1)
        sd = a.mux(qp, sd, z8, 8)
    qd = a.mux(cmd3, qd, a.pins["sample"], 1)
    qd = a.mux(cmd1, qd, z1, 1)
    sd = a.mux(cmd2, z8, sd, 8)
    q_reg["inputs"] = {"d": qd, "enable": non_hold}
    s_reg["inputs"] = {"d": sd, "enable": non_hold}
    l_reg["inputs"] = {"d": _decode_word(a, a.pins["data"], a.params["decode"]), "enable": cmd1}
    a.output("q", q); a.output("streak", streak)
    # Force threshold boundaries in both directions, interrupted streaks, force/hold,
    # and threshold=255. Values are input choices, not reference answers.
    decode = a.params["decode"]
    def encode(value):
        if decode == "binary": return value
        if decode == "gray_decode": return value ^ (value >> 1)
        if decode == "bit_reverse": return int(format(value, "08b")[::-1], 2)
        if decode == "nibble_swap": return ((value & 15) << 4) | (value >> 4)
        # Invert the Gray-encoding input transform, solely to choose stimulus data.
        result = value
        for shift in (1, 2, 4): result ^= result >> shift
        return result
    rows = [(0, 0, 0)]
    for limit in (0, 1, 2, 3, 7):
        rows += [(1, encode(limit), 0)]
        n = max(1, limit)
        rows += [(2, 0, 1)] * (n+1) + [(0, 0, 0), (2, 0, 0)] * 2
        rows += [(2, 0, 0)] * (n+1) + [(3, 0, 1), (0, 0, 0), (3, 0, 0)]
    # A matching sample during a nonzero streak distinguishes the integrator's
    # decrement from the symmetric filter's clear. Full streaks alone cannot.
    rows += [(1, encode(3), 0), (2, 0, 1), (2, 0, 1), (2, 0, 0), (2, 0, 1), (2, 0, 1)]
    # Dedicated long rising run reaches 255 without exceeding 512 total cycles.
    rows += [(1, encode(255), 0)] + [(2, 0, 1)] * 256
    config = a.patterns({a.roles["cmd"]: [r[0] for r in rows],
                       a.roles["data"]: [r[1] for r in rows],
                       a.roles["sample"]: [r[2] for r in rows]})
    # Reset early, before the long threshold run, so that boundary remains observable.
    config["stimulus"]["reset_pulses"][0]["at_cycle"] = 2
    return config


BUILDERS = {"truth_table": _truth_table, "binary": _binary, "segmented_carry": _segmented_carry,
            "qualified_priority": _qualified_priority, "register": _register,
            "counter": _counter, "qualified_filter": _qualified_filter}


def stated_parameters(kind, prompt):
    """Read the same explicit facts used by expansion, without evaluating a circuit."""
    facts = {}
    masks = {"segmented_carry": ("mode", "break_mask"), "qualified_priority": ("polarity",)}
    for field in masks.get(kind, ()):
        match = re.search(r"\b" + field + r"\s*=\s*\d+'b([01]+)", prompt)
        if match:
            facts[field] = int(match[1], 2)
    if kind == "qualified_priority":
        for field, pattern in (("order", r"priority order:\s*(\[[0-9,\s]+\])"),
                               ("inhibited", r"ignore lanes\s*(\[[0-9,\s]+\])")):
            match = re.search(pattern, prompt)
            if match:
                facts[field] = json.loads(match[1])
    if kind == "qualified_filter":
        # These modifiers alter the normal qualification rule. A model occasionally
        # selected symmetric while overlooking the explicit decrement sentence.
        modifiers = (("evidence_integrator", "decrement streak toward zero"),
                     ("sticky_high", "Once q becomes one it remains one"),
                     ("rising_qualified", "only rising changes require qualification"),
                     ("symmetric", "Both directions require qualification"))
        stated = [mode for mode, passage in modifiers if passage.lower() in prompt.lower()]
        if stated:
            facts['mode'] = stated[0] if len(stated) == 1 else None
    return facts


def _check_stated_parameters(request, prompt):
    """Recognized facts must agree; unrecognized prose keeps unreviewed coverage."""
    for field, expected in stated_parameters(request['type'], prompt).items():
        actual = request['params'][field]
        agrees = (set(expected) == set(actual) if field == 'inhibited'
                  else expected == actual)
        if not agrees:
            detail = ("Lane list contradicts the specification" if field in ('order', 'inhibited')
                      else "Filter mode contradicts the specification" if request['type'] == 'qualified_filter'
                      else "Parameter contradicts the specification literal")
            _refuse("source_parameter_mismatch", ["params", field],
                    detail)


def expand_testbench_request(request, *, prompt_text, host_interface=None, design_top, budgets=None):
    """Small request -> full config. Unsupported/invalid requests are tool unknown, never DUT failed."""
    import jsonschema
    try:
        # Python bit operations/range require actual integers. Draft-07 ordinarily
        # accepts 2.0 as an integer; refuse it here rather than crashing after L1.
        checker = jsonschema.Draft7Validator.TYPE_CHECKER.redefine(
            "integer", lambda _, value: type(value) is int)
        validator = jsonschema.validators.extend(jsonschema.Draft7Validator, type_checker=checker)
        errors = sorted(validator(request_schema()).iter_errors(request),
                        key=lambda e: tuple(str(p) for p in e.absolute_path))
        if errors:
            # Select the matching discriminated branch for useful field-level paths.
            if isinstance(request, dict):
                branch = next((b for b in request_schema()["oneOf"]
                               if b["properties"]["type"]["const"] == request.get("type")), None)
                if branch:
                    errors = list(validator(branch).iter_errors(request))
            e = errors[0]
            _refuse("invalid_request", list(e.absolute_path), e.message)
        if request["type"] == "unsupported": _refuse("unsupported", ["type"], request["reason"])
        _check_stated_parameters(request, prompt_text)
        ports = specification_ports(prompt_text, host_interface or "", design_top)
        if not ports: _refuse("unsupported", ["ports"], "Specification interface is not fully parseable")
        by_name = {p["name"]: p for p in ports}
        for port in ports:
            if not 1 <= port["width"] <= 1024:
                _refuse("unsupported", ["ports"], "Interface width exceeds the existing 1..1024 tool limit")
        expected_roles = RECIPES[request["type"]][0]
        if len(set(request["ports"].values())) != len(request["ports"]):
            _refuse("aliased_ports", ["ports"], "Every role needs a distinct signal")
        consumed = set(request["ports"].values())
        for role, name in request["ports"].items():
            direction = expected_roles.get(role, "input")
            if name not in by_name or by_name[name]["direction"] != direction:
                _refuse("unknown_port", ["ports", role], "Signal is missing or has the wrong direction")
        if "clock" in request:
            for key in ("port", "reset"):
                name = request["clock"][key]
                if name not in by_name or by_name[name]["direction"] != "input" or by_name[name]["width"] != 1 or name in consumed:
                    _refuse("invalid_clock", ["clock", key], "Clock/reset must be distinct one-bit inputs")
                consumed.add(name)
        if consumed != set(by_name):
            _refuse("unsupported", ["ports"], "The assembly must account for every interface port")
        assembly = _Assembly(request, prompt_text, ports, design_top,
                             "interface_txt" if host_interface else "prompt_prose")
        config = BUILDERS[request["type"]](assembly)
        if budgets is not None: config["budgets"] = dict(budgets)
        return ToolResult("passed", "Expanded specification assembly", evidence={
            "version": VERSION, "configuration": config, "assembly": request["type"],
            "request_bytes": len(json.dumps(request, ensure_ascii=False).encode()),
            "expanded_bytes": len(json.dumps(config, ensure_ascii=False).encode()),
            "coverage": "recipe_vectors_not_exhaustive" if config["design_class"] == "sequential" or
                        sum(p["width"] for p in ports if p["direction"] == "input") > 8 else "binary_exhaustive"})
    except _Refusal as error:
        return ToolResult("unknown", "Assembly request refused: " + error.finding["detail"],
                          evidence={"version": VERSION, "findings": [error.finding]})
