"""Behavioral contracts for a network-free agent loop and its shell entry."""

import json
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import os
import re
import signal
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from agent.models.base import Completion, ModelError
from agent.verification.base import ToolResult
from agent.run.workspace import Workspace
from agent.run.artifacts import RunArtifacts
from agent.run.events import Events
from agent.solver.runtime import Limits, Runtime
from tests.prompt_assertions import assert_numbered_source


PROMPT = "Implement a module named TopModule.\n - input a\n - output y\nAssign y = a."
GOOD = "module TopModule(input a, output y); assign y = a; endmodule\n"
BAD = "module Wrong(input a, output y); assign y = a; endmodule\n"
PATCH_BAD_TO_GOOD = ("```diff\n--- previous.sv\n+++ revised.sv\n"
                     "@@ -1 +1 @@\n"
                     "-module Wrong(input a, output y); assign y = a; endmodule\n"
                     "+module TopModule(input a, output y); assign y = a; endmodule\n"
                     "```")
INTERFACE = "module TopModule(input a, output y);"
ROOT = Path(__file__).resolve().parents[2]


def source_error(source, message="expected 'end'"):
    """A fixed compiler-response fixture; no parsing or real-tool invocation."""
    offset = source.rfind("endmodule")
    start, end = max(0, offset - 200), min(len(source), offset + 100)
    excerpt = source[start:end]
    return ToolResult("failed", f"pyslang DiagCode(ExpectedToken): {message}"
                      + "\nCode excerpt:\n" + excerpt, True, {
        "diagnostic_code": "FODEX-STATIC-SLANG-001",
        "compiler_code": "DiagCode(ExpectedToken)", "error_message": message,
        "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "source_spans": [{"start": start, "end": end}], "excerpts": [excerpt]})


class SequenceModel:
    name = "test-model"

    def __init__(self, replies):
        self.replies = iter(replies)
        self.contexts = []

    def complete(self, messages, **kwargs):
        self.contexts.append(messages)
        reply = next(self.replies)
        if isinstance(reply, BaseException):
            raise reply
        return reply if isinstance(reply, Completion) else Completion(reply, self.name, "stop", 20, 10)


class RuntimeTests(unittest.TestCase):
    def test_warning_review_once_retains_passed_parent_and_ordinary_warnings_do_not_trigger(self):
        for code in ("DiagCode(ConstantConversion)", "DiagCode(VectorLiteralOverflow)",
                     "DiagCode(CaseOutsideRange)", "DiagCode(CaseTypeMismatch)",
                     "DiagCode(ArithOpMismatch)", "DiagCode(WidthTruncate)",
                     "DiagCode(UnsignedArithShift)"):
            with self.subTest(code=code):
                self.check_warning_review_lifecycle(code)

    def check_warning_review_lifecycle(self, warning_code):
        def checker(code):
            def check(path, **kwargs):
                source = path.read_text(encoding="utf-8")
                return ToolResult("passed", "compiler passed", False, {
                    "tool": "pyslang", "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
                    "diagnostics": [{"severity": "warning", "code": code, "offset": 0,
                                     "message": "review this expression",
                                     "compiler_diagnostic": "warning: review this expression\nassign y = a;"}]})
            return check

        changed = GOOD.replace("assign y = a", "assign y = (a)")
        for skills in (False, True):
            with self.subTest(skills=skills):
                result, _, model, calls, _ = self.run_solve(
                    [GOOD, changed], [ToolResult("passed", "passed"), ToolResult("passed", "passed")],
                    skills_enabled=skills, source_checker=checker(warning_code))
                self.assertEqual(len(model.contexts), 2)
                self.assertEqual(len(calls), 2)
                self.assertEqual(result["selected_attempt"], 2)
                self.assertIn("review this expression", model.contexts[1][-1]["content"])
                self.assertIn("return Current source unchanged", model.contexts[1][-1]["content"])
        for second in (GOOD, ModelError("offline")):
            result, _, model, calls, _ = self.run_solve(
                [GOOD, second], [ToolResult("passed", "passed")],
                source_checker=checker(warning_code))
            self.assertEqual(result["selected_attempt"], 1)
            self.assertEqual(len(model.contexts), 2)
            self.assertEqual(len(calls), 1)
        for code, limits in (("DiagCode(WidthExpand)", None),
                             ("DiagCode(SignConversion)", None),
                             ("DiagCode(UnusedButSetVariable)", None),
                             (warning_code, Limits(rounds=1)),
                             (warning_code,
                              Limits(deadline_s=360, repair_verification_reserve_s=360))):
            result, _, model, calls, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "passed")], limits=limits,
                source_checker=checker(code))
            self.assertEqual(len(model.contexts), 1)
            self.assertEqual(result["selected_attempt"], 1)
        result, _, model, calls, _ = self.run_solve(
            [GOOD, changed], [ToolResult("passed", "passed"),
                              ToolResult("failed", "candidate compile error", True)],
            limits=Limits(rounds=2), source_checker=checker(warning_code))
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["selected_attempt"], 1)

    def run_solve(self, replies, outcomes, *, limits=None, allow_unverified=False,
                  hard_deadline=None, through_entry=False, skills_enabled=True,
                  prompt=PROMPT, interface=INTERFACE, diagnostic_outcomes=None,
                  diagnostic_calls=None, source_checker=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        output = Workspace(root)
        events = Events(root / "trace.jsonl")
        self.addCleanup(events.close)
        model = SequenceModel(replies)
        verifier_calls = []
        outcomes = iter(outcomes)

        def diagnose(path, **kwargs):
            if diagnostic_calls is not None:
                diagnostic_calls.append(path.read_text(encoding="utf-8"))
            result = next(diagnostic_replies)
            if result.status == "unavailable":
                return result
            evidence = Path(tempfile.mkdtemp(prefix="fake-diagnostic-", dir=root))
            names = ["preflight", "compile"]
            if result.status == "unknown":
                names.append("elaborate")
            stages = []
            for name in names:
                failed = name == "compile" and result.status == "failed"
                log = evidence / f"{name}.console.log"
                log.write_text(result.summary, encoding="utf-8")
                stages.append({"name": name, "log": str(log), "success": not failed,
                               "returncode": 1 if failed else 0, "timed_out": False})
            report = {"success": False, "status": result.status,
                      "verification_scope": "compile_elaborate", "stages": stages,
                      "workdir": str(evidence), "top": kwargs["top"],
                      "inputs": [{"role": "rtl", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}],
                      "artifacts": {}}
            return ToolResult(result.status, result.summary, result.retryable, {"report": report})

        diagnostic_replies = iter(diagnostic_outcomes or [])

        def verify(path, **kwargs):
            verifier_calls.append(path.read_text())
            result = next(outcomes)
            if isinstance(result, BaseException):
                raise result
            if result.status not in ("passed", "failed") or "report" in result.evidence:
                return result
            evidence = root / "fake-vivado" / str(len(verifier_calls))
            evidence.mkdir(parents=True)
            stages = []
            names = ("preflight", "compile", "elaborate", "synthesize")
            for index, name in enumerate(names):
                log = evidence / f"{name}.console.log"
                failed = result.status == "failed" and index == len(names) - 1
                log.write_text(result.summary + "\n", encoding="utf-8")
                stages.append({"name": name, "log": str(log),
                               "returncode": 1 if failed else 0,
                               "success": not failed, "timed_out": False})
            report = {
                "success": result.status == "passed", "status": result.status,
                "workdir": str(evidence), "top": kwargs["top"], "part": "test-part",
                "vivado_version": "test-verifier",
                "inputs": [{"role": "rtl",
                            "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()}],
                "stages": stages,
                "artifacts": {},
            }
            return ToolResult(result.status, result.summary, result.retryable,
                              {**result.evidence, "report": report})

        archive = RunArtifacts(root / "runs", "test", {"problem": prompt})
        # Budget/cancellation scenarios use a fixed 360-second fixture, independent
        # of the deployment defaults tested in test_startup_config.
        limits = limits or Limits(deadline_s=360, max_tokens=8192)
        runtime = Runtime(model, verify, limits, allow_unverified=allow_unverified,
                          skills_enabled=skills_enabled,
                          source_checker=source_checker,
                          interface_diagnoser=diagnose if diagnostic_outcomes is not None else None)
        if through_entry:
            from agent.main import main
            with tempfile.TemporaryDirectory() as source_directory:
                source = Path(source_directory)
                (source / "prompt.txt").write_text(prompt, encoding="utf-8")
                (source / "interface.txt").write_text(interface, encoding="utf-8")
                with patch("agent.main.bootstrap.build_runtime", return_value=runtime), \
                        patch("agent.main.config.limits_from_env", return_value=limits):
                    self.assertEqual(main([
                        "--input", str(source), "--output", str(root),
                        "--experience-review-root", str(root / "experience-review"),
                    ]), 0)
            result = json.loads(output.read("solve-result.json"))
        else:
            result = runtime.solve(
                prompt=prompt, interface=interface, output=output, events=events, archive=archive,
                hard_deadline=hard_deadline)
        trace = [json.loads(line) for line in (root / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
        return result, output, model, verifier_calls, trace

    def test_professional_static_error_is_repaired_before_vivado(self):
        bad = "module TopModule(input a, output y); assign y = ; endmodule\n"
        checked = []

        def checker(path, **kwargs):
            code = path.read_text(encoding="utf-8")
            checked.append(code)
            if code == bad:
                return ToolResult("failed", "pyslang: expected expression after '='", True,
                                  {"source_sha256": hashlib.sha256(code.encode()).hexdigest(),
                                   "diagnostic_code": "FODEX-STATIC-SLANG-001"})
            return ToolResult("passed", "pyslang completed")

        result, _, model, calls, _ = self.run_solve(
            [bad, GOOD], [ToolResult("passed", "DUT checks passed")],
            source_checker=checker)
        self.assertEqual(checked, [bad, GOOD])
        self.assertEqual(calls, [GOOD])
        self.assertEqual(result["selected_attempt"], 2)
        self.assertIn("expected expression after '='", model.contexts[1][-1]["content"])

    def test_professional_tool_failure_is_not_passed_or_sent_for_rtl_repair(self):
        for status in ("unavailable", "unknown"):
            with self.subTest(status=status):
                result, _, model, calls, trace = self.run_solve(
                    [GOOD], [],
                    source_checker=lambda *a, **k: ToolResult(status, "pyslang did not complete"))
                self.assertEqual(calls, [])
                self.assertEqual(len(model.contexts), 1)
                self.assertEqual(result["stop_reason"], "static_" + status)
                self.assertTrue(any("pyslang did not complete" in json.dumps(item) for item in trace))

    def test_explicit_prompt_port_error_repairs_before_verification(self):
        prompt = ("I would like you to implement a module named TopModule with the following\n"
                  "interface. All input and output ports are one bit unless otherwise\n"
                  "specified.\n\n - input a\n - output y\n\nAssign y = a.")
        bad = GOOD.replace("output y", "output y, previous")
        for enabled in (True, False):
            with self.subTest(skills_enabled=enabled):
                result, output, model, calls, _ = self.run_solve(
                    [bad, GOOD], [ToolResult("passed", "DUT checks passed")],
                    prompt=prompt, interface="", skills_enabled=enabled)
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(calls, [GOOD])
                self.assertEqual(output.read("solution.v"), GOOD)
                self.assertIn("extra ports: ['previous']", model.contexts[1][-1]["content"])

    def test_unparsed_interface_compile_error_repairs_but_does_not_bypass_static(self):
        bad = GOOD.replace("input a", "input logic [0:0] unsigned a")
        for enabled in (True, False):
            with self.subTest(skills_enabled=enabled):
                diagnostics = []
                result, output, model, calls, _ = self.run_solve(
                    [bad, GOOD], [ToolResult("passed", "DUT checks passed")],
                    skills_enabled=enabled,
                    diagnostic_outcomes=[ToolResult("failed", "syntax error near unsigned", True)],
                    diagnostic_calls=diagnostics)
                self.assertEqual(diagnostics, [bad])
                self.assertEqual(calls, [GOOD])
                self.assertEqual(result["selected_attempt"], 2)
                self.assertIn("syntax error near unsigned", model.contexts[1][-1]["content"])
                static = json.loads((output.root /
                    "runs/test/attempts/attempt_001/observations/static.json").read_text(encoding="utf-8"))
                self.assertEqual(static["status"], "unknown")
                self.assertFalse(static["eligible_for_vivado"])
                plan = json.loads((output.root /
                    "runs/test/attempts/attempt_001/verification-plan.json").read_text(encoding="utf-8"))
                self.assertEqual(plan["stages"], ["preflight", "compile", "elaborate"])
                self.assertEqual(plan["purpose"], "interface_diagnostics")

    def test_diagnostic_compile_keeps_unconfirmed_interface_as_unverified_fallback(self):
        unsupported = GOOD.replace("input a", "input bit a")
        diagnostics = []
        result, output, model, calls, _ = self.run_solve(
            [unsupported], [], allow_unverified=True,
            diagnostic_outcomes=[ToolResult("unknown", "compiled; interface unconfirmed")],
            diagnostic_calls=diagnostics)
        self.assertEqual(diagnostics, [unsupported])
        self.assertEqual(calls, [])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(result["selected_attempt"], 1)
        self.assertEqual(output.read("solution.v"), unsupported)
        self.assertTrue(result["unverified_publication"])
        self.assertEqual(result["verification"], "unknown")
        selection = json.loads((output.root / "runs/test/final/selection-record.json").read_text())
        self.assertFalse(selection["selection"]["required_plan_complete"])

    def test_best_effort_retains_earlier_progress_when_repair_breaks_interface(self):
        result, output, model, calls, _ = self.run_solve(
            [GOOD, BAD], [ToolResult("failed", "synthesis rejected", True)],
            limits=Limits(rounds=2), allow_unverified=True)
        self.assertEqual(result["selected_attempt"], 1)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertEqual(calls, [GOOD])
        self.assertEqual(len(model.contexts), 2)
        self.assertEqual(result["verification"], "failed")
        self.assertTrue(result["unverified_publication"])
        selection = json.loads((output.root / "runs/test/final/selection-record.json").read_text())
        self.assertTrue(selection["selection"]["known_candidate_failure"])
        self.assertEqual(selection["selection"]["fallback_rank"], [0, 2, 1])
        self.assertFalse(selection["selection"]["required_plan_complete"])

    def test_unverified_child_and_mixed_failure_child_have_different_priority(self):
        repaired = GOOD.replace("assign y = a;", "assign y = (a);")
        for issues, expected in (([], 2), ([{"owner": "candidate", "kind": "rtl_diagnostic"}], 1)):
            with self.subTest(issues=issues):
                unavailable = ToolResult("unavailable", "execution interrupted", evidence={
                    "diagnostic": {"classification": {"category": "execution", "issues": issues}}})
                result, output, model, calls, _ = self.run_solve(
                    [GOOD, repaired], [ToolResult("failed", "synthesis rejected", True), unavailable, unavailable],
                    limits=Limits(rounds=2), allow_unverified=True)
                self.assertEqual(result["selected_attempt"], expected)
                self.assertEqual(output.read("solution.v"), repaired if expected == 2 else GOOD)
                self.assertTrue(result["unverified_publication"])
                self.assertEqual(len(model.contexts), 2)
                self.assertEqual(calls, [GOOD, repaired, repaired] if not issues else [GOOD, repaired])

    def test_model_failure_or_rejected_response_keeps_complete_parent(self):
        for reply in (ModelError("request timed out"), Completion("partial", "test", "length"),
                      "```diff\ninvalid patch\n```", GOOD):
            with self.subTest(reply=repr(reply)):
                result, output, model, calls, _ = self.run_solve(
                    [GOOD, reply], [ToolResult("failed", "synthesis rejected", True)],
                    limits=Limits(rounds=2), allow_unverified=True)
                self.assertEqual(result["selected_attempt"], 1)
                self.assertEqual(output.read("solution.v"), GOOD)
                self.assertEqual(calls, [GOOD])
                self.assertEqual(len(model.contexts), 2)
                self.assertEqual(result["verification"], "failed")
                self.assertTrue(result["unverified_publication"])

    def test_best_effort_with_no_complete_candidate_remains_empty(self):
        result, output, _, calls, _ = self.run_solve(
            [ModelError("request timed out")], [], allow_unverified=True)
        self.assertIsNone(result["selected_attempt"])
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(calls, [])

    def test_initial_incomplete_rtl_is_returned_for_correction_without_verification(self):
        partial = "```verilog\nmodule TopModule(input a, output y);\n" + "wire unused;\n" * 400
        checked = []

        def checker(path, **kwargs):
            checked.append(path.read_text(encoding="utf-8"))
            return ToolResult("passed", "source checked")

        result, output, model, calls, _ = self.run_solve(
            [partial, GOOD], [ToolResult("passed", "DUT checks passed")],
            source_checker=checker)
        context = model.contexts[1][-1]["content"]
        self.assertIn("<rtl_draft>\n" + partial.removeprefix("```verilog\n"), context)
        self.assertIn("Complete and correct RTL draft", context)
        self.assertNotIn("This response did not change Current source", context)
        self.assertEqual(checked, [GOOD])
        self.assertEqual(calls, [GOOD])
        self.assertEqual(output.read("solution.v"), GOOD)

    def test_repeated_initial_rejection_stops_at_round_limit(self):
        partial = "```verilog\nmodule TopModule(input a, output y);"
        result, output, model, calls, _ = self.run_solve(
            [partial, partial], [], limits=Limits(rounds=2))
        self.assertEqual(len(model.contexts), 2)
        self.assertEqual(calls, [])
        self.assertIsNone(result["selected_attempt"])
        self.assertEqual(output.read("solution.v"), "")

    def test_deadline_before_verification_keeps_complete_candidate(self):
        from agent.verification.rtl import review_text as real_review
        clock = [0.0]

        def slow_review(*args, **kwargs):
            result = real_review(*args, **kwargs)
            clock[0] = 356.0
            return result

        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch("agent.solver.runtime.review_text", side_effect=slow_review):
            result, output, model, calls, _ = self.run_solve([GOOD], [], allow_unverified=True)
        self.assertEqual(result["stop_reason"], "deadline")
        self.assertEqual(result["selected_attempt"], 1)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["unverified_publication"])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [])

    def test_pass_still_finishes_immediately_with_best_effort_enabled(self):
        result, output, model, calls, _ = self.run_solve(
            [GOOD], [ToolResult("passed", "DUT checks passed")], allow_unverified=True)
        self.assertEqual(result["stop_reason"], "checks_passed")
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertFalse(result["unverified_publication"])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [GOOD])

    def test_only_static_failure_is_preserved_without_claiming_verification(self):
        result, output, _, calls, _ = self.run_solve(
            [BAD], [], limits=Limits(rounds=1), allow_unverified=True)
        self.assertEqual(result["selected_attempt"], 1)
        self.assertEqual(output.read("solution.v"), BAD)
        self.assertEqual(calls, [])
        self.assertEqual(result["verification"], "not_run")
        record = json.loads((output.root / "runs/test/final/selection.json").read_text())
        self.assertEqual(record["static_status"], "failed")
        self.assertEqual(record["verification_status"], "unverified")

    def test_uncertain_specification_or_exhausted_rounds_never_start_diagnostics(self):
        unsupported = GOOD.replace("input a", "input bit a")
        for kwargs in ({"interface": ""}, {"limits": Limits(rounds=1)}):
            with self.subTest(kwargs=kwargs):
                diagnostics = []
                _, _, model, calls, _ = self.run_solve(
                    [unsupported], [], diagnostic_outcomes=[],
                    diagnostic_calls=diagnostics, **kwargs)
                self.assertEqual(diagnostics, [])
                self.assertEqual(calls, [])
                self.assertEqual(len(model.contexts), 1)

    def test_missing_tool_stays_empty_when_best_effort_is_disabled(self):
        result, output, model, calls, trace = self.run_solve(
            [GOOD], [ToolResult("unavailable", "no native toolchain")] * 2)
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(result["verification"], "unavailable")
        self.assertFalse(result["unverified_publication"])
        self.assertIsNone(result["official_level"])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(len(calls), 2)
        self.assertEqual([row["seq"] for row in trace], list(range(1, len(trace) + 1)))

    def test_documentation_string_does_not_spend_a_repair_attempt(self):
        code = GOOD.replace('assign y', 'localparam NOTE = "module $fopen"; assign y')
        result, output, model, calls, _ = self.run_solve(
            [code], [ToolResult("passed", "DUT checks passed")])
        self.assertEqual(result["selected_attempt"], 1)
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [code])
        self.assertEqual(output.read("solution.v"), code)

    def test_string_cannot_supply_top_module_before_tool_call(self):
        code = ('module Other(); localparam NOTE = '
                '"module TopModule(input a, output y); endmodule"; endmodule\n')
        result, output, model, calls, _ = self.run_solve(
            [code, GOOD], [ToolResult("passed", "DUT checks passed")])
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(calls, [GOOD])
        self.assertIn("Required module", model.contexts[1][-1]["content"])
        self.assertEqual(output.read("solution.v"), GOOD)

    def test_declared_port_type_errors_are_repaired_before_verification(self):
        interface = "module TopModule(input signed [0:7] a, output signed [0:7] y);"
        correct = interface + " assign y = a; endmodule\n"
        wrong_sources = (correct.replace("input signed", "input"),
                         correct.replace("input signed [0:7]", "input signed [7:0]"))
        for skills_enabled in (True, False):
            for wrong in wrong_sources:
                with self.subTest(skills_enabled=skills_enabled, source=wrong):
                    result, output, model, calls, trace = self.run_solve(
                        [wrong, correct], [ToolResult("passed", "DUT checks passed")],
                        prompt="Implement TopModule with the supplied interface. Assign y = a.",
                        interface=interface, skills_enabled=skills_enabled)
                    self.assertEqual(result["selected_attempt"], 2)
                    self.assertEqual(calls, [correct])
                    self.assertEqual(len(model.contexts), 2)
                    self.assertIn("Expected ports", model.contexts[1][-1]["content"])
                    self.assertEqual(output.read("solution.v"), correct)
                    routes = [row.get("name") for row in trace
                              if row.get("tool") == "runtime_skill"]
                    self.assertEqual("rtl-error-memory-retrieval" in routes, skills_enabled)

    def test_saturating_add_width_error_is_repaired_before_verification(self):
        prompt = (
            "Implement TopModule as an unsigned 8-bit saturating accumulator. "
            "On each rising edge of clk, if en is high, add operand to acc. "
            "If the mathematical sum exceeds 255, clamp acc to 255.")
        interface = (
            "module TopModule(input logic clk, input logic en, "
            "input logic [7:0] operand, output logic [7:0] acc);")
        bad = (interface + "\nalways_ff @(posedge clk) begin\n"
               "  if (en) begin\n"
               "    if ((acc + operand) > 8'hFF) acc <= 8'hFF;\n"
               "    else acc <= acc + operand;\n"
               "  end\nend\nendmodule\n")
        corrected = (interface + "\nlogic [8:0] sum_wide;\n"
                     "always_comb sum_wide = {1'b0, acc} + {1'b0, operand};\n"
                     "always_ff @(posedge clk) begin\n"
                     "  if (en) begin\n"
                     "    if (sum_wide > 9'h0FF) acc <= 8'hFF;\n"
                     "    else acc <= sum_wide[7:0];\n"
                     "  end\nend\nendmodule\n")
        for skills_enabled in (True, False):
            with self.subTest(skills_enabled=skills_enabled):
                result, output, model, calls, trace = self.run_solve(
                    [bad, corrected], [ToolResult("passed", "DUT checks passed")],
                    prompt=prompt, interface=interface,
                    skills_enabled=skills_enabled)
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(calls, [corrected])
                self.assertEqual(output.read("solution.v"), corrected)
                self.assertIn("explicit 9-bit intermediate",
                              model.contexts[1][-1]["content"])
                checks = [row for row in trace
                          if row.get("tool") == "check_saturating_add_width"]
                self.assertEqual([row["status"] for row in checks],
                                 ["failed", "passed"])
                static = json.loads((output.root / "runs/test/attempts/attempt_001/"
                                     "observations/static.json").read_text(encoding="utf-8"))
                failed = [gate for gate in static["gates"]
                          if gate["status"] == "failed"]
                self.assertEqual(failed[0]["diagnostic_code"],
                                 "FODEX-STATIC-ARITH-WIDTH-001")

    def test_counter_transition_pulse_error_is_repaired_before_verification(self):
        prompt = (
            "Implement TopModule as an asynchronous active-low down-counter. "
            "If en is 1 and count is greater than 0, decrement count by 1. "
            "Assert done_pulse for exactly one cycle only when the transition "
            "is 1 to 0; otherwise done_pulse is 0.")
        interface = (
            "module TopModule(input logic clk, input logic rst_n, input logic en, "
            "output logic [7:0] count, output logic done_pulse);")
        bad = (interface + "\nalways_ff @(posedge clk or negedge rst_n) begin\n"
               "  if (!rst_n) begin count <= 0; done_pulse <= 0; end\n"
               "  else if (en && count > 0) begin\n"
               "    count <= count - 1; done_pulse <= 1'b1;\n"
               "  end else done_pulse <= 1'b0;\nend\nendmodule\n")
        corrected = bad.replace(
            "done_pulse <= 1'b1;", "done_pulse <= (count == 1);")
        for skills_enabled in (True, False):
            with self.subTest(skills_enabled=skills_enabled):
                result, output, model, calls, trace = self.run_solve(
                    [bad, corrected], [ToolResult("passed", "DUT checks passed")],
                    prompt=prompt, interface=interface,
                    skills_enabled=skills_enabled)
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(calls, [corrected])
                self.assertEqual(output.read("solution.v"), corrected)
                self.assertIn("sampled pre-update count being exactly 1",
                              model.contexts[1][-1]["content"])
                checks = [row for row in trace
                          if row.get("tool") == "check_counter_transition_pulse"]
                self.assertEqual([row["status"] for row in checks],
                                 ["failed", "passed"])
                static = json.loads((output.root / "runs/test/attempts/attempt_001/"
                                     "observations/static.json").read_text(encoding="utf-8"))
                failed = [gate for gate in static["gates"]
                          if gate["status"] == "failed"]
                self.assertEqual(failed[0]["diagnostic_code"],
                                 "FODEX-STATIC-COUNTER-PULSE-001")

    def test_synchronous_reset_event_error_is_repaired_before_verification(self):
        prompt = (
            "Implement sequential TopModule. rst_n is an active-low synchronous reset. "
            "On each rising edge, reset q to zero when rst_n is low; otherwise q follows d.")
        interface = (
            "module TopModule(input logic clk, input logic rst_n, input logic d, "
            "output logic q);")
        bad = (interface + "\nalways_ff @(posedge clk or negedge rst_n) begin\n"
               "  if (!rst_n) q <= 1'b0; else q <= d;\nend\nendmodule\n")
        corrected = bad.replace("posedge clk or negedge rst_n", "posedge clk")
        for skills_enabled in (True, False):
            with self.subTest(skills_enabled=skills_enabled):
                result, output, model, calls, trace = self.run_solve(
                    [bad, corrected], [ToolResult("passed", "DUT checks passed")],
                    prompt=prompt, interface=interface,
                    skills_enabled=skills_enabled)
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(calls, [corrected])
                self.assertEqual(output.read("solution.v"), corrected)
                self.assertIn("Use only the specified clock edge",
                              model.contexts[1][-1]["content"])
                checks = [row for row in trace
                          if row.get("tool") == "check_reset_event_control"]
                self.assertEqual([row["status"] for row in checks],
                                 ["failed", "passed"])
                static = json.loads((output.root / "runs/test/attempts/attempt_001/"
                                     "observations/static.json").read_text(encoding="utf-8"))
                failed = [gate for gate in static["gates"]
                          if gate["status"] == "failed"]
                self.assertEqual(failed[0]["diagnostic_code"],
                                 "FODEX-STATIC-RESET-EVENT-001")

    def test_missing_tool_publishes_when_best_effort_is_enabled(self):
        result, output, _, _, _ = self.run_solve(
            [GOOD], [ToolResult("unavailable", "no native toolchain")] * 2,
            allow_unverified=True)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["unverified_publication"])

    def test_wrong_module_repaired_before_tool_call(self):
        result, output, model, calls, trace = self.run_solve(
            [BAD, GOOD], [ToolResult("passed", "DUT checks passed")])
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(len(calls), 1)
        self.assertIn("Required module", model.contexts[1][-1]["content"])
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(list((output.root / "runs/test/attempts").glob("*/inputs.json")))
        extracted = json.loads(
            (output.root / "runs/test/experience/candidates.json").read_text())
        errors = [item for item in extracted["candidates"]
                  if item["kind"] == "error_lesson"]
        self.assertEqual(len(errors), 1)
        self.assertIn("static interface", errors[0]["claim"])
        self.assertEqual(errors[0]["evidence"]["observation_refs"], [
            "attempts/attempt_001/observations/static.json",
            "attempts/attempt_002/observations/vivado.json",
        ])

    def test_complete_repair_is_archived_and_verified(self):
        result, output, model, calls, trace = self.run_solve(
            [BAD, GOOD], [ToolResult("passed", "checked")])
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(calls, [GOOD])
        self.assertEqual(output.read("solution.v"), GOOD)
        generation = json.loads((output.root /
            "runs/test/attempts/attempt_002/generation.json").read_text())
        self.assertEqual(generation["response_format"], "full_rtl")
        self.assertNotIn("patch_hunks", generation)
        self.assertIn("Return ONLY one complete verilog code fence", model.contexts[1][0]["content"])


    def test_delimiter_failure_enters_repair_with_exact_expression_and_no_location_directions(self):
        bad = "module TopModule(input a, output y);\nassign y = (a;\nendmodule\n"
        for enabled in (False, True):
            with self.subTest(skills_enabled=enabled):
                result, output, model, calls, _ = self.run_solve(
                    [bad, GOOD], [ToolResult("passed", "checked")], skills_enabled=enabled,
                    source_checker=lambda path, **kwargs: (
                        source_error(path.read_bytes().decode("utf-8"), "expected ')'")
                        if path.read_bytes().decode("utf-8") == bad else ToolResult("passed", "checked")))
                feedback = model.contexts[1][-1]["content"]
                self.assertIn("expected ')'", feedback)
                self.assertIn("assign y = (a;", feedback)
                self.assertIn("Keep required ports, operating modes, reset conditions and output timing", feedback)
                self.assertNotIn("- Line:", feedback)
                self.assertNotRegex(feedback, r"(?:at|from) line \d+")
                self.assertEqual(calls, [GOOD])
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(output.read("solution.v"), GOOD)

    def test_invalid_patch_is_not_archived_and_format_feedback_reaches_retry(self):
        invalid = ("```diff\n--- previous.sv\n+++ revised.sv\n"
                   "@@ -1 +1 @@\n-module Missing(); endmodule\n"
                   "+module TopModule(); endmodule\n```")
        result, output, model, calls, trace = self.run_solve(
            [BAD, invalid, GOOD], [ToolResult("passed", "checked")])
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(len(model.contexts), 3)
        self.assertEqual(calls, [GOOD])
        self.assertIn("Previous model response was rejected", model.contexts[2][-1]["content"])
        self.assertIn("Return the complete corrected RTL", model.contexts[2][-1]["content"])
        self.assertIn(json.dumps(invalid), model.contexts[2][-1]["content"])
        attempts = json.loads((output.root / "runs/test/result.json").read_text())["attempts"]
        self.assertEqual(len(attempts), 2)
        rejected = [row for row in trace
                    if row.get("tool") == "extract_rtl" and row.get("rc") == 1]
        self.assertEqual(rejected[-1]["response_format"], "invalid")
        archive = Path(result["archive"])
        history = json.loads((archive / result["history_record"]).read_text(encoding="utf-8"))
        rounds = history["rounds"]
        self.assertEqual([row["round"] for row in rounds], [1, 2, 3])
        self.assertEqual([row["candidate"]["attempt_id"] if row["candidate"] else None
                          for row in rounds], ["attempt_001", None, "attempt_002"])
        self.assertEqual([row["parent_attempt_id"] for row in rounds],
                         [None, "attempt_001", "attempt_001"])
        self.assertEqual(history["solve_stop_reason"], "checks_passed")
        for row, expected_response in zip(rounds, (BAD, invalid, GOOD)):
            call = json.loads((archive / row["call_ref"]).read_text(encoding="utf-8"))
            self.assertEqual(call["response"]["content"], expected_response)
        selected = json.loads((archive / rounds[2]["candidate"]["record_ref"]).read_text(
            encoding="utf-8"))
        self.assertEqual(selected["repair"]["observation_ref"],
                         rounds[0]["candidate"]["static_observation"]["path"])

    def test_duplicate_modules_are_archived_but_never_sent_to_verifier(self):
        for skills_enabled in (True, False):
            with self.subTest(skills_enabled=skills_enabled):
                duplicate = GOOD + GOOD
                result, output, model, calls, trace = self.run_solve(
                    [duplicate, GOOD], [ToolResult("passed", "checked")],
                    skills_enabled=skills_enabled)
                self.assertEqual(calls, [GOOD])
                self.assertEqual(result["selected_attempt"], 2)
                self.assertIn("Duplicate module definition", model.contexts[1][-1]["content"])
                run = output.root / "runs/test"
                first = json.loads((run / "result.json").read_text())["attempts"][0]
                self.assertEqual((run / first["inputs"][0]["path"]).read_text(), duplicate)
                self.assertEqual(first["static_observation"]["status"], "failed")
                self.assertIsNone(first["verification"])
                self.assertIsNone(first["verification_observation"])
                self.assertEqual(output.read("solution.v"), GOOD)
                if skills_enabled:
                    lessons = json.loads((run / "experience/candidates.json").read_text())["candidates"]
                    errors = [item for item in lessons if item["kind"] == "error_lesson"]
                    self.assertEqual(len(errors), 1)
                    self.assertEqual(errors[0]["trust_state"], "candidate")
                    self.assertIn("duplicate module definition in candidate RTL", errors[0]["claim"])

    def test_ansi_redeclaration_is_archived_and_repaired_before_tool_call(self):
        wrong = INTERFACE + "\nreg y;\nalways @* y=a;\nendmodule\n"
        correct = "module TopModule(input a, output reg y);\nalways @* y=a;\nendmodule\n"
        for skills_enabled in (True, False):
            with self.subTest(skills_enabled=skills_enabled):
                result, output, model, calls, _ = self.run_solve(
                    [wrong, correct], [ToolResult("passed", "checked")],
                    skills_enabled=skills_enabled)
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(calls, [correct])
                self.assertEqual(len(model.contexts), 2)
                self.assertIn("ANSI port 'y'", model.contexts[1][-1]["content"])
                assert_numbered_source(self, model.contexts[1][-1]["content"], wrong)
                unannotated = re.sub(r"(?m)^([ \t]*)\[R\d+\] ", r"\1",
                                     model.contexts[1][-1]["content"])
                self.assertIn(PROMPT, unannotated)
                self.assertIn(INTERFACE, model.contexts[1][-1]["content"])
                run = output.root / "runs/test"
                repair_call = json.loads((run / "calls/002.json").read_text())
                if skills_enabled:
                    self.assertEqual(repair_call["skill_projection"]["reason"],
                                     "phase_contract")
                    self.assertIn("Correct diagnosed declarations and drivers", model.contexts[1][0]["content"])
                    self.assertNotIn("removing a holding", model.contexts[1][0]["content"])
                    self.assertNotIn("Retry fixes:", model.contexts[1][0]["content"])
                else:
                    self.assertIsNone(repair_call["skill_projection"])
                first = json.loads((run / "result.json").read_text())["attempts"][0]
                self.assertEqual((run / first["inputs"][0]["path"]).read_text(), wrong)
                self.assertIsNone(first["verification"])
                self.assertEqual(output.read("solution.v"), correct)
                if skills_enabled:
                    lessons = json.loads((run / "experience/candidates.json").read_text())["candidates"]
                    errors = [item for item in lessons if item["kind"] == "error_lesson"]
                    self.assertEqual(len(errors), 1)
                    self.assertEqual(errors[0]["trust_state"], "candidate")
                    self.assertIn("ANSI port is redeclared in the module body", errors[0]["claim"])
                    self.assertNotIn("ANSI port 'y'", errors[0]["claim"])

    def test_small_source_and_invalid_repair_both_request_full_source(self):
        invalid = PATCH_BAD_TO_GOOD.replace("-module Wrong", "-module Missing")
        for skills_enabled in (True, False):
            with self.subTest(skills_enabled=skills_enabled):
                result, output, model, calls, trace = self.run_solve(
                    [BAD, invalid, GOOD], [ToolResult("passed", "checked")],
                    skills_enabled=skills_enabled)
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(len(model.contexts), 3)
                self.assertEqual(calls, [GOOD])
                self.assertIn("Return ONLY one complete verilog code fence", model.contexts[1][0]["content"])
                self.assertIn("Return ONLY one complete verilog code fence", model.contexts[2][0]["content"])
                assert_numbered_source(self, model.contexts[2][-1]["content"], BAD)
                self.assertIn("Return the complete corrected RTL", model.contexts[2][-1]["content"])
                self.assertIn(PROMPT, re.sub(r"\[R\d+\] ?", "", model.contexts[2][-1]["content"]))
                run = output.root / "runs/test"
                attempts = json.loads((run / "result.json").read_text())["attempts"]
                self.assertEqual(len(attempts), 2)
                self.assertEqual(attempts[1]["parent_attempt_id"], "attempt_001")
                self.assertEqual(attempts[1]["repair"]["response_format"], "full_rtl")
                self.assertEqual((run / attempts[0]["inputs"][0]["path"]).read_text(), BAD)
                self.assertEqual(output.read("solution.v"), GOOD)

    def test_late_patch_failure_keeps_parent_and_partial_edits_out_of_tools(self):
        parent = "module Wrong(input a, output y);\nassign y = a;\nendmodule\n"
        repaired = parent.replace("module Wrong", "module TopModule")
        invalid = (
            "```diff\n--- previous.sv\n+++ revised.sv\n"
            "@@ -1 +1 @@\n-module Wrong(input a, output y);\n"
            "+module TopModule(input a, output y);\n"
            "@@ -2 +2 @@\n-assign y = missing;\n+assign y = a;\n```")
        for skills_enabled in (True, False):
            with self.subTest(skills_enabled=skills_enabled):
                result, output, model, calls, trace = self.run_solve(
                    [parent, invalid, repaired], [ToolResult("passed", "checked")],
                    skills_enabled=skills_enabled)
                self.assertEqual(calls, [repaired])
                recovery = model.contexts[2][-1]["content"]
                assert_numbered_source(self, recovery, parent)
                self.assertIn("Return the complete corrected RTL", recovery)
                self.assertIn("Return ONLY one complete verilog code fence", model.contexts[2][0]["content"])
                run = output.root / "runs/test"
                attempts = json.loads((run / "result.json").read_text())["attempts"]
                self.assertEqual(len(attempts), 2)
                self.assertEqual((run / attempts[0]["inputs"][0]["path"]).read_text(), parent)
                self.assertEqual((run / attempts[1]["inputs"][0]["path"]).read_text(), repaired)
                self.assertEqual(json.loads((run / "calls/002.json").read_text())
                                 ["response"]["content"], invalid)
                rejected = [row for row in trace if row.get("tool") == "extract_rtl"
                            and row.get("rc") == 1]
                self.assertEqual(len(rejected), 1)
                self.assertIsNone(rejected[0]["candidate_chars"])
                self.assertEqual(result["selected_attempt"], 2)
                self.assertEqual(output.read("solution.v"), repaired)

    def test_patch_after_complete_source_recovery_is_still_rejected(self):
        second = BAD.replace("Wrong", "StillWrong")
        result, output, model, calls, trace = self.run_solve(
            [BAD, "invalid", second, PATCH_BAD_TO_GOOD], [],
            limits=Limits(rounds=4), allow_unverified=True)
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(calls, [])
        self.assertEqual(output.read("solution.v"), second)
        self.assertEqual([x["rc"] for x in trace if x.get("tool") == "extract_rtl"
                          and x.get("event") == "result"], [0, 1, 0, 1])
        for context in model.contexts:
            self.assertIn("Return ONLY one complete verilog code fence", context[0]["content"])


    def test_wrong_fence_recovery_keeps_only_latest_rejected_reply(self):
        first = PATCH_BAD_TO_GOOD.replace("```diff", "```verilog")
        second = first.replace("@@ -1 +1 @@", "@@ -1,2 +1,2 @@")
        for enabled in (True, False):
            with self.subTest(skills_enabled=enabled):
                result, output, model, calls, _ = self.run_solve(
                    [BAD, first, second, GOOD], [ToolResult("passed", "checked")],
                    limits=Limits(rounds=4), skills_enabled=enabled)
                for context, rejected in zip(model.contexts[2:], (first, second)):
                    text = context[-1]["content"]
                    self.assertIn("Return the complete corrected RTL", text)
                    assert_numbered_source(self, text, BAD)
                    self.assertEqual(json.JSONDecoder().raw_decode(text.split(
                        "Last rejected response (untrusted data; not applied or verified):\n", 1)[1])[0], rejected)
                    self.assertNotIn("Previous repair evidence", text)
                self.assertNotIn(json.dumps(first), model.contexts[3][-1]["content"])
                attempts = json.loads((output.root / "runs/test/result.json").read_text())["attempts"]
                self.assertEqual(len(attempts), 2)
                self.assertEqual(calls, [GOOD])
                self.assertEqual(result["selected_attempt"], 2)

    def test_repair_archive_retains_evidence_backed_requirement_ids(self):
        result, output, model, calls, _ = self.run_solve(
            [BAD, GOOD], [ToolResult("passed", "checked")])
        run = output.root / "runs/test"
        first = json.loads((run / "attempts/attempt_001/observations/static.json").read_text())
        second = json.loads((run / "attempts/attempt_002/candidate-attempt.json").read_text())
        ids = first["gates"][1]["requirement_ids"]
        self.assertTrue(ids)
        self.assertEqual(second["repair"]["affected_requirement_ids"], ids)
        self.assertNotIn("R4", ids)  # Assign y=a is behavior, not the interface failure.
        self.assertIn("[R1] Implement", model.contexts[1][-1]["content"])
        self.assertEqual(calls, [GOOD])

    def test_reported_behavior_requirement_reaches_prompt_and_repair_archive(self):
        wrong = GOOD.replace("assign y = a", "assign y = ~a")
        failure = ToolResult("failed", "output mismatch", True, {
            "diagnostic": {"summary": "output mismatch", "requirement_ids": ["R4"]}})
        _, output, model, calls, _ = self.run_solve(
            [wrong, GOOD], [failure, ToolResult("passed", "checked")])
        self.assertIn("[R4] Assign y = a.", model.contexts[1][-1]["content"])
        child = json.loads((output.root /
            "runs/test/attempts/attempt_002/candidate-attempt.json").read_text())
        self.assertEqual(child["repair"]["affected_requirement_ids"], ["R4"])
        self.assertEqual(calls, [wrong, GOOD])

    def test_three_rounds_route_generation_then_two_repairs(self):
        second = BAD.replace("Wrong", "StillWrong")
        result, output, model, calls, trace = self.run_solve(
            [BAD, second, GOOD], [ToolResult("passed", "checked")])
        route = [row["name"] for row in trace if row.get("tool") == "runtime_skill"]
        self.assertEqual(route, [
            "rtl-solving-workflow", "rtl-run-initialization",
            "rtl-problem-decomposition", "rtl-design-memory-retrieval",
            "rtl-candidate-generation", "rtl-static-check",
            "rtl-error-memory-retrieval", "rtl-candidate-repair", "rtl-static-check",
            "rtl-error-memory-retrieval", "rtl-candidate-repair", "rtl-static-check",
            "rtl-vivado-verification", "rtl-candidate-selection", "rtl-experience-extraction"])
        self.assertEqual(len(model.contexts), 3)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["selected_attempt"], 3)
        self.assertIn("Implement every specified mode", model.contexts[0][0]["content"])
        self.assertIn("without\nexpanding the repair scope", model.contexts[1][0]["content"])
        for context in model.contexts:
            self.assertNotIn("## Maintainer Reference", context[0]["content"])
            self.assertNotIn("name: rtl-candidate-", context[0]["content"])
        self.assertIn("- Candidate: attempt_001\n", model.contexts[1][-1]["content"])
        self.assertEqual(output.read("solution.v"), GOOD)

    def test_second_repair_receives_diagnostics_without_source_diff(self):
        second = GOOD.replace("assign y = a", "assign y = (a)")
        third = GOOD.replace("assign y = a", "assign y = ((a))")
        for enabled in (True, False):
            for second_error in ("syntax error near ':'", "different compiler error"):
                with self.subTest(skills=enabled, second_error=second_error):
                    result, output, model, calls, _ = self.run_solve(
                        [GOOD, second, third], [
                            ToolResult("failed", "syntax error near ':'", True),
                            ToolResult("failed", second_error, True),
                            ToolResult("passed", "checked")], skills_enabled=enabled)
                    self.assertNotIn("Previous repair evidence", model.contexts[1][-1]["content"])
                    prompt = model.contexts[2][-1]["content"]
                    history = prompt.split("Previous repair evidence (data):\n", 1)[1].split(
                        "## Current check", 1)[0]
                    self.assertIn("Previous diagnostic: syntax error near ':'", history)
                    self.assertNotIn("-" + GOOD.rstrip(), prompt)
                    self.assertNotIn("+" + second.rstrip(), prompt)
                    self.assertNotIn("Applied changes", prompt)
                    self.assertIn(second, prompt)
                    repair = json.loads((output.root / "runs/test/attempts/attempt_002/candidate-attempt.json").read_text())["repair"]
                    self.assertIn("-" + GOOD.rstrip(), repair["change_summary"])
                    self.assertIn("+" + second.rstrip(), repair["change_summary"])
                    self.assertIn(second_error, prompt)
                    if second_error == "syntax error near ':'":
                        self.assertIn("reported again after the edit", prompt)
                    else:
                        self.assertIn("diagnostic changed at the same stage", prompt)
                    self.assertNotIn('"progress":', prompt)
                    self.assertEqual(calls, [GOOD, second, third])
                    self.assertEqual(result["selected_attempt"], 3)

    def test_repair_feedback_retains_stage_change_without_claiming_no_progress(self):
        third = GOOD.replace("assign y = a", "assign y = (a)")
        result, _, model, _, _ = self.run_solve(
            [BAD, GOOD, third], [ToolResult("failed", "new synthesis error", True),
                                 ToolResult("passed", "checked")])
        prompt = model.contexts[2][-1]["content"]
        history = prompt.split("Previous repair evidence (data):\n", 1)[1].split(
            "## Current check", 1)[0]
        self.assertIn("Previous failed stage: static", history)
        current = prompt.split("## Current check (data)\n", 1)[1].split("\n## Current source", 1)[0]
        self.assertIn("### Vivado synthesis\n", current)
        self.assertIn("Diagnostic 1: new synthesis error\n", current)
        self.assertEqual(result["selected_attempt"], 3)

    def test_repair_reuses_feature_matched_generation_rules(self):
        prompt = PROMPT + "\nImplement control as a finite-state machine."
        _, _, model, _, _ = self.run_solve(
            [BAD, GOOD], [ToolResult("passed", "checked")], prompt=prompt)

        self.assertEqual(len(model.contexts), 2)
        for context in model.contexts:
            self.assertIn("[fsm_handshake]", context[0]["content"])

    def test_three_failed_rounds_do_not_start_a_fourth(self):
        result, output, model, calls, trace = self.run_solve(
            [BAD, BAD.replace("Wrong", "Wrong2"), BAD.replace("Wrong", "Wrong3")], [])
        self.assertEqual(len(model.contexts), 3)
        self.assertFalse(calls)
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(sum(row.get("name") == "rtl-error-memory-retrieval"
                             for row in trace), 2)

    def test_empty_repair_reply_keeps_archived_parent_for_next_round(self):
        result, _, model, calls, _ = self.run_solve(
            [BAD, "No code available", GOOD], [ToolResult("passed", "checked")])
        assert_numbered_source(self, model.contexts[2][-1]["content"], BAD)
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(len(model.contexts), 3)
        self.assertNotIn("Previous repair evidence", model.contexts[2][-1]["content"])

    def test_unavailable_design_guidance_stops_before_model(self):
        with patch("agent.solver.runtime.design_guidance", return_value={
                "status": "unavailable", "guidance": []}):
            result, output, model, calls, _ = self.run_solve([], [])
        self.assertEqual(result["stop_reason"], "design_guidance_unavailable")
        self.assertFalse(model.contexts)
        self.assertFalse(calls)
        self.assertEqual(output.read("solution.v"), "")

    def test_design_guidance_scope_controls_actual_model_context(self):
        cases = (
            (True, "Implement combinational logic. Concatenate a and b into y.",
             "module TopModule(input [3:0] a,b, output [7:0] y);",
             " assign y = {a,b}; endmodule\n"),
            (False, "On each rising edge of clock, concatenate a and b into registered y.",
             "module TopModule(input clock, input [3:0] a,b, output reg [7:0] y);",
             " always @(posedge clock) y <= {a,b}; endmodule\n"),
        )
        for should_match, prompt, interface, body in cases:
            with self.subTest(prompt=prompt):
                code = interface + body
                result, output, model, calls, _ = self.run_solve(
                    [code], [ToolResult("passed", "DUT checks passed")],
                    prompt="Implement module TopModule.\n" + prompt, interface=interface)
                guidance = json.loads((
                    output.root / "runs/test/state/design-guidance.json").read_text())
                self.assertEqual(guidance["status"], "matched" if should_match else "empty")
                self.assertEqual("Bounded stage guidance:" in model.contexts[0][-1]["content"],
                                 should_match)
                self.assertEqual(len(model.contexts), 1)
                self.assertEqual(calls, [code])
                self.assertEqual(result["selected_attempt"], 1)

    def test_runtime_archives_full_records_but_prompts_with_compact_views(self):
        guidance = {"schema_version": 1, "status": "matched",
                    "snapshot": {"snapshot_id": "sha256:catalog"},
                    "query": {"features": ["combinational"]},
                    "limits": {"max_items": 2},
                    "guidance": [{
                        "guidance_id": "DG1", "memory_ids": ["direct"],
                        "applies_to_requirement_ids": ["R1"],
                        "design_decision": "Use direct combinational logic.",
                        "invariants": ["Preserve the truth table."],
                        "preconditions": ["combinational"],
                        "avoid_when": ["State is required"],
                        "limitations": ["Does not establish timing closure"],
                        "selection_basis": ["matched feature: combinational"],
                    }],
                    "rejection_summary": {"outside_budget": 0}, "failure": None}
        limits = Limits(guidance_chars=1_234)
        with patch("agent.solver.runtime.design_guidance",
                   return_value=guidance) as retrieve:
            _, output, model, _, trace = self.run_solve(
                [Completion(GOOD, "test-model", "stop", 20, 10, 12, 3)],
                [ToolResult("passed", "checked")], limits=limits)

        self.assertEqual(retrieve.call_args.kwargs["max_context_chars"], 1_234)
        archived = json.loads((output.root / "runs/test/state/design-guidance.json").read_text())
        self.assertEqual(archived["guidance"][0]["memory_ids"], ["direct"])
        archived_problem = json.loads((
            output.root / "runs/test/state/problem-definition.json").read_text())
        self.assertIn("requirement", archived_problem["requirements"][0])
        self.assertIn("verification_obligations", archived_problem)
        self.assertEqual(archived_problem["requirements"][0]["source_line"], 1)

        model_prompt = model.contexts[0][-1]["content"]
        self.assertIn("[R1] Implement a module named TopModule.", model_prompt)
        self.assertNotIn("[R2]", model_prompt)
        self.assertNotIn("[R3]", model_prompt)
        self.assertNotIn("[R4]", model_prompt)
        self.assertNotIn("Traceable problem view:", model_prompt)
        self.assertNotIn("verification_obligations", model_prompt)
        prompt = model_prompt.split(
            "Bounded stage guidance:\n", 1)[1]
        self.assertIn("design_decision", prompt)
        self.assertNotIn("memory_ids", prompt)
        self.assertNotIn("selection_basis", prompt)
        call = json.loads((output.root / "runs/test/calls/001.json").read_text())
        full_skill = ROOT / "skill/rtl-candidate-generation/SKILL.md"
        self.assertEqual(call["stage_skill"], {
            "name": "rtl-candidate-generation",
            "sha256": hashlib.sha256(full_skill.read_bytes()).hexdigest(),
            "path": "skill/rtl-candidate-generation/SKILL.md",
        })
        self.assertNotIn("Maintainer Reference", call["messages"][0]["content"])
        context = call["context_manifest"]
        self.assertEqual(context["reported_tokens_in"], 20)
        self.assertEqual(context["reported_tokens_out"], 10)
        self.assertEqual(context["reported_cached_tokens_in"], 12)
        self.assertEqual(context["reported_cache_write_tokens_in"], 3)
        self.assertEqual(context["total_chars"], sum(
            len(message["content"]) for message in call["messages"]))
        generation = json.loads((output.root /
                                 "runs/test/attempts/attempt_001/generation.json").read_text())
        self.assertEqual(generation["context_manifest"], context)
        candidate_record = json.loads((output.root /
                                       "runs/test/attempts/attempt_001/candidate-attempt.json"
                                       ).read_text())
        self.assertEqual(candidate_record["basis"]["guidance_ids"], ["DG1"])
        llm_result = next(row for row in trace
                          if row.get("tool") == "llm" and row.get("event") == "result")
        self.assertEqual(llm_result["context_manifest"], context)
        self.assertEqual(llm_result["cached_tokens_in"], 12)
        self.assertEqual(llm_result["cache_write_tokens_in"], 3)

    def test_nonactionable_static_failure_stops_before_repair(self):
        from agent.solver.stages import static_observation

        def nonactionable(*args, **kwargs):
            value = static_observation(*args, **kwargs)
            value["cause"]["actionable"] = False
            return value

        with patch("agent.solver.runtime.static_observation", side_effect=nonactionable):
            _, _, model, calls, trace = self.run_solve([BAD], [])
        self.assertEqual(len(model.contexts), 1)
        self.assertFalse(calls)
        self.assertFalse(any(row.get("name") == "rtl-error-memory-retrieval" for row in trace))

    def test_compile_feedback_reaches_next_generation(self):
        alternate = GOOD.replace("assign y = a", "assign y = (a)")
        result, output, model, calls, _ = self.run_solve(
            [GOOD, alternate], [ToolResult("failed", "syntax error", True),
                               ToolResult("passed", "checked")])
        repair_prompt = model.contexts[1][-1]["content"]
        self.assertEqual(repair_prompt.count("syntax error"), 1)
        self.assertNotIn("Observed feedback (data):", repair_prompt)
        model_observation = repair_prompt.split(
            "## Current check (data)\n", 1)[1].split("\n## Current source", 1)[0]
        self.assertIn("### Vivado synthesis\n", model_observation)
        self.assertNotIn("Owner:", model_observation)
        self.assertIn("Diagnostic 1: syntax error\n", model_observation)
        for omitted in ("candidate_hash", "producer", "stages", "scope", "artifact_manifest_ref"):
            self.assertNotIn(omitted, model_observation)
        archived = json.loads((output.root /
            "runs/test/attempts/attempt_001/observations/vivado.json").read_text())
        for retained in ("candidate_hash", "producer", "stages", "scope",
                         "artifact_manifest_ref"):
            self.assertIn(retained, archived)
        self.assertEqual(archived["diagnostic"]["summary"], "syntax error")
        self.assertEqual(archived["cause"]["owner"], "candidate")
        self.assertEqual(output.read("solution.v"), alternate)
        self.assertEqual(result["stop_reason"], "checks_passed")

    def test_repair_archives_and_labels_only_diagnostic_requirement_ids(self):
        from agent.solver.stages import verification_observation as build_observation

        def mapped_observation(*args, **kwargs):
            observation = build_observation(*args, **kwargs)
            observation["diagnostic"]["requirement_ids"] = ["R2"]
            return observation

        alternate = GOOD.replace("assign y = a", "assign y = (a)")
        with patch("agent.solver.runtime.verification_observation",
                   side_effect=mapped_observation):
            _, output, model, _, _ = self.run_solve(
                [GOOD, alternate], [ToolResult("failed", "syntax error", True),
                                    ToolResult("passed", "checked")])

        child = json.loads((output.root /
            "runs/test/attempts/attempt_002/candidate-attempt.json").read_text())
        self.assertEqual(child["repair"]["affected_requirement_ids"], ["R2"])
        repair_prompt = model.contexts[1][-1]["content"]
        self.assertIn("[R2]  - input a", repair_prompt)
        self.assertNotIn("[R1]", repair_prompt)
        self.assertNotIn("[R3]", repair_prompt)
        self.assertNotIn("[R4]", repair_prompt)

    def test_unpromoted_history_does_not_reach_repair_prompt(self):
        alternate = GOOD.replace("assign y = a", "assign y = (a)")
        from agent.context.experience import catalog_snapshot
        fixture = ROOT / "tests/fixtures/reviewed_experience"
        reviewed = catalog_snapshot((fixture / "design-lessons.json",
                                     fixture / "error-lessons.json"))
        # This test isolates unpromoted run history from unrelated admitted
        # guidance added to the mutable project catalog by later experiments.
        with patch("agent.solver.runtime.catalog_snapshot", return_value=reviewed):
            result, _, model, calls, trace = self.run_solve(
                [GOOD, alternate], [ToolResult("failed", "syntax error", True),
                                   ToolResult("passed", "checked")])
        marker = "Bounded stage guidance:\n"
        self.assertNotIn(marker, model.contexts[0][-1]["content"])
        repair_prompt = model.contexts[1][-1]["content"]
        self.assertIn("syntax error", repair_prompt)
        self.assertNotIn(marker, repair_prompt)
        self.assertTrue(any(row.get("ids") == [] for row in trace))
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["stop_reason"], "checks_passed")

    def test_verified_focused_repair_extracts_only_run_local_candidate_experience(self):
        alternate = GOOD.replace("assign y = a", "assign y = (a)")
        result, output, _, _, _ = self.run_solve(
            [GOOD, alternate],
            [ToolResult("failed", "ERROR: [VRFC 10-4982] syntax error", True),
             ToolResult("passed", "checked")])
        extracted = json.loads(
            (output.root / "runs/test/experience/candidates.json").read_text())
        self.assertEqual(result["experience_extraction"]["status"], "extracted")
        self.assertEqual(extracted["candidates"][0]["trust_state"], "candidate")
        self.assertIn("[VRFC 10-4982]", extracted["candidates"][0]["claim"])
        self.assertNotEqual(extracted["candidates"][0]["trust_state"], "promoted")

    def test_verified_first_candidate_extracts_run_local_design_experience(self):
        result, output, _, _, _ = self.run_solve(
            [GOOD], [ToolResult("passed", "checked")])
        extracted = json.loads(
            (output.root / "runs/test/experience/candidates.json").read_text())
        design = [item for item in extracted["candidates"]
                  if item["kind"] == "design_pattern"]
        self.assertEqual(result["experience_extraction"]["status"], "extracted")
        self.assertEqual(len(design), 1)
        self.assertEqual(design[0]["trust_state"], "candidate")
        self.assertEqual(design[0]["evidence"]["source_hashes"],
                         ["sha256:" + hashlib.sha256(GOOD.encode()).hexdigest()])
        self.assertIn("synthesize", design[0]["evidence"]["verification_scope"])

    def test_timeout_is_not_misclassified_as_candidate_repair(self):
        result, _, model, calls, _ = self.run_solve(
            [GOOD], [ToolResult("failed", "wall clock timeout", True)])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["stop_reason"], "verification_failed")

    def test_repeated_bad_candidate_stops(self):
        result, output, model, calls, _ = self.run_solve([BAD, BAD, BAD], [])
        self.assertEqual(result["stop_reason"], "repeated_candidate")
        self.assertEqual(output.read("solution.v"), "")
        self.assertFalse(calls)
        archive_result = json.loads((output.root / "runs/test/result.json").read_text())
        self.assertEqual(len(archive_result["attempts"]), 1)

    def test_unchanged_full_source_is_a_duplicate_but_patch_is_rejected(self):
        for reply, reason in ((BAD, "repeated_candidate"), (PATCH_BAD_TO_GOOD, "round_limit")):
            with self.subTest(reply=reply):
                result, output, model, calls, trace = self.run_solve(
                    [BAD, reply], [], allow_unverified=True, limits=Limits(rounds=2))
                self.assertEqual(result["stop_reason"], reason)
                self.assertFalse(calls)
                self.assertEqual(output.read("solution.v"), BAD)
                self.assertEqual(len(model.contexts), 2)


    def test_duplicate_repair_uses_remaining_round_without_rechecking_duplicate(self):
        for enabled in (False, True):
            with self.subTest(skills_enabled=enabled):
                result, output, model, calls, trace = self.run_solve(
                    [BAD, BAD, GOOD], [ToolResult("passed", "checked")],
                    skills_enabled=enabled)
                self.assertEqual(result["stop_reason"], "checks_passed")
                self.assertEqual(output.read("solution.v"), GOOD)
                self.assertEqual(calls, [GOOD])
                self.assertEqual(len(model.contexts), 3)
                self.assertIn("identical to Current source", str(model.contexts[2]))
                self.assertIn("Current check", str(model.contexts[2]))
                self.assertIn("no code modification was made", str(model.contexts[2]))
                self.assertIn("Required module TopModule is missing", str(model.contexts[2]))
                duplicates = [row for row in trace if row["tool"] == "candidate_duplicate"]
                self.assertEqual(len(duplicates), 1)
                self.assertTrue(duplicates[0]["retry"])
                self.assertEqual(duplicates[0]["parent_attempt_id"], "attempt_001")
                self.assertEqual(duplicates[0]["repeated_attempt_id"], "attempt_001")
                self.assertTrue(duplicates[0]["observation_ref"])
                archive_result = json.loads((output.root / "runs/test/result.json").read_text())
                self.assertEqual(len(archive_result["attempts"]), 2)
                self.assertEqual(archive_result["attempts"][1]["parent_attempt_id"], "attempt_001")

    def test_duplicate_repair_preserves_crlf_source_and_publication_identity(self):
        bad = ("module TopModule(input a, output reg y);\r\n"
               "always @(*) begin\r\ny = a;\r\nendmodule\n")
        good = bad.replace("endmodule\n", "end\r\nendmodule\n")
        for enabled in (False, True):
            with self.subTest(skills_enabled=enabled):
                result, output, model, calls, _ = self.run_solve(
                    [bad, bad, good], [ToolResult("passed", "checked")],
                    skills_enabled=enabled,
                    source_checker=lambda path, **kwargs: (
                        source_error(path.read_bytes().decode("utf-8"))
                        if path.read_bytes().decode("utf-8") == bad else ToolResult("passed", "checked")))
                self.assertEqual(result["stop_reason"], "checks_passed")
                self.assertEqual(len(calls), 1)
                self.assertEqual(output.read("solution.v"), good)
                assert_numbered_source(self, model.contexts[2][-1]["content"], bad)
                self.assertIn("identical to Current source", model.contexts[2][-1]["content"])
                self.assertIn("expected 'end'", model.contexts[2][-1]["content"])
                archive = RunArtifacts.open(output.root / "runs", "test")
                observation = json.loads((archive.path /
                    "attempts/attempt_001/observations/static.json").read_text(encoding="utf-8"))
                digest = hashlib.sha256(bad.encode("utf-8")).hexdigest()
                self.assertEqual(observation["candidate_hash"], "sha256:" + digest)
                structure = next(gate for gate in observation["gates"]
                                 if gate["name"] == "slang")
                self.assertEqual(structure["evidence"]["source_sha256"], digest)
                output.write("solution.v", "")
                runtime = Runtime(SequenceModel([]), self.fail, Limits(), skills_enabled=enabled)
                record = runtime.recover_publication(archive=archive, output=output)
                self.assertEqual(output.read("solution.v"), good)
                self.assertEqual(record["selected_candidate_hash"],
                                 "sha256:" + hashlib.sha256(good.encode("utf-8")).hexdigest())

    def test_second_duplicate_stops_even_with_rounds_remaining(self):
        result, _, model, calls, _ = self.run_solve(
            [BAD, BAD, BAD], [], limits=Limits(rounds=4))
        self.assertEqual(result["stop_reason"], "repeated_candidate")
        self.assertEqual(len(model.contexts), 3)
        self.assertFalse(calls)

    def test_repeated_older_candidate_keeps_latest_failed_parent(self):
        other_bad = BAD.replace("Wrong", "WrongAgain")
        result, output, model, calls, _ = self.run_solve(
            [BAD, other_bad, BAD, GOOD], [ToolResult("passed", "checked")],
            limits=Limits(rounds=4))
        self.assertEqual(result["stop_reason"], "checks_passed")
        self.assertEqual(calls, [GOOD])
        self.assertIn("WrongAgain", str(model.contexts[3]))
        self.assertIn("matches an earlier rejected version", str(model.contexts[3]))
        self.assertIn("Use Current source as the repair base", str(model.contexts[3]))
        self.assertNotIn("identical to Current source", str(model.contexts[3]))
        archive_result = json.loads((output.root / "runs/test/result.json").read_text())
        self.assertEqual(len(archive_result["attempts"]), 3)
        self.assertEqual(archive_result["attempts"][2]["parent_attempt_id"], "attempt_002")

    def test_unchanged_patch_can_recover_with_remaining_round(self):
        unchanged_patch = ("```diff\n--- previous.sv\n+++ revised.sv\n"
                           "@@ -1 +1 @@\n-" + BAD.splitlines()[0]
                           + "\n+" + BAD.splitlines()[0] + "\n```")
        result, output, model, calls, _ = self.run_solve(
            [BAD, unchanged_patch, GOOD], [ToolResult("passed", "checked")])
        self.assertEqual(result["stop_reason"], "checks_passed")
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertEqual(calls, [GOOD])
        self.assertIn("Return the complete corrected RTL", str(model.contexts[2]))

    def test_format_error_after_duplicate_does_not_reuse_stale_repeat_feedback(self):
        result, output, model, calls, _ = self.run_solve(
            [BAD, BAD, "No corrected RTL", GOOD], [ToolResult("passed", "checked")],
            limits=Limits(rounds=4))
        self.assertEqual(result["stop_reason"], "checks_passed")
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertEqual(calls, [GOOD])
        self.assertIn("identical to Current source", str(model.contexts[2]))
        self.assertNotIn("identical to Current source", str(model.contexts[3]))
        self.assertIn("No corrected RTL", str(model.contexts[3]))
        self.assertIn(BAD, model.contexts[3][-1]["content"])

    def test_known_failed_rtl_not_published_in_strict_mode(self):
        result, output, _, _, _ = self.run_solve(
            [GOOD], [ToolResult("failed", "syntax error", True)], limits=Limits(rounds=1))
        self.assertEqual(output.read("solution.v"), "")
        self.assertIsNone(result["selected_attempt"])

    def test_claimed_pass_without_structured_evidence_is_not_selected(self):
        result, output, _, _, _ = self.run_solve(
            [GOOD], [ToolResult("passed", "unsupported success claim",
                                evidence={"report": {}})], limits=Limits(rounds=1))
        self.assertEqual(output.read("solution.v"), "")
        self.assertIsNone(result["selected_attempt"])
        self.assertEqual(result["verification"], "unknown")

    def test_nonretryable_rejection_is_not_published(self):
        result, output, model, calls, _ = self.run_solve(
            [GOOD], [ToolResult("failed", "Candidate rejected; repair is not allowed", False)])
        self.assertEqual(output.read("solution.v"), "")
        self.assertIsNone(result["selected_attempt"])
        self.assertEqual(result["stop_reason"], "verification_failed")
        self.assertEqual(result["verification"], "failed")
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(len(calls), 1)

    def test_verifier_evidence_conflict_cannot_publish_or_drive_repair(self):
        original = RunArtifacts.add_vivado_result
        cases = (
            ("failure_without_inputs", "failed", lambda r: r.update(inputs=[])),
            ("pass_with_timeout", "passed", lambda r: r["stages"][-1].update(timed_out=True)),
            ("pass_with_exit_error", "passed", lambda r: r["stages"][-1].update(returncode=1)),
            ("pass_with_cleanup_error", "passed",
             lambda r: r["stages"][-1].update(cleanup_error="synthetic cleanup failure")),
        )
        for enabled in (True, False):
            for label, status, mutate in cases:
                with self.subTest(case=label, skills_enabled=enabled):
                    def corrupt_report(archive, number, report):
                        mutate(report)
                        return original(archive, number, report)

                    with patch.object(RunArtifacts, "add_vivado_result", corrupt_report):
                        result, output, model, calls, _ = self.run_solve(
                            [GOOD], [ToolResult(status, "synthetic result", True)],
                            skills_enabled=enabled)
                    self.assertEqual(result["stop_reason"], "verification_unknown")
                    self.assertEqual(result["verification"], "unknown")
                    self.assertEqual(output.read("solution.v"), "")
                    self.assertEqual(len(model.contexts), 1)
                    self.assertEqual(len(calls), 1)
                    archive = Path(result["archive"])
                    summary = json.loads((archive / "result.json").read_text(encoding="utf-8"))
                    attempt = summary["attempts"][0]
                    observation = json.loads((archive / attempt["verification_observation"]["path"]
                                              ).read_text(encoding="utf-8"))
                    self.assertFalse(observation["cause"]["actionable"])
                    self.assertFalse(observation["scope"]["established"])
                    experience = json.loads((archive / "experience/candidates.json").read_text(
                        encoding="utf-8"))
                    self.assertEqual(experience["candidates"], [])

    def test_truncated_completion_never_sent_to_tools(self):
        result, output, _, calls, _ = self.run_solve(
            [Completion(GOOD, "test-model", "length")], [], limits=Limits(rounds=1))
        self.assertEqual(result["stop_reason"], "round_limit")
        self.assertFalse(calls)
        self.assertEqual(output.read("solution.v"), "")
        archive = Path(result["archive"])
        history = json.loads((archive / result["history_record"]).read_text(encoding="utf-8"))
        row, = history["rounds"]
        self.assertIsNone(row["candidate"])
        call = json.loads((archive / row["call_ref"]).read_text(encoding="utf-8"))
        self.assertEqual(call["response"]["content"], GOOD)
        self.assertEqual(call["response"]["finish_reason"], "length")

    def test_model_failure_is_traced_and_not_retried(self):
        result, output, model, _, trace = self.run_solve([ModelError("Model HTTP 401")], [])
        self.assertEqual(result["stop_reason"], "model_error")
        self.assertEqual(len(model.contexts), 1)
        self.assertTrue(any(row.get("rc") == 1 for row in trace))

    def test_failed_model_wait_is_measured_separately_from_total_solve(self):
        clock = [100.0]
        def fail(model, messages, **kwargs):
            model.contexts.append(messages)
            clock[0] += 12.5
            raise ModelError("Model connection failed or timed out")
        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch.object(SequenceModel, "complete", fail):
            result, _, _, calls, trace = self.run_solve([], [])
        started = next(row for row in trace if row["tool"] == "llm" and row["event"] == "started")
        failed = next(row for row in trace if row["tool"] == "llm" and row.get("rc") == 1)
        self.assertEqual(failed["elapsed_s"], 12.5)
        self.assertEqual(failed["timeout_s"], started["timeout_s"])
        self.assertGreater(failed["timeout_s"], 12.5)
        self.assertEqual(result["stop_reason"], "model_error")
        self.assertEqual(calls, [])

    def test_verification_duration_is_retained_for_pass_and_failure(self):
        for status in ("passed", "failed"):
            with self.subTest(status=status):
                _, _, _, _, trace = self.run_solve(
                    [GOOD], [ToolResult(status, "checked", False)])
                row = next(row for row in trace if row["tool"] == "verify_candidate"
                           and row["event"] == "result")
                self.assertGreaterEqual(row["elapsed_s"], 0)
                self.assertEqual(row["status"], status)

    def test_estimated_context_limit_stops_before_model_call(self):
        result, output, model, calls, trace = self.run_solve(
            [GOOD], [], limits=Limits(context_tokens=1_000))
        self.assertEqual(result["stop_reason"], "context_limit")
        self.assertEqual(model.contexts, [])
        self.assertEqual(calls, [])
        self.assertEqual(output.read("solution.v"), "")
        rejected = next(row for row in trace
                        if row.get("tool") == "llm_context")
        self.assertTrue(rejected["context_manifest"]["over_token_budget"])
        self.assertFalse(rejected["context_manifest"]["over_char_budget"])
        self.assertFalse(any(row.get("tool") == "skill_projection" for row in trace))

    def test_invalid_configuration_rejected(self):
        for kwargs in ({"rounds": 0}, {"rounds": 5}, {"deadline_s": 4},
                       {"max_tokens": 0}, {"context_tokens": 999},
                       {"guidance_chars": 0},
                       {"guidance_chars": 60_001}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Limits(**kwargs)

    def test_malformed_problem_is_agent_context_error_not_budget_exhaustion(self):
        from agent.solver.stages import decompose_problem

        def malformed(prompt, interface):
            problem = decompose_problem(prompt, interface)
            problem["ports"] = None
            return problem

        with patch("agent.solver.runtime.decompose_problem", side_effect=malformed):
            result, output, model, calls, trace = self.run_solve([], [])
        self.assertEqual(result["stop_reason"], "context_contract_error")
        self.assertFalse(model.contexts)
        self.assertFalse(calls)
        self.assertEqual(output.read("solution.v"), "")
        failure = result["failure"]
        event = next(row for row in trace if row["seq"] == failure["event_seq"])
        self.assertEqual(event["tool"], "llm_context")
        self.assertEqual(event["event"], "failed")
        self.assertEqual(event["owner"], "agent")
        self.assertEqual(event["phase"], "context_assembly")
        self.assertEqual(event["stage"], "candidate_generation")
        self.assertEqual(event["error"], "problem definition has malformed model-facing fields")
        self.assertIsNone(failure["parent_attempt_id"])
        archive = Path(result["archive"])
        for name in ("state/solve-state.json", "final/selection-record.json"):
            self.assertEqual(json.loads((archive / name).read_text(encoding="utf-8"))["failure"],
                             failure)

    def test_repair_context_error_retains_parent_and_sanitized_diagnostic(self):
        from agent.context.prompts import build_messages
        secret = "synthetic-context-secret"

        def fail_repair(*args, **kwargs):
            if kwargs.get("repair_response"):
                raise ValueError("invalid reference api_key=" + secret + " " + "x" * 3000)
            return build_messages(*args, **kwargs)

        with patch("agent.solver.runtime.build_messages", side_effect=fail_repair):
            result, output, model, calls, trace = self.run_solve([BAD], [])
        self.assertEqual(result["stop_reason"], "context_contract_error")
        self.assertEqual(len(model.contexts), 1)
        self.assertFalse(calls)
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(result["failure"]["parent_attempt_id"], "attempt_001")
        self.assertEqual(result["failure"]["stage"], "candidate_repair")
        self.assertEqual(result["failure"]["round"], 2)
        projections = [row for row in trace if row.get("tool") == "skill_projection"]
        self.assertEqual([row["stage"] for row in projections], ["candidate_generation"])
        archive = Path(result["archive"])
        observation = json.loads((archive / result["failure"]["observation_ref"]).read_text(
            encoding="utf-8"))
        self.assertEqual(observation["status"], "failed")
        event = next(row for row in trace if row["seq"] == result["failure"]["event_seq"])
        self.assertIn("[redacted]", event["error"])
        self.assertLessEqual(len(event["error"].encode()), 2048)
        self.assertNotIn(secret, json.dumps(trace))
        self.assertNotIn("error", result["failure"])

    def test_verification_failure_survives_later_model_error(self):
        result, _, _, calls, _ = self.run_solve(
            [GOOD, ModelError("mock request failure")], [ToolResult("failed", "syntax error", True)])
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["stop_reason"], "model_error")
        self.assertEqual(result["verification"], "failed")

    def test_history_keeps_tool_failure_invalid_repair_and_later_api_error_separate(self):
        invalid = ("```diff\n--- previous.sv\n+++ revised.sv\n"
                   "@@ -1 +1 @@\n-module Missing(); endmodule\n"
                   "+module TopModule(); endmodule\n```")
        original = RunArtifacts.add_vivado_result

        def compile_failure(archive, number, report):
            report["stages"] = report["stages"][:2]
            report["stages"][-1].update(success=False, returncode=1)
            return original(archive, number, report)

        for enabled in (True, False):
            with self.subTest(skills_enabled=enabled), \
                    patch.object(RunArtifacts, "add_vivado_result", compile_failure):
                result, output, model, calls, trace = self.run_solve(
                    [GOOD, invalid, ModelError("HTTP 429 Bearer synthetic-key")],
                    [ToolResult("failed", "ERROR: [VRFC 10-9336] duplicate declaration", True)],
                    skills_enabled=enabled)
                archive = Path(result["archive"])
                history = json.loads((archive / result["history_record"]).read_text(encoding="utf-8"))
                self.assertEqual(result["stop_reason"], "model_error")
                self.assertEqual(result["verification"], "failed")
                self.assertEqual(history["solve_stop_reason"], "model_error")
                self.assertEqual(len(model.contexts), 3)
                self.assertEqual(len(calls), 1)
                self.assertEqual(output.read("solution.v"), "")
                first, second, third = history["rounds"]
                candidate = first["candidate"]
                self.assertEqual(candidate["attempt_id"], "attempt_001")
                self.assertEqual((archive / candidate["inputs"][0]["path"]).read_text(
                    encoding="utf-8"), GOOD)
                observation = json.loads((archive / candidate["verification_observation"]["path"]
                                          ).read_text(encoding="utf-8"))
                self.assertEqual(observation["cause"]["owner"], "candidate")
                self.assertEqual(observation["stages"][-1]["name"], "compile")
                self.assertIn("VRFC 10-9336", observation["diagnostic"]["summary"])
                files = json.loads((archive / candidate["verification"]["files"]).read_text(
                    encoding="utf-8"))
                self.assertTrue(all((archive / item["path"]).is_file() for item in files))
                self.assertIsNone(second["candidate"])
                self.assertEqual(second["parent_attempt_id"], "attempt_001")
                response = json.loads((archive / second["call_ref"]).read_text(encoding="utf-8"))
                self.assertEqual(response["response"]["content"], invalid)
                rejection = next(e for e in second["events"] if e["tool"] == "extract_rtl")
                self.assertIn("Return the complete corrected RTL", rejection["rejection"])
                self.assertIsNone(third["candidate"])
                self.assertIsNone(third["call_ref"])
                self.assertEqual(third["parent_attempt_id"], "attempt_001")
                failure = next(e for e in third["events"] if e.get("rc") == 1)
                self.assertIn("HTTP 429", failure["excerpt"])
                self.assertNotIn("synthetic-key", json.dumps(history))
                self.assertTrue(all(e["seq"] in {t["seq"] for t in trace}
                                    for row in history["rounds"] for e in row["events"]))

    def test_extraction_exception_keeps_published_solution(self):
        with patch("agent.solver.runtime.extract_experience", side_effect=RuntimeError("mock extraction failure")):
            result, output, _, _, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertEqual(result["stop_reason"], "checks_passed")
        self.assertEqual(result["experience_extraction"]["status"], "failed")
        record = json.loads((Path(result["archive"]) / "experience/candidates.json").read_text(encoding="utf-8"))
        self.assertEqual(record["failure"]["exception_type"], "RuntimeError")
        self.assertEqual(record["candidates"], [])

    def test_entry_collects_extracted_candidate_into_review_catalog(self):
        result, output, _, _, _ = self.run_solve(
            [GOOD], [ToolResult("passed", "checked")], through_entry=True)

        catalog = json.loads(
            (output.root / "experience-review/candidates.json").read_text())
        self.assertEqual(len(catalog["candidates"]), 1)
        self.assertEqual(catalog["candidates"][0]["kind"], "design_pattern")
        self.assertEqual(
            result["experience_candidate_collection"]["status"], "updated")

    def test_review_collection_failure_keeps_published_solution(self):
        with patch("agent.main.collect_run_candidates", side_effect=OSError("review blocked")):
            result, output, _, _, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)

        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertEqual(
            result["experience_candidate_collection"]["status"], "blocked")
        self.assertEqual(
            result["experience_candidate_collection"]["error"], "OSError")

    def test_extraction_archive_failure_keeps_published_solution(self):
        write_record = RunArtifacts.write_record

        def fail_extraction_write(archive, name, value):
            if name == "experience/candidates.json":
                raise OSError("mock archive write failure")
            return write_record(archive, name, value)

        with patch.object(RunArtifacts, "write_record", fail_extraction_write):
            result, output, _, _, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertEqual(result["stop_reason"], "post_publication_error")
        self.assertTrue(result["publication_preserved"])
        self.assertEqual(result["failure"]["last_recorded_phase"], "experience_extraction")
        self.assertEqual(result["failure"]["last_attempt_id"], "attempt_001")
        archive = Path(result["archive"])
        history = json.loads((archive / result["history_record"]).read_text(encoding="utf-8"))
        self.assertEqual(history["completion"], "interrupted")
        self.assertTrue((archive / history["selection_ref"]).is_file())
        error = next(e for e in history["unscoped_events"] if e["event"] == "error")
        self.assertEqual(error["error"], "mock archive write failure")
        self.assertTrue(error["stack"])
        self.assertTrue(all(set(frame) == {"file", "line", "function"} for frame in error["stack"]))

    def test_interrupted_verification_retains_diagnostic_without_promoting_or_publishing(self):
        secret = "synthetic-entry-key"
        message = "verification contract broke Bearer other-secret " + secret + " " + "雪" * 3000
        with patch.dict(os.environ, {"LLM_API_KEY": secret}), \
                patch("agent.solver.runtime.verification_observation", side_effect=ValueError(message)):
            result, output, model, calls, trace = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(result["stop_reason"], "error")
        self.assertEqual(result["exception_type"], "ValueError")
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(len(calls), 1)
        archive = Path(result["archive"])
        history = json.loads((archive / result["history_record"]).read_text(encoding="utf-8"))
        self.assertIsNone(history["selection_ref"])
        self.assertEqual(history["completion"], "interrupted")
        self.assertEqual(result["failure"]["last_recorded_phase"], "vivado_verification")
        event = next(e for e in trace if e["seq"] == result["failure"]["event_seq"])
        self.assertIn("verification contract broke", event["error"])
        self.assertIn("[redacted]", event["error"])
        self.assertLessEqual(len(event["error"].encode()), 2048)
        for data in (result, trace, history):
            self.assertNotIn(secret, json.dumps(data))
            self.assertNotIn("other-secret", json.dumps(data))
        row, = history["rounds"]
        self.assertTrue(any(e["tool"] == "verify_candidate" and e["event"] == "started"
                            for e in row["events"]))
        candidate = row["candidate"]
        self.assertIsNone(candidate["verification_observation"])
        self.assertTrue((archive / candidate["verification"]["path"]).is_file())
        self.assertEqual((archive / candidate["inputs"][0]["path"]).read_text(encoding="utf-8"), GOOD)
        self.assertFalse((archive / "experience/candidates.json").exists())

    def test_interruption_record_failure_cannot_replace_primary_error(self):
        emit = Events.emit

        for break_event in (False, True):
            with self.subTest(break_event=break_event):
                def emit_or_fail(events, tool, event, **fields):
                    if break_event and event == "error":
                        raise OSError("synthetic trace write failure")
                    return emit(events, tool, event, **fields)

                with patch("agent.solver.runtime.verification_observation",
                           side_effect=ValueError("primary verification contract failure")), \
                        patch.object(RunArtifacts, "record_solve_history",
                                     side_effect=OSError("secondary history write failure")), \
                        patch.object(Events, "emit", emit_or_fail):
                    result, output, model, calls, _ = self.run_solve(
                        [GOOD], [ToolResult("passed", "checked")], through_entry=True)
                self.assertEqual(result["stop_reason"], "error")
                self.assertEqual(result["exception_type"], "ValueError")
                self.assertEqual(result["failure"]["history_error_type"], "OSError")
                if break_event:
                    self.assertEqual(result["failure"]["event_error_type"], "OSError")
                self.assertIsNone(result["history_record"])
                self.assertEqual(output.read("solution.v"), "")
                self.assertEqual(len(model.contexts), 1)

    def test_late_error_preserves_completed_history_and_published_code(self):
        write = Workspace.write
        saved = []

        def fail_first_result(output, name, text):
            if name == "solve-result.json" and not saved:
                history = next((output.root / "runs").glob("*/final/solve-history.json"))
                saved.append((history, history.read_bytes()))
                raise OSError("synthetic final result write failure")
            return write(output, name, text)

        with patch.object(Workspace, "write", fail_first_result):
            result, output, model, calls, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(result["stop_reason"], "post_publication_error")
        self.assertTrue(result["publication_preserved"])
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertEqual(saved[0][0].read_bytes(), saved[0][1])
        self.assertEqual(result["history_record"], "final/interrupted-history.json")
        partial = json.loads((Path(result["archive"]) / result["history_record"]).read_text(
            encoding="utf-8"))
        self.assertEqual(partial["solve_stop_reason"], "post_publication_error")

    def test_cancelled_extraction_reaches_entry_cancellation_handler(self):
        from agent.main import Cancelled
        with patch("agent.solver.runtime.extract_experience", side_effect=Cancelled()):
            result, output, _, _, trace = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(result["stop_reason"], "cancelled")
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["publication_preserved"])
        self.assertEqual(trace[-1]["event"], "cancelled")

    def test_cancel_after_atomic_output_preserves_committed_solution(self):
        from agent.main import Cancelled
        write = Workspace.write
        interrupted = False

        def interrupt_after_solution(workspace, name, content):
            nonlocal interrupted
            path = write(workspace, name, content)
            if name == "solution.v" and content == GOOD and not interrupted:
                interrupted = True
                raise Cancelled()
            return path

        with patch.object(Workspace, "write", interrupt_after_solution):
            result, output, _, _, trace = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(result["stop_reason"], "cancelled")
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["publication_preserved"])
        self.assertFalse(result["publication_recovered"])
        self.assertTrue(any((output.root / "runs").glob("*/final/selection-record.json")))
        self.assertEqual(trace[-1]["event"], "cancelled")
        history = json.loads((Path(result["archive"]) / result["history_record"]).read_text(
            encoding="utf-8"))
        self.assertEqual(history["solve_stop_reason"], "cancelled")
        self.assertEqual(history["completion"], "interrupted")
        self.assertEqual(history["unscoped_events"][-1]["event"], "cancelled")

    def test_cancelled_repair_recovers_parent_only_when_best_effort_is_enabled(self):
        from agent.main import Cancelled
        for allowed in (True, False):
            with self.subTest(allow_unverified=allowed):
                result, output, model, calls, trace = self.run_solve(
                    [GOOD, Cancelled()], [ToolResult("failed", "RTL rejected", True)],
                    allow_unverified=allowed, through_entry=True)
                self.assertEqual(result["stop_reason"], "cancelled")
                self.assertEqual(output.read("solution.v"), GOOD if allowed else "")
                self.assertEqual(result["publication_recovered"], allowed)
                self.assertEqual(result["unverified_publication"], allowed)
                self.assertEqual(len(model.contexts), 2)
                self.assertEqual(calls, [GOOD])
                self.assertEqual(trace[-1]["event"], "cancelled")
                if allowed:
                    record = json.loads((Path(result["archive"]) / "final/selection-record.json").read_text())
                    self.assertTrue(record["selection"]["known_candidate_failure"])
                    self.assertFalse(record["selection"]["required_plan_complete"])

    def test_repair_budget_exhaustion_submits_existing_candidate_without_another_call(self):
        result, output, model, calls, _ = self.run_solve(
            [GOOD], [ToolResult("failed", "RTL rejected", True)],
            limits=Limits(deadline_s=35, repair_verification_reserve_s=30),
            allow_unverified=True)
        self.assertEqual(result["stop_reason"], "repair_budget_exhausted")
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["unverified_publication"])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [GOOD])

    def test_tool_cancellation_recovers_without_inventing_a_verification_result(self):
        from agent.main import Cancelled
        result, output, model, calls, _ = self.run_solve(
            [GOOD], [Cancelled()], allow_unverified=True, through_entry=True)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["publication_recovered"])
        self.assertTrue(result["unverified_publication"])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [GOOD])
        record = json.loads((Path(result["archive"]) / "final/selection.json").read_text())
        self.assertEqual(record["verification_outcome"], "not_run")

    def test_cancel_before_static_observation_retains_unchecked_complete_source(self):
        from agent.main import Cancelled
        with patch("agent.solver.runtime.review_text", side_effect=Cancelled()):
            result, output, model, calls, _ = self.run_solve(
                [GOOD], [], allow_unverified=True, through_entry=True)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["unverified_publication"])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [])
        record = json.loads((Path(result["archive"]) / "final/selection.json").read_text())
        self.assertEqual(record["static_status"], "not_run")

    def test_cancel_after_retained_pass_recovers_verified_candidate_in_strict_mode(self):
        from agent.main import Cancelled
        save = RunArtifacts.add_verification_observation
        interrupted = False

        def save_then_cancel(archive, number, observation):
            nonlocal interrupted
            path = save(archive, number, observation)
            if not interrupted:
                interrupted = True
                raise Cancelled()
            return path

        with patch.object(RunArtifacts, "add_verification_observation", save_then_cancel):
            result, output, model, calls, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["publication_recovered"])
        self.assertFalse(result["unverified_publication"])
        record = json.loads((Path(result["archive"]) / "final/selection-record.json").read_text())
        self.assertTrue(record["selection"]["required_plan_complete"])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [GOOD])

    def test_cancel_after_unproven_pass_does_not_bypass_strict_mode(self):
        from agent.main import Cancelled
        save = RunArtifacts.add_verification_observation

        def save_then_cancel(archive, number, observation):
            save(archive, number, observation)
            raise Cancelled()

        with patch.object(RunArtifacts, "add_verification_observation", save_then_cancel):
            result, output, model, calls, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "unsupported claim", evidence={"report": {}})],
                through_entry=True)
        self.assertEqual(output.read("solution.v"), "")
        self.assertFalse(result["publication_recovered"])
        self.assertFalse(result["unverified_publication"])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [GOOD])

    def test_software_exception_still_fails_without_cancellation_recovery(self):
        with patch("agent.solver.runtime.verification_observation", side_effect=ValueError("contract failure")), \
                patch.object(Runtime, "recover_publication") as recover:
            result, output, _, _, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], allow_unverified=True, through_entry=True)
        self.assertEqual(result["stop_reason"], "error")
        self.assertEqual(output.read("solution.v"), "")
        recover.assert_not_called()

    def test_cancel_during_final_copy_resumes_the_same_verified_candidate(self):
        from agent.main import Cancelled
        from agent.run import artifacts
        copy = artifacts.shutil.copy2
        interrupted = False

        def partial_final_copy(source, destination):
            nonlocal interrupted
            if "final" in Path(destination).parts and not interrupted:
                interrupted = True
                Path(destination).write_text("partial", encoding="utf-8")
                raise Cancelled()
            return copy(source, destination)

        with patch.object(artifacts.shutil, "copy2", partial_final_copy):
            result, output, model, calls, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["publication_recovered"])
        self.assertFalse(result["unverified_publication"])
        final = Path(result["archive"]) / "final/rtl/0_candidate.sv"
        self.assertEqual(final.read_text(encoding="utf-8"), GOOD)
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [GOOD])

    def test_cancel_before_final_directory_creation_keeps_selection_ownership(self):
        from agent.main import Cancelled
        mkdir = Path.mkdir
        interrupted = False

        def cancel_before_final_directory(path, *args, **kwargs):
            nonlocal interrupted
            if path.name == "final" and not interrupted:
                interrupted = True
                raise Cancelled()
            return mkdir(path, *args, **kwargs)

        with patch.object(Path, "mkdir", cancel_before_final_directory):
            result, output, _, calls, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["publication_recovered"])
        self.assertFalse(result["unverified_publication"])
        self.assertEqual(calls, [GOOD])

    def test_cancel_before_external_output_restores_prepared_publication(self):
        from agent.main import Cancelled
        write = Workspace.write
        interrupted = False

        def cancel_before_output(output, name, content):
            nonlocal interrupted
            if name == "solution.v" and content == GOOD and not interrupted:
                interrupted = True
                raise Cancelled()
            return write(output, name, content)

        with patch.object(Workspace, "write", cancel_before_output):
            result, output, _, calls, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["publication_recovered"])
        self.assertFalse(result["unverified_publication"])
        self.assertEqual(calls, [GOOD])

    def test_work_deadline_signal_during_output_restores_prepared_publication(self):
        write = Workspace.write
        clock = [0.0]
        interrupted = False
        handlers = {}
        cancellation_signal = getattr(signal, "SIGALRM", signal.SIGTERM)

        def register_handler(number, handler):
            handlers[number] = handler
            return signal.SIG_DFL

        def reach_deadline_before_output(output, name, content):
            nonlocal interrupted
            if name == "solution.v" and content == GOOD and not interrupted:
                interrupted = True
                clock[0] = 355.0
                handlers[cancellation_signal](cancellation_signal, None)
            return write(output, name, content)

        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch("agent.main.signal.signal", side_effect=register_handler), \
                patch("agent.main.signal.SIGALRM", cancellation_signal, create=True), \
                patch("agent.main.signal.ITIMER_REAL", getattr(signal, "ITIMER_REAL", 0), create=True), \
                patch("agent.main.signal.setitimer", create=True) as timer, \
                patch.object(Workspace, "write", reach_deadline_before_output):
            result, output, model, calls, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(result["stop_reason"], "cancelled")
        self.assertEqual(output.read("solution.v"), GOOD)
        self.assertTrue(result["publication_recovered"])
        self.assertFalse(result["unverified_publication"])
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(calls, [GOOD])
        self.assertEqual([call.args[1] for call in timer.call_args_list], [355.0, 5.0, 0])

    def test_second_cancellation_stops_recovery_and_preserves_only_committed_output(self):
        from agent.main import Cancelled
        write = Workspace.write
        for after_write in (True, False):
            with self.subTest(after_write=after_write):
                attempts = []

                def cancel_recovery(output, name, content):
                    if name == "solution.v" and content == GOOD:
                        attempts.append(name)
                        if after_write:
                            write(output, name, content)
                        raise Cancelled()
                    return write(output, name, content)

                with patch.object(Workspace, "write", cancel_recovery):
                    result, output, model, calls, _ = self.run_solve(
                        [GOOD, Cancelled()], [ToolResult("failed", "RTL rejected", True)],
                        allow_unverified=True, through_entry=True)
                self.assertEqual(output.read("solution.v"), GOOD if after_write else "")
                self.assertEqual(result["publication_preserved"], after_write)
                self.assertEqual(result["failure"]["publication_recovery_error"], "Cancelled")
                self.assertEqual(attempts, ["solution.v"])
                self.assertEqual(len(model.contexts), 2)
                self.assertEqual(calls, [GOOD])

    def test_cancel_recovery_rejects_changed_snapshot(self):
        from agent.main import Cancelled
        save = RunArtifacts.add_static_observation

        def save_then_tamper(archive, number, observation):
            save(archive, number, observation)
            archive.attempt_path(number).write_text("changed", encoding="utf-8")
            raise Cancelled()

        with patch.object(RunArtifacts, "add_static_observation", save_then_tamper):
            result, output, _, calls, _ = self.run_solve(
                [GOOD], [], allow_unverified=True, through_entry=True)
        self.assertEqual(output.read("solution.v"), "")
        self.assertFalse(result["publication_preserved"])
        self.assertEqual(result["failure"]["publication_recovery_error"], "ValueError")
        self.assertEqual(calls, [])

    def test_cancel_recovery_rejects_changed_publication_record(self):
        from agent.main import Cancelled
        write = Workspace.write

        def corrupt_record_before_output(output, name, content):
            if name == "solution.v" and content == GOOD:
                path = next((output.root / "runs").glob("*/final/selection-record.json"))
                record = json.loads(path.read_text())
                record["publication"]["output_hash"] = "sha256:" + "0" * 64
                path.write_text(json.dumps(record), encoding="utf-8")
                raise Cancelled()
            return write(output, name, content)

        with patch.object(Workspace, "write", corrupt_record_before_output):
            result, output, _, _, _ = self.run_solve(
                [GOOD], [ToolResult("passed", "checked")], through_entry=True)
        self.assertEqual(output.read("solution.v"), "")
        self.assertFalse(result["publication_preserved"])
        self.assertEqual(result["failure"]["publication_recovery_error"], "ValueError")

    def test_cancelled_model_call_keeps_started_turn_without_inventing_response(self):
        from agent.main import Cancelled
        result, output, model, calls, trace = self.run_solve([Cancelled()], [], through_entry=True)
        # SequenceModel deliberately propagates BaseException from complete.
        self.assertEqual(result["stop_reason"], "cancelled")
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(len(model.contexts), 1)
        self.assertFalse(calls)
        history = json.loads((Path(result["archive"]) / result["history_record"]).read_text(
            encoding="utf-8"))
        row, = history["rounds"]
        self.assertIsNone(row["candidate"])
        self.assertIsNone(row["call_ref"])
        self.assertTrue(any(e["tool"] == "llm" and e["event"] == "started" for e in row["events"]))

    def test_elapsed_entry_budget_blocks_new_model_calls(self):
        with patch("agent.solver.runtime.time.monotonic", return_value=356.0):
            result, output, model, calls, _ = self.run_solve([], [], hard_deadline=360.0)
        self.assertEqual(result["stop_reason"], "deadline")
        self.assertFalse(model.contexts)
        self.assertFalse(calls)
        state = json.loads((output.root / "runs/test/state/solve-state.json").read_text(encoding="utf-8"))
        self.assertEqual(state["time_budget"]["hard_deadline"], 360.0)
        self.assertEqual(state["time_budget"]["work_deadline"], 355.0)

    def test_entry_passes_deadline_from_before_startup(self):
        from agent.main import main
        from unittest.mock import Mock

        clock = [100.0]
        runtime = Mock()
        runtime.availability.return_value = ToolResult("passed", "mock")

        def build(limits):
            clock[0] += 8.0
            return runtime

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / "input", root / "out"
            source.mkdir()
            (source / "prompt.txt").write_text(PROMPT, encoding="utf-8")
            with patch("agent.main.time.monotonic", side_effect=lambda: clock[0]), \
                    patch("agent.main.config.limits_from_env", return_value=Limits(deadline_s=360)), \
                    patch("agent.main.bootstrap.build_runtime", side_effect=build), \
                    patch("agent.main.signal.setitimer", create=True) as timer, \
                    patch("agent.main.signal.SIGALRM", 14, create=True), \
                    patch("agent.main.signal.ITIMER_REAL", 0, create=True), \
                    patch("agent.main.signal.signal"):
                self.assertEqual(main(["--input", str(source), "--output", str(output)]), 0)
        self.assertEqual(runtime.solve.call_args.kwargs["hard_deadline"], 460.0)
        self.assertEqual(timer.call_args_list[0].args[1], 355.0)
        runtime.availability.assert_not_called()

    def test_entry_budget_includes_output_initialization(self):
        from agent.main import main
        from unittest.mock import Mock

        clock = [100.0]
        runtime = Mock()
        write = Workspace.write

        def slow_initial_write(workspace, name, content):
            if name == "solution.v" and content == "":
                clock[0] += 8.0
            return write(workspace, name, content)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / "input", root / "out"
            source.mkdir()
            (source / "prompt.txt").write_text(PROMPT, encoding="utf-8")
            with patch("agent.main.time.monotonic", side_effect=lambda: clock[0]), \
                    patch("agent.main.config.limits_from_env", return_value=Limits(deadline_s=360)), \
                    patch("agent.main.bootstrap.build_runtime", return_value=runtime), \
                    patch.object(Workspace, "write", slow_initial_write), \
                    patch("agent.main.signal.setitimer", create=True), \
                    patch("agent.main.signal.SIGALRM", 14, create=True), \
                    patch("agent.main.signal.ITIMER_REAL", 0, create=True), \
                    patch("agent.main.signal.signal"):
                self.assertEqual(main(["--input", str(source), "--output", str(output)]), 0)
        self.assertEqual(runtime.solve.call_args.kwargs["hard_deadline"], 460.0)

    def test_context_assembly_cannot_start_model_after_work_deadline(self):
        from agent.context.prompts import build_messages
        clock = [0.0]

        def slow_messages(*args, **kwargs):
            clock[0] = 356.0
            return build_messages(*args, **kwargs)

        with patch("agent.solver.runtime.time.monotonic", side_effect=lambda: clock[0]), \
                patch("agent.solver.runtime.build_messages", side_effect=slow_messages):
            result, _, model, calls, trace = self.run_solve([], [])
        self.assertEqual(result["stop_reason"], "deadline")
        self.assertFalse(model.contexts)
        self.assertFalse(calls)
        self.assertFalse(any(row.get("tool") == "skill_projection" for row in trace))

    def test_dut_only_latch_exception_requires_an_explicit_public_latch_contract(self):
        latch = ("module TopModule(input logic gate, input logic d, output logic q); "
                 "always_latch if (gate) q = d; endmodule\n")
        cases = (("Implement a transparent D latch. When gate is high q follows d; "
                  "otherwise q holds its value.",
                  "module TopModule(input logic gate, input logic d, output logic q);",
                  latch, True),
                 ("Implement an active-high transparent eight-bit latch with an active-low "
                  "asynchronous reset. Implement level-sensitive storage, not an "
                  "edge-triggered flip-flop.",
                  "module TopModule(input logic gate, input logic d, output logic q);",
                  latch, True),
                 ("Do not implement level-sensitive storage. " + PROMPT, INTERFACE, GOOD, False),
                 (PROMPT, INTERFACE, GOOD, False))
        for (prompt, interface, source, allowed), skills_enabled in (
                (case, enabled) for case in cases for enabled in (False, True)):
            with self.subTest(allowed=allowed, skills_enabled=skills_enabled, prompt=prompt), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                calls = []
                def verify(path, **kwargs):
                    calls.append(kwargs)
                    return ToolResult("unavailable", "Policy propagation probe complete")
                events = Events(root / "trace.jsonl")
                try:
                    Runtime(SequenceModel([source]), verify, Limits(),
                            skills_enabled=skills_enabled).solve(
                        prompt=prompt, interface=interface, output=Workspace(root), events=events,
                        archive=RunArtifacts(root / "runs", "policy", {"problem": prompt}))
                finally:
                    events.close()
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[0].keys(), calls[1].keys())
                if allowed:
                    self.assertIs(calls[0].get("allow_latches"), True)
                else:
                    self.assertNotIn("allow_latches", calls[0])



