"""Emit a finite procedural SV testbench from validated configuration and T04 data.

No DUT source, model, filesystem or simulator is involved. Reference values and
condition schedules belong to testbench_evaluate; this module only observes DUT
ports and emits literal comparisons or fixed property monitors.
"""

from collections import defaultdict
import hashlib
import json

from agent.tools.testbench.evaluate import config_sha256
from agent.tools.types import ToolResult

VERSION = "t05-testbench-build-v2"
MARGIN_CYCLES = 20
MAX_LOG_BYTES = 1_000_000


class _BuildError(ValueError):
    def __init__(self, code, path, detail):
        self.code, self.path, self.detail = code, path, detail


def _literal(value, width):
    if value in (None, "x", "z"):
        return "%d'b%s" % (width, "z" if value == "z" else "x")
    return "%d'h%x" % (width, int(value) & ((1 << width) - 1))


def _bound(value, width):
    # Bounds are mathematical integers, not wrapping port-width literals.
    size = max(width + 1, abs(value).bit_length() + 1)
    literal = "%d'sd%d" % (size, abs(value))
    return "(-%s)" % literal if value < 0 else literal


class _Bench:
    def __init__(self, config, evidence, top):
        self.config, self.evidence, self.top = config, evidence, top
        self.ports = {port["name"]: port for port in config["interface"]["ports"]}
        self.symbols = {name: "_p%d" % index for index, name in enumerate(self.ports)}
        self.trace = evidence["trace"] + evidence["drain_trace"]
        self.total = len(self.trace)
        self.blocks = defaultdict(list)
        self.declarations, self.initial, self.finish = [], [], []
        self.plans = []
        self.bindings = evidence["port_bindings"]
        self.rows = defaultdict(list)
        for row in evidence["expectations"]:
            self.rows[row["check_index"]].append(row)
        self.schedules = {row["check_index"]: row for row in evidence["check_schedule"]}
        self.comparisons = 0
        self.diagnostic_bytes = 64  # final count-mode summary
        self.equality_diagnostics = {}

    def fail(self, check, path, detail, prefix="unsupported"):
        raise _BuildError("%s:%s" % (prefix, check["id"]), path, detail)

    def port(self, name, check, path):
        if name not in self.symbols:
            self.fail(check, path, "no observable DUT port for %s" % name)
        return self.symbols[name]

    def net_port(self, net, check, path):
        names = [name for name, ref in self.bindings.items() if ref == net]
        # Stimulus and port_input are observed on the shared DUT input wire.
        driver = next((item["driver"] for item in self.config["nets"] if item["id"] == net), {})
        if driver.get("kind") == "port_input":
            names.append(driver["port"])
        elif driver.get("kind") == "stimulus":
            names.extend(source["port"] for source in self.config["stimulus"]["sources"]
                         if source["id"] == driver["source"])
        names = sorted(set(names))
        if len(names) != 1:
            self.fail(check, path, "model net %s needs one unambiguous observable port" % net)
        return names[0]

    def component_port(self, instance, output, check, path):
        nets = [net["id"] for net in self.config["nets"]
                if net["driver"].get("instance") == instance and net["driver"].get("output") == output]
        if len(nets) != 1:
            self.fail(check, path, "missing exported %s.%s" % (instance, output))
        return self.net_port(nets[0], check, path)

    def assertion(self, check, cycle, port, condition, expected, actual, source_cycle=None):
        self.comparisons += 1
        model_cycle = cycle if source_cycle is None else source_cycle
        diagnostic = ("FODEX_CHECK id=%s req=%s cycle=%d compare_cycle=%d port=%s "
                      "time=%%0t expected=%%h actual=%%h" %
                      (check["id"], check["requirement_id"], model_cycle, cycle, port))
        args = '%s, $time, %s, %s' % (json.dumps(diagnostic), expected, actual)
        if check['on_fail'] == 'count_and_suppress_marker':
            widths = [self.ports.get(port, {}).get('width', 32), 32]
            widths.extend(abs(check[key]).bit_length()+1 for key in ('min', 'max', 'value', 'expected')
                          if type(check.get(key)) is int)
            self.diagnostic_bytes += len(diagnostic.encode()) + 64 + 2*((max(widths)+3)//4)
        action = ("$fatal(1, %s);" % args if check["on_fail"] == "fatal"
                  else "$display(%s); _failures = _failures + 1;" % args)
        # Equality checks retain exactly the same comparisons and diagnostic fields.
        # Share their format string instead of copying it once per sampled cycle.
        if check["kind"] == "output_equals":
            key = (check["id"], port)
            function = self.equality_diagnostics.get(key)
            if function is None:
                function = "_diagnostic%d" % len(self.equality_diagnostics)
                self.equality_diagnostics[key] = function
                width = self.ports[port]["width"]
                template = ("FODEX_CHECK id=%s req=%s cycle=%%0d compare_cycle=%%0d port=%s "
                            "time=%%0t expected=%%h actual=%%h" % (check["id"], check["requirement_id"], port))
                args = '%s, m, c, $time, e, a' % json.dumps(template)
                failure = ("$fatal(1, %s);" % args if check["on_fail"] == "fatal" else
                           "$display(%s); _failures = _failures + 1;" % args)
                self.declarations.append(
                    "function automatic void %s(input integer m, c, input reg [%d:0] e, a); "
                    "_checks = _checks + 1; if (a !== e) begin %s end endfunction" %
                    (function, width-1, failure))
            return "// cycle=%d compare_cycle=%d\n%s(%d,%d,%s,%s);" % (
                model_cycle, cycle, function, model_cycle, cycle, expected, actual)
        return "_checks = _checks + 1; if (%s) begin %s end" % (condition, action)

    def add_assertion(self, check, cycle, port, condition, expected, actual, source_cycle=None):
        if not 0 <= cycle < self.total:
            self.fail(check, "/checks", "comparison exceeds declared drain", "config_invalid")
        self.blocks[cycle].append(self.assertion(check, cycle, port, condition, expected, actual, source_cycle))

    def equality(self, check, row, name, expected=None):
        signal = self.port(name, check, "/checks/%d" % row["check_index"])
        width = self.ports[name]["width"]
        want = _literal(row["expected"] if expected is None else expected, width)
        if row["expected_x"] and expected is None:
            want = _literal("z" if (check.get("expect") or {}).get("kind") == "z" else "x", width)
        self.add_assertion(check, row["compare_cycle"], name, "%s !== %s" % (signal, want),
                           want, signal, row["cycle"])

    def compile_checks(self):
        for index, check in enumerate(self.config["checks"]):
            path = "/checks/%d" % index
            rows = self.rows[index]
            cycles = [row["compare_cycle"] for row in rows]
            kind = check["kind"]
            name = check.get("target_port") or check.get("target")
            before = self.comparisons
            if kind in ("output_equals", "final_value"):
                if check.get("target_kind") == "model_state":
                    component = next(c for c in self.config["components"] if c["id"] == name)
                    output = {"fsm": "state", "timer": "value", "queue": "dout"}.get(component["kind"], "q")
                    name = self.component_port(name, output, check, path)
                for row in rows:
                    self.equality(check, row, name)
            elif kind == "never_unknown":
                for row in rows:
                    for name in check["ports"]:
                        signal = self.port(name, check, path)
                        self.add_assertion(check, row["compare_cycle"], name,
                                           "$isunknown(%s)" % signal, "0", signal, row["cycle"])
            elif kind in ("output_stable", "output_changed_by", "output_in_range"):
                if kind == "output_stable" and self.schedules[index]["while_unknown_cycles"]:
                    self.fail(check, path + "/while", "reference stability gate contains X", "config_invalid")
                signal = self.port(name, check, path)
                width = self.ports[name]["width"]
                previous = "_prev%d" % list(self.ports).index(name)
                for row in rows:
                    cycle = row["compare_cycle"]
                    if kind == "output_stable":
                        if row["cycle"] not in self.schedules[index]["while_true_cycles"]:
                            continue
                        condition, want = "%s !== %s" % (signal, previous), previous
                    elif kind == "output_changed_by":
                        delta = "_delta%d" % index
                        if not any(item.startswith("reg [%d:0] %s;" % (width-1, delta)) for item in self.declarations):
                            self.declarations.append("reg [%d:0] %s;" % (width-1, delta))
                        self.blocks[cycle].append("%s = %s - %s;" % (delta, signal, previous))
                        want = _literal(check["value"], width)
                        condition = "$isunknown(%s) || $isunknown(%s) || %s !== %s" % (signal, previous, delta, want)
                        if check.get("only_when_changed", True):
                            condition = "(%s !== %s) && (%s)" % (signal, previous, condition)
                    else:
                        signed = bool(check["signed"])
                        operand = "$signed(%s)" % signal if signed else "$signed({1'b0,%s})" % signal
                        low, high = _bound(check["min"], width), _bound(check["max"], width)
                        condition = "$isunknown(%s) || (%s < %s) || (%s > %s)" % (signal, operand, low, operand, high)
                        want = low
                    self.add_assertion(check, cycle, name, condition, want, signal, row["cycle"])
            elif kind == "pulse_count":
                signal = self.port(name, check, path)
                if self.ports[name]["width"] != 1:
                    self.fail(check, path, "pulse_count needs a one-bit port", "config_invalid")
                count = "_pulses%d" % index
                previous = "_prev%d" % list(self.ports).index(name)
                self.declarations.append("integer %s;" % count)
                self.initial.append("%s = 0;" % count)
                old, new = (0, 1) if check["edge"] == "rising" else (1, 0)
                for row in rows:
                    cycle = row["compare_cycle"]
                    self.add_assertion(check, cycle, name, "$isunknown(%s) || $isunknown(%s)" % (signal, previous), "0", signal)
                    self.blocks[cycle].append("if (%s === 1'b%d && %s === 1'b%d) %s = %s + 1;" % (previous, old, signal, new, count, count))
                if rows:
                    self.finish.append(self.assertion(check, self.total-1, name, "%s != %d" % (count, check["expected"]), str(check["expected"]), count))
            elif kind == "sequence_next":
                name = self.net_port(check["test_net"], check, path + "/test_net")
                signal = self.port(name, check, path)
                schedule = self.schedules[index]
                if schedule["start_unknown_cycles"]:
                    self.fail(check, path + "/start_event", "reference start event contains X", "config_invalid")
                due = -1
                for source_cycle in schedule["start_cycles"]:
                    cycle = source_cycle + check["num_cks"] + int(check.get("latency_cycles") or 0)
                    if not check["overlapping"] and source_cycle < due:
                        self.fail(check, path, "non-overlapping sequence has overlapping starts", "config_invalid")
                    due = cycle
                    self.add_assertion(check, cycle, name, "%s !== 1'b1" % signal, "1'b1", signal, source_cycle)
            elif kind == "handshake":
                req = self.port(check["req_port"], check, path)
                ack = self.port(check["ack_port"], check, path)
                if all(self.ports[p]["direction"] == "input" for p in (check["req_port"], check["ack_port"])):
                    self.fail(check, path, "handshake must observe at least one DUT output")
                if any(self.ports[p]["width"] != 1 for p in (check["req_port"], check["ack_port"])):
                    self.fail(check, path, "handshake needs one-bit ports", "config_invalid")
                due = "_due%d" % index
                self.declarations.append("integer %s;" % due)
                self.initial.append("%s = -1;" % due)
                selected = set(cycles)
                wait = int(check["max_wait_cycles"])
                if cycles and max(cycles) + wait >= self.total:
                    self.fail(check, path, "handshake window needs more drain", "config_invalid")
                # The earliest outstanding level request determines the deadline;
                # one acknowledgement satisfies all requests observed before it.
                for cycle in range(min(cycles, default=self.total), self.total):
                    if cycle in selected:
                        self.add_assertion(check, cycle, check["req_port"], "$isunknown(%s) || $isunknown(%s)" % (req, ack), "0", req)
                        self.blocks[cycle].append("if (%s === 1'b1 && %s < 0) %s = %d;" % (req, due, due, cycle+wait))
                    self.blocks[cycle].append("if (%s === 1'b1) %s = -1;" % (ack, due))
                    self.add_assertion(check, cycle, check["ack_port"], "%s >= 0 && (%s || %d >= %s)" % (due, "$isunknown(%s)" % ack, cycle, due), "1'b1", ack)
                    self.blocks[cycle].append("if (%s >= 0 && %d >= %s) %s = -1;" % (due, cycle, due, due))
            elif kind == "queue_protocol":
                for output in ("count", "dout"):
                    name = self.component_port(check["queue_instance"], output, check, path)
                    ref = self.bindings[name]
                    for row in rows:
                        want = self.trace[row["cycle"]]["nets"][ref]
                        if want == "x":
                            self.fail(check, path, "queue expectation is undefined", "build_defect")
                        self.equality(check, row, name, want)
            elif kind == "fsm_path":
                instance = check["fsm_instance"]
                name = self.component_port(instance, "state", check, path)
                signal = self.port(name, check, path)
                params = next(c["params"] for c in self.config["components"] if c["id"] == instance)
                expected = [params["encoding"][state] for state in check["expected_states"]]
                position = "_path%d" % index
                last = "_last%d" % index
                seen = "_seen%d" % index
                self.declarations.extend(["integer %s;" % position, "reg [%d:0] %s;" % (self.ports[name]["width"]-1,last), "reg %s;" % seen])
                self.initial.extend(["%s = 0;" % position, "%s = 0;" % seen])
                for row in rows:
                    cycle = row["compare_cycle"]
                    guard = "1'b1" if not check["allow_repeats"] else "!%s || %s !== %s" % (seen, signal, last)
                    self.blocks[cycle].append("if (%s) begin case (%s)" % (guard, position))
                    for pos, value in enumerate(expected):
                        want = _literal(value, self.ports[name]["width"])
                        action = self.assertion(check,cycle,name,"%s !== %s" % (signal,want),want,signal)
                        self.blocks[cycle].append("%d: begin %s end" % (pos,action))
                    self.blocks[cycle].append("default: begin %s end endcase %s = %s + 1; end %s = %s; %s = 1;" % (self.assertion(check,cycle,name,"1'b1","0",signal), position,position,last,signal,seen))
                if rows:
                    self.finish.append(self.assertion(check,self.total-1,name,"%s != %d" % (position,len(expected)),str(len(expected)),position))
            else:
                self.fail(check, path + "/kind", "check kind has no implementation")
            self.plans.append({"check_index": index, "check_id": check["id"], "requirement_id": check["requirement_id"],
                               "kind": kind, "sample_cycles": cycles,
                               "emitted_assertions": self.comparisons-before,
                               "exercised": self.comparisons > before})
        covered = {plan["requirement_id"] for plan in self.plans if plan["exercised"]}
        for requirement in self.config["requirements"]:
            if requirement["mandatory"] and requirement["evidence_kind"] == "runtime_check" and requirement["id"] not in covered:
                raise _BuildError("requirement_uncovered:%s" % requirement["id"], "/requirements", "no exercised check for mandatory runtime requirement")

    def source(self):
        self.compile_checks()
        clocking = self.config.get("clocking")
        clock = self.symbols[clocking["clock_port"]] if clocking else None
        period = int(clocking["period_ns"]) if clocking else 2
        active = 1 if not clocking or clocking["active_edge"] == "posedge" else 0
        reset = clocking["reset"] if clocking else None
        initial_cycles = int(reset["assert_cycles"]) if reset else 0
        watchdog = (initial_cycles+self.total+MARGIN_CYCLES)*period
        lines = ["`timescale 1ns/1ps", "module %s;" % self.top, "integer _checks, _failures;"]
        for index, (name, port) in enumerate(self.ports.items()):
            lines.append("%s %s[%d:0] %s;" % ("reg" if port["direction"] == "input" else "wire",
                         "signed " if port["signed"] else "", port["width"]-1, self.symbols[name]))
            if port["direction"] == "output":
                lines.append("reg [%d:0] _prev%d;" % (port["width"]-1,index))
        lines.extend(self.declarations)
        lines.append("%s dut (%s);" % (self.config["interface"]["design_top"], ", ".join(".%s(%s)" % (name,self.symbols[name]) for name in self.ports)))
        lines.extend(['initial begin #%d; $fatal(1, "FODEX_WATCHDOG"); end' % watchdog,
                      "initial begin", "_checks = 0; _failures = 0;", *self.initial])
        for name, port in self.ports.items():
            if port["direction"] == "input":
                lines.append("%s = %s;" % (self.symbols[name], _literal(0,port["width"])))
        if clock:
            lines.append("%s = 1'b%d;" % (clock,1-active))
            # Drive reset from the opposite level to force the asynchronous edge.
            asserted = 1 if reset["polarity"] == "active_high" else 0
            rst = self.symbols[reset["port"]]
            lines.extend(["%s = 1'b%d; #0.001; %s = 1'b%d;" % (rst,1-asserted,rst,asserted)])
            for _ in range(initial_cycles):
                lines.extend(self.edge(clock,active,period))
            lines.append("%s = 1'b%d; #0.001;" % (rst,1-asserted))
        for index,(name,port) in enumerate(self.ports.items()):
            if port["direction"] == "output":
                lines.append("_prev%d = %s;" % (index,self.symbols[name]))
        for cycle,row in enumerate(self.trace):
            lines.append("// model cycle %d%s" % (cycle," (drain)" if cycle >= self.evidence["cycles"] else ""))
            for name,port in self.ports.items():
                if port["direction"] == "input" and (not clocking or name != clocking["clock_port"]):
                    lines.append("%s = %s;" % (self.symbols[name],_literal(row["inputs"][name],port["width"])))
            if clock:
                lines.extend(["#%s; %s = 1'b%d; #0.001;" % (period/2,clock,active)])
            else:
                lines.append("#1;")
            lines.extend(self.blocks[cycle])
            for index,(name,port) in enumerate(self.ports.items()):
                if port["direction"] == "output":
                    lines.append("_prev%d = %s;" % (index,self.symbols[name]))
            if clock:
                lines.append("#%s; %s = 1'b%d;" % (period/2-0.001,clock,1-active))
        lines.extend(self.finish)
        lines.extend(['$display("FODEX_CHECKS=%0d", _checks);',
                      'if (_failures != 0) $fatal(1, "FODEX_FAILURES=%0d", _failures);',
                      'if (_checks == 0) $fatal(1, "FODEX_NO_CHECKS");',
                      '$display("FODEX_TB_PASS"); $finish;', "end", "endmodule"])
        return "\n".join(lines)+"\n", watchdog

    @staticmethod
    def edge(clock,active,period):
        return ["#%s; %s = 1'b%d; #0.001;" % (period/2,clock,active),
                "#%s; %s = 1'b%d;" % (period/2-0.001,clock,1-active)]


def build_testbench(config, evaluation, *, tb_top):
    """Pure T05 entry. A build failure is unknown, never a DUT rejection."""
    if evaluation.status != "passed":
        return ToolResult("unknown", "Reference evaluation did not pass", evidence={
            "version": VERSION, "findings": evaluation.evidence.get("findings", [])})
    if evaluation.evidence["config_sha256"] != config_sha256(config):
        return ToolResult("unknown", "Configuration changed after evaluation", evidence={
            "version": VERSION, "findings": [{"error_code": "build_defect:config_identity", "path": "/", "diagnostic_class": "build_defect"}]})
    try:
        bench = _Bench(config,evaluation.evidence,tb_top)
        source,watchdog = bench.source()
        if len(source) > config["budgets"]["max_source_chars"]:
            raise _BuildError("budget_exceeded:max_source_chars", "/budgets/max_source_chars", "generated SV exceeds declared source budget")
        if bench.comparisons > config["budgets"]["max_expected_literals"]:
            raise _BuildError("budget_exceeded:max_expected_literals", "/budgets/max_expected_literals", "too many generated assertions")
        # Count mode prints at most one fixed diagnostic per emitted assertion.
        if bench.diagnostic_bytes > MAX_LOG_BYTES:
            raise _BuildError("budget_exceeded:diagnostic_log", "/checks", "potential failure output exceeds one MB")
    except _BuildError as error:
        return ToolResult("unknown", "Testbench construction stopped: "+error.detail, evidence={
            "version": VERSION, "findings": [{"error_code":error.code,"path":error.path,
            "diagnostic_class":error.code.split(":",1)[0],"detail":error.detail}]})
    return ToolResult("passed", "Built a specification-configured procedural testbench", evidence={
        "version": VERSION, "source": source, "sha256": hashlib.sha256(source.encode()).hexdigest(),
        "config_sha256": evaluation.evidence["config_sha256"], "tb_top": tb_top,
        "watchdog_ns": watchdog, "check_plans": bench.plans,
        "emitted_assertions": bench.comparisons, "max_log_bytes": MAX_LOG_BYTES,
        "estimated_diagnostic_bytes": bench.diagnostic_bytes,
        "coverage": "configured_requirements_unreviewed; not official functional correctness"})