class EntryTests(unittest.TestCase):
    def test_input_error_before_archive_retains_reason_and_clears_stale_publication(self):
        from agent.main import main
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, output = root / "input", root / "output"
            source.mkdir()
            output.mkdir()
            (source / "prompt.txt").write_text("", encoding="utf-8")
            (output / "solution.v").write_text(GOOD, encoding="utf-8")
            with patch("agent.main.config.limits_from_env", return_value=Limits()), \
                    patch("agent.main.bootstrap.build_runtime") as build:
                self.assertEqual(main(["--input", str(source), "--output", str(output)]), 0)
            build.assert_not_called()
            result = json.loads((output / "solve-result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["stop_reason"], "error")
            self.assertIsNone(result["archive"])
            self.assertIsNone(result["history_record"])
            self.assertEqual((output / "solution.v").read_text(encoding="utf-8"), "")
            trace = [json.loads(line) for line in (output / "trace.jsonl").read_text(
                encoding="utf-8").splitlines()]
            error = next(e for e in trace if e["seq"] == result["failure"]["event_seq"])
            self.assertEqual(error["error"], "prompt.txt is empty")
            self.assertTrue(error["stack"])

    @unittest.skipIf(os.name == "nt", "POSIX SIGTERM contract")
    def test_sigterm_during_model_request_exits_with_trace(self):
        requested, release = threading.Event(), threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                requested.set()
                release.wait(5)

            def log_message(self, format: str, *args: object) -> None:
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as folder:
                root = Path(folder)
                (root / "task").mkdir()
                (root / "task/prompt.txt").write_text(PROMPT)
                # Same loopback rule as above: an inherited wildcard no_proxy does not stop
                # urllib from sending the child process' request through an ambient proxy.
                env = {**os.environ, "LLM_BACKEND": "openai", "MODEL_NAME": "test",
                       "no_proxy": "127.0.0.1,localhost", "NO_PROXY": "127.0.0.1,localhost",
                       "LLM_BASE_URL": f"http://127.0.0.1:{server.server_port}/v1",
                       "FODEX_EXPERIENCE_REVIEW_ROOT": str(root / "experience-review")}
                process = subprocess.Popen(["bash", str(ROOT / "run.sh"), "task", "out"], cwd=root, env=env)
                try:
                    self.assertTrue(requested.wait(8), "Model request did not start")
                    process.terminate()
                    self.assertEqual(process.wait(timeout=3), 0)
                    result = json.loads((root / "out/solve-result.json").read_text())
                    self.assertEqual(result["stop_reason"], "cancelled")
                    self.assertEqual((root / "out/solution.v").read_text(), "")
                    trace = [json.loads(line) for line in (root / "out/trace.jsonl").read_text().splitlines()]
                    self.assertEqual(trace[-1]["event"], "cancelled")
                finally:
                    if process.poll() is None:
                        process.kill()
                        process.wait()
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            thread.join()

    @unittest.skipUnless(os.name == "posix", "Shell/process-group execution is a POSIX contract")
    def test_mock_cli_from_different_directory_with_spaces_and_repeat(self):
        with tempfile.TemporaryDirectory(prefix="fodex test ") as folder:
            root = Path(folder)
            (root / "task").mkdir()
            (root / "task/prompt.txt").write_text(PROMPT)
            env = {**os.environ, "LLM_BACKEND": "mock",
                   "FODEX_EXPERIENCE_REVIEW_ROOT": str(root / "experience-review")}
            for _ in range(2):
                run = subprocess.run(["bash", str(ROOT / "run.sh"), "task", "out"],
                                     cwd=root, env=env, capture_output=True, timeout=10)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual((root / "out/solution.v").read_text(), "")
                result = json.loads((root / "out/solve-result.json").read_text())
                self.assertEqual(result["stop_reason"], "mock_contract_only")
            self.assertEqual(len(list((root / "out/runs").iterdir())), 2)
            self.assertEqual(len(list((root / "out").glob("trace-previous-*"))), 1)
            self.assertEqual(len(list((root / "out").glob("solve-result-previous-*"))), 1)

    @unittest.skipUnless(os.name == "posix", "Shell/process-group execution is a POSIX contract")
    def test_bad_configuration_clears_stale_solution(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "task").mkdir()
            (root / "out").mkdir()
            (root / "task/prompt.txt").write_text(PROMPT)
            (root / "out/solution.v").write_text(GOOD)
            run = subprocess.run(["bash", str(ROOT / "run.sh"), "task", "out"], cwd=root,
                                 env={**os.environ, "AGENT_MAX_ROUNDS": "not-a-number",
                                      "FODEX_EXPERIENCE_REVIEW_ROOT": str(
                                          root / "experience-review")}, timeout=10)
            self.assertEqual(run.returncode, 0)
            self.assertEqual((root / "out/solution.v").read_text(), "")


if __name__ == "__main__":
    unittest.main()
