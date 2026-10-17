"""Offline contracts for generated, frozen self-test benches.

These checks validate response shape, provenance, ordering, and immutability.
They do not establish that a model-proposed testbench has a correct semantic
oracle or complete requirement coverage.
"""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from agent.models.base import Completion
from agent.verification.base import ToolResult
from agent.tools.types import Status
from agent.run.workspace import Workspace
from agent.run.artifacts import RunArtifacts
from agent.run.events import Events
from agent.solver.runtime import Limits, Runtime
from agent.verification.selftest import TestbenchError, generate_testbench, parse_testbench


PROMPT = "Implement TopModule. It has one input a and one output y; y follows a."
INTERFACE = "module TopModule(input a, output y);"
RTL_A = "module TopModule(input a, output y); assign y = a; endmodule\n"
RTL_B = "module TopModule(input a, output y); assign y = (a); endmodule\n"
REQUIREMENTS = [{"id": "R1", "requirement": "y follows a", "checks": ["normal"]}]
TB = """`timescale 1ns/1ps
module tb_fodex;
  logic a;
  wire y;
  TopModule dut (.a(a), .y(y));
  initial begin
    a = 1'b0; #1;
    if (y !== 1'b0) $fatal(1, "low mismatch");
    a = 1'b1; #1;
    if (y !== 1'b1) $fatal(1, "high mismatch");
    $display("FODEX_TB_PASS");
    $finish;
  end
  initial begin #100; $fatal(1, "watchdog"); end
endmodule
"""


def response(*, source=TB, requirements=None):
    return json.dumps({"requirements": REQUIREMENTS if requirements is None else requirements,
                       "testbench": source})


class QueueModel:
    name = "offline-test-model"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        item = self.replies.pop(0)
        if isinstance(item, Exception):
            raise item
        if isinstance(item, Completion):
            return item
        return Completion(item, self.name, "stop", 10, 20)


class ParseTestbenchTests(unittest.TestCase):
    def test_accepts_structural_contract_without_claiming_oracle_quality(self):
        source, requirements = parse_testbench(response(), design_top="TopModule")
        self.assertEqual(source, TB)
        self.assertEqual(requirements, tuple(REQUIREMENTS))

    def test_accepts_json_fence(self):
        source, requirements = parse_testbench("```json\n" + response() + "\n```",
                                               design_top="TopModule")
        self.assertEqual(source, TB)
        self.assertEqual(len(requirements), 1)

    def test_explicit_unknown_monitor_satisfies_shared_source_guard(self):
        source = TB.replace("!==", "!=").replace(
            '    $display("FODEX_TB_PASS");',
            '    if ($isunknown(y)) $fatal(1, "unknown output");\n'
            '    $display("FODEX_TB_PASS");')
        accepted, _ = parse_testbench(response(source=source), design_top="TopModule")
        self.assertEqual(accepted, source)
        with self.assertRaisesRegex(TestbenchError, "X/Z-aware"):
            parse_testbench(response(source=TB.replace("!==", "!=")),
                            design_top="TopModule")

    def test_rejects_malformed_or_unbounded_requirement_records(self):
        cases = {
            "invalid JSON": "{",
            "non-object": "[]",
            "missing requirements": json.dumps({"testbench": TB}),
            "empty requirements": response(requirements=[]),
            "duplicate requirement ID": response(requirements=[REQUIREMENTS[0], REQUIREMENTS[0]]),
            "empty check labels": response(requirements=[{"id": "R1", "requirement": "r", "checks": []}]),
            "unexpected requirement field": response(requirements=[{
                "id": "R1", "requirement": "r", "checks": ["normal"], "coverage": "all"}]),
        }
        for label, content in cases.items():
            with self.subTest(label=label), self.assertRaises(TestbenchError):
                parse_testbench(content, design_top="TopModule")

    def test_rejects_missing_or_invalid_testbench_structure(self):
        cases = {
            "missing source": json.dumps({"requirements": REQUIREMENTS}),
            "wrong module": response(source=TB.replace("tb_fodex", "tb_other")),
            "extra module": response(source=TB.replace("endmodule", "endmodule\nmodule extra; endmodule")),
            "missing DUT instance": response(source=TB.replace("TopModule dut (.a(a), .y(y));", "")),
            # The validator gives structural evidence only; remove every fatal
            # to exercise its required fatal/watchdog shape without asserting
            # that a particular functional check has a semantically correct oracle.
            "no fatal task": response(source=TB.replace("$fatal", "$display")),
            "missing finish": response(source=TB.replace("$finish;", "")),
            "missing pass marker": response(source=TB.replace("FODEX_TB_PASS", "PASS")),
            "missing finite delay": response(source=TB.replace("#", "")),
            "missing dedicated watchdog": response(source=TB.replace(
                '  initial begin #100; $fatal(1, "watchdog"); end\n', "")),
            "missing X/Z-aware check": response(source=TB.replace("!==", "==")),
            "unsupported system task": response(source=TB.replace("$display", "$dumpvars; $display")),
            "include directive": response(source="`include \"other.sv\"\n" + TB),
            "DPI use": response(source=TB.replace("module tb_fodex;", "module tb_fodex; DPI")),
            "oversized source": response(source="x" * 100_001),
        }
        for label, content in cases.items():
            with self.subTest(label=label), self.assertRaises(TestbenchError):
                parse_testbench(content, design_top="TopModule")

    def test_rejects_wrong_requested_design_top(self):
        with self.assertRaisesRegex(TestbenchError, "expected DUT"):
            parse_testbench(response(), design_top="OtherModule")


class GenerateTestbenchTests(unittest.TestCase):
    def test_freezes_source_hash_and_unreviewed_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = QueueModel([
                Completion(response(), "offline-test-model", "stop", 10, 20, 6, 2)
            ])
            events = Events(root / "trace.jsonl")
            self.addCleanup(events.close)

            artifact = generate_testbench(model, prompt=PROMPT, interface=INTERFACE,
                                          design_top="TopModule", archive=root,
                                          events=events, timeout=5, max_tokens=1000,
                                          context_chars=10000)

            source = artifact.path.read_bytes()
            manifest = json.loads((root / "selftest/manifest.json").read_text())
            generation = json.loads((root / "selftest/generation.json").read_text())
            self.assertEqual(hashlib.sha256(source).hexdigest(), artifact.sha256)
            self.assertEqual(manifest["sha256"], artifact.sha256)
            self.assertEqual(manifest["origin"], "model")
            self.assertTrue(manifest["frozen"])
            self.assertEqual(manifest["coverage"], "model_proposed_unreviewed")
            self.assertEqual(manifest["functional_correctness"], "not_verified")
            self.assertEqual(generation["response"], response())
            context = generation["context_manifest"]
            self.assertEqual(context["reported_tokens_in"], 10)
            self.assertEqual(context["reported_tokens_out"], 20)
            self.assertEqual(context["reported_cached_tokens_in"], 6)
            self.assertEqual(context["reported_cache_write_tokens_in"], 2)
            self.assertEqual(context["total_chars"], sum(
                len(message["content"]) for message in generation["messages"]))
            self.assertEqual([section["name"] for section in context["sections"]], [
                "testbench_system_policy", "required_dut_top",
                "original_specification", "explicit_interface",
            ])
            self.assertEqual(artifact.requirements, tuple(REQUIREMENTS))
            artifact.check_integrity()
            self.assertIn(PROMPT, model.calls[0][0][1]["content"])
            self.assertIn(INTERFACE, model.calls[0][0][1]["content"])
            self.assertNotIn("candidate", model.calls[0][0][1]["content"].lower())

    def test_rejects_integrity_change(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            events = Events(root / "trace.jsonl")
            self.addCleanup(events.close)
            artifact = generate_testbench(QueueModel([response()]), prompt=PROMPT,
                                          interface=INTERFACE, design_top="TopModule",
                                          archive=root, events=events,
                                          timeout=5, max_tokens=1000, context_chars=10000)
            artifact.path.write_text(TB + "// changed\n", encoding="utf-8")
            with self.assertRaisesRegex(TestbenchError, "Frozen testbench changed"):
                artifact.check_integrity()

    def test_rejects_context_over_budget_before_model_call(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = QueueModel([response()])
            events = Events(root / "trace.jsonl")
            self.addCleanup(events.close)
            with self.assertRaisesRegex(TestbenchError, "context exceeds budget"):
                generate_testbench(model, prompt=PROMPT, interface=INTERFACE,
                                   design_top="TopModule", archive=root,
                                   events=events, timeout=5,
                                   max_tokens=1000, context_chars=1)
            self.assertEqual(model.calls, [])

    def test_rejects_estimated_token_over_budget_before_model_call(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            model = QueueModel([response()])
            events = Events(root / "trace.jsonl")
            self.addCleanup(events.close)
            with self.assertRaisesRegex(TestbenchError, "context exceeds budget"):
                generate_testbench(
                    model, prompt=PROMPT, interface=INTERFACE,
                    design_top="TopModule", archive=root, events=events,
                    timeout=5, max_tokens=1000, context_chars=10_000,
                    context_tokens=1,
                )
            self.assertEqual(model.calls, [])

    def test_rejects_incomplete_model_response(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            events = Events(root / "trace.jsonl")
            self.addCleanup(events.close)
            model = QueueModel([Completion(response(), "test", "length", 10, 100)])
            with self.assertRaisesRegex(TestbenchError, "incomplete"):
                generate_testbench(model, prompt=PROMPT, interface=INTERFACE,
                                   design_top="TopModule", archive=root, events=events,
                                   timeout=5, max_tokens=1000, context_chars=10000)
            self.assertTrue((root / "selftest/generation.json").is_file())
            self.assertFalse((root / "selftest/tb_fodex.sv").exists())


class RuntimeSelftestTests(unittest.TestCase):
    def run_runtime(self, replies, *, mode="generate", simulation=None,
                    availability_status: Status = "passed", availability_probe=None,
                    rounds=2, skills_enabled=False):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        output = Workspace(root / "out")
        events = Events(root / "trace.jsonl")
        self.addCleanup(events.close)
        model = QueueModel(replies)
        archive = RunArtifacts(root / "runs", "selftest-case", {"problem": PROMPT,
                                                                  "interface": INTERFACE})
        default_calls = []

        def default_verifier(path, **kwargs):
            default_calls.append((Path(path).read_text(), kwargs))
            return ToolResult("unavailable", "native Vivado not configured")

        simulation_calls = []

        def run_simulation(path, **kwargs):
            assert simulation is not None  # 仅在提供模拟结果时注册此回调。
            simulation_calls.append((Path(path).read_text(), kwargs))
            result = simulation.pop(0)
            if result.status in ("passed", "failed") and not result.evidence.get("report"):
                evidence = root / "fake-vivado" / str(len(simulation_calls))
                evidence.mkdir(parents=True)
                testbench = kwargs["testbench"]
                stages = []
                names = ("preflight", "compile", "elaborate", "simulate", "synthesize")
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
                    "inputs": [
                        {"role": "rtl", "sha256": hashlib.sha256(Path(path).read_bytes()).hexdigest()},
                        {"role": "tb", "sha256": testbench.sha256},
                    ],
                    "stages": stages,
                    "artifacts": {},
                }
                result = ToolResult(result.status, result.summary, result.retryable,
                                    {**result.evidence, "report": report,
                                     "testbench_origin": "model",
                                     "coverage": "model_proposed_unreviewed"})
            return result

        availability = ToolResult(availability_status, "injected availability")
        result = Runtime(model, default_verifier, Limits(rounds=rounds, deadline_s=360),
                         skills_enabled=skills_enabled,
                         selftest_mode=mode,
                         availability=availability_probe or (lambda: availability),
                         simulation_verifier=run_simulation if simulation is not None else None).solve(
            prompt=PROMPT, interface=INTERFACE, output=output,
            events=events, archive=archive)
        return result, output, model, archive, default_calls, simulation_calls

    def test_generate_mode_freezes_testbench_before_rtl_and_uses_simulator(self):
        result, output, model, archive, default_calls, simulation_calls = self.run_runtime(
            [response(), RTL_A], simulation=[ToolResult("passed", "checks completed")], rounds=1)
        self.assertEqual(len(model.calls), 2)
        self.assertIn("Original specification", model.calls[0][0][1]["content"])
        self.assertEqual(len(default_calls), 0)
        self.assertEqual(len(simulation_calls), 1)
        artifact = simulation_calls[0][1]["testbench"]
        self.assertEqual(artifact.origin, "model")
        self.assertEqual(artifact.top, "tb_fodex")
        artifact.check_integrity()
        self.assertEqual(result["selftest"], "passed_coverage_unreviewed")
        self.assertEqual(result["verification"], "model_selftest_passed_coverage_unreviewed")
        self.assertIsNone(result["official_level"])
        attempt = archive.summary["attempts"][0]
        tb_input = next(item for item in attempt["inputs"] if item["role"] == "tb")
        self.assertEqual(tb_input["origin"], "model")
        self.assertEqual(tb_input["sha256"], artifact.sha256)
        manifest = json.loads((archive.path / "selftest/manifest.json").read_text())
        self.assertEqual(manifest["coverage"], "model_proposed_unreviewed")
        self.assertEqual(output.read("solution.v"), RTL_A)

    def test_only_auto_mode_probes_capability_before_candidate_generation(self):
        generate_probes = []

        def generate_probe():
            generate_probes.append("called")
            return ToolResult("passed", "injected availability")

        self.run_runtime(
            [response(), RTL_A], simulation=[ToolResult("passed", "checks completed")],
            availability_probe=generate_probe, rounds=1)
        self.assertEqual(generate_probes, [])

        auto_probes = []

        def auto_probe():
            auto_probes.append("called")
            return ToolResult("passed", "injected availability")

        self.run_runtime(
            [RTL_A, response()], mode="auto",
            simulation=[ToolResult("passed", "checks completed")],
            availability_probe=auto_probe, rounds=1)
        self.assertEqual(auto_probes, ["called"])

    def test_full_simulation_report_and_frozen_inputs_are_archived(self):
        def simulation_verifier(source, *, testbench, top, timeout, allow_latches=False):
            evidence_temp = tempfile.TemporaryDirectory(prefix="fodex-fake-vivado-")
            self.addCleanup(evidence_temp.cleanup)
            evidence = Path(evidence_temp.name)
            stages = []
            for name in ("preflight", "compile", "elaborate", "simulate", "synthesize"):
                log = evidence / f"{name}.console.log"
                log.write_text(f"{name} complete\n", encoding="utf-8")
                stages.append({"name": name, "log": str(log), "returncode": 0,
                               "success": True, "timed_out": False})
            artifact_payloads = {
                "simulation.wdb": b"wdb", "simulation.vcd": b"vcd",
                "synthesized.dcp": b"dcp", "synthesized.v": b"netlist",
                "utilization.rpt": b"utilization", "timing_summary.rpt": b"timing",
                "drc.rpt": b"drc",
            }
            artifacts = {}
            for name, content in artifact_payloads.items():
                path = evidence / name
                path.write_bytes(content)
                artifacts[name] = str(path)
            testbench.check_integrity()
            report = {"success": True, "status": "passed_with_drc_findings",
                      "workdir": str(evidence),
                      "inputs": [{"role": "rtl", "sha256": hashlib.sha256(Path(source).read_bytes()).hexdigest()},
                                 {"role": "tb", "sha256": testbench.sha256}],
                      "stages": stages, "artifacts": artifacts,
                      "scope": "simulation and synthesis"}
            return ToolResult("passed", "fake complete flow", evidence={"report": report})

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = Workspace(root / "out")
            events = Events(root / "trace.jsonl")
            self.addCleanup(events.close)
            model = QueueModel([response(), RTL_A])
            archive = RunArtifacts(root / "runs", "full-flow", {"problem": PROMPT})
            result = Runtime(model, lambda *a, **k: self.fail("DUT-only flow must not run"),
                             Limits(rounds=1), selftest_mode="generate",
                             availability=lambda: ToolResult("passed", "injected availability"),
                             simulation_verifier=simulation_verifier).solve(
                                 prompt=PROMPT, interface=INTERFACE, output=output,
                                 events=events, archive=archive)
            verification = archive.summary["attempts"][0]["verification"]
            self.assertEqual(result["selftest"], "passed_coverage_unreviewed")
            self.assertTrue(verification["success"])
            self.assertTrue(verification["source_match"])
            archived_result = json.loads((archive.path / verification["path"]).read_text())
            self.assertEqual([stage["name"] for stage in archived_result["stages"]],
                             ["preflight", "compile", "elaborate", "simulate", "synthesize"])
            retained = json.loads((archive.path / verification["files"]).read_text())
            self.assertGreaterEqual(len(retained), 12)

    def test_auto_mode_without_simulation_backend_skips_testbench_generation(self):
        for availability in ("passed", "unavailable"):
            with self.subTest(availability=availability):
                result, _, model, _, default_calls, simulation_calls = self.run_runtime(
                    [RTL_A], mode="auto", simulation=None,
                    availability_status=availability, rounds=1)
                self.assertEqual(len(model.calls), 1)
                self.assertEqual(result["selftest"], "tool_unavailable")
                self.assertEqual(default_calls[0][0], RTL_A)
                self.assertEqual(simulation_calls, [])

    def test_auto_mode_defers_testbench_until_candidate_passes_static_gate(self):
        result, output, model, archive, default_calls, simulation_calls = self.run_runtime(
            [RTL_A, response()], mode="auto",
            simulation=[ToolResult("passed", "checks completed")], rounds=1)

        self.assertEqual(len(model.calls), 2)
        self.assertNotIn("Design a self-checking SystemVerilog testbench",
                         model.calls[0][0][0]["content"])
        self.assertIn("Design a self-checking SystemVerilog testbench",
                      model.calls[1][0][0]["content"])
        self.assertIn("Original specification", model.calls[1][0][1]["content"])
        self.assertEqual(default_calls, [])
        self.assertEqual(len(simulation_calls), 1)
        artifact = simulation_calls[0][1]["testbench"]
        attempt = archive.summary["attempts"][0]
        tb_input = next(item for item in attempt["inputs"] if item["role"] == "tb")
        self.assertEqual(tb_input["sha256"], artifact.sha256)
        self.assertEqual(attempt["candidate_hash"], hashlib.sha256(RTL_A.encode()).hexdigest())
        self.assertEqual(result["selftest"], "passed_coverage_unreviewed")
        self.assertEqual(output.read("solution.v"), RTL_A)

    def test_auto_mode_does_not_generate_testbench_for_static_rejection(self):
        wrong_top = RTL_A.replace("TopModule", "WrongTop")
        result, output, model, archive, default_calls, simulation_calls = self.run_runtime(
            [wrong_top, response()], mode="auto",
            simulation=[ToolResult("passed", "must not run")], rounds=1)

        self.assertEqual(len(model.calls), 1)
        self.assertEqual(default_calls, [])
        self.assertEqual(simulation_calls, [])
        self.assertFalse((archive.path / "selftest/manifest.json").exists())
        self.assertFalse(any(item["role"] == "tb"
                             for item in archive.summary["attempts"][0]["inputs"]))
        self.assertEqual(result["selftest"], "not_run")
        self.assertEqual(output.read("solution.v"), wrong_top)
        self.assertTrue(result["unverified_publication"])

    def test_auto_mode_freezes_testbench_after_static_repair_and_reuses_it(self):
        wrong_top = RTL_A.replace("TopModule", "WrongTop")
        outcomes = [ToolResult("failed", "testbench assertion failed", retryable=True),
                    ToolResult("passed", "checks completed")]
        result, _, model, archive, _, simulation_calls = self.run_runtime(
            [wrong_top, RTL_A, response(), RTL_B], mode="auto",
            simulation=outcomes, rounds=3)

        self.assertEqual(len(model.calls), 4)
        self.assertEqual(len(simulation_calls), 2)
        first, second = (call[1]["testbench"] for call in simulation_calls)
        self.assertEqual(first.sha256, second.sha256)
        self.assertFalse(any(item["role"] == "tb"
                             for item in archive.summary["attempts"][0]["inputs"]))
        archived = [next(item for item in attempt["inputs"] if item["role"] == "tb")
                    for attempt in archive.summary["attempts"][1:]]
        self.assertEqual({item["sha256"] for item in archived}, {first.sha256})
        self.assertEqual(result["selftest"], "passed_coverage_unreviewed")

    def test_auto_mode_archives_static_candidate_when_lazy_generation_fails(self):
        result, output, model, archive, default_calls, simulation_calls = self.run_runtime(
            [RTL_A, "not JSON"], mode="auto", simulation=[], rounds=1)

        self.assertEqual(len(model.calls), 2)
        self.assertEqual(default_calls, [])
        self.assertEqual(simulation_calls, [])
        self.assertEqual(len(archive.summary["attempts"]), 1)
        self.assertEqual(archive.summary["attempts"][0]["static_observation"]["status"],
                         "passed")
        self.assertFalse(any(item["role"] == "tb"
                             for item in archive.summary["attempts"][0]["inputs"]))
        self.assertEqual(result["stop_reason"], "selftest_generation_failed")
        self.assertEqual(result["selftest"], "generation_failed")
        self.assertEqual(output.read("solution.v"), RTL_A)
        self.assertTrue(result["unverified_publication"])

    def test_simulation_assertion_failure_retries_rtl_with_same_frozen_testbench(self):
        outcomes = [ToolResult("failed", "testbench assertion failed", retryable=True),
                    ToolResult("passed", "checks completed")]
        result, _, model, archive, _, calls = self.run_runtime(
            [response(), RTL_A, RTL_B], simulation=outcomes, rounds=2)
        self.assertEqual(len(model.calls), 3)
        self.assertEqual(len(calls), 2)
        first_artifact = calls[0][1]["testbench"]
        second_artifact = calls[1][1]["testbench"]
        self.assertEqual(first_artifact.sha256, second_artifact.sha256)
        self.assertEqual(first_artifact.path, second_artifact.path)
        self.assertEqual(first_artifact.path.read_text(), TB)
        archived = [next(item for item in attempt["inputs"] if item["role"] == "tb")
                    for attempt in archive.summary["attempts"]]
        self.assertEqual({item["sha256"] for item in archived}, {first_artifact.sha256})
        self.assertEqual(result["selftest"], "passed_coverage_unreviewed")

    def test_testbench_compile_or_elaboration_failure_is_unknown_and_not_an_rtl_repair(self):
        outcome = ToolResult("unknown", "testbench compile/elaboration failed", retryable=False,
                             evidence={"report": {"current_stage": "elaborate"}})
        result, _, model, _, _, calls = self.run_runtime(
            [response(), RTL_A, RTL_B], simulation=[outcome], rounds=2)
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(len(calls), 1)
        self.assertEqual(result["stop_reason"], "verification_unknown")
        self.assertEqual(result["selftest"], "frozen_unverified")

    def test_testbench_mutation_during_simulation_is_detected_before_acceptance(self):
        def mutate_testbench(path, **kwargs):
            kwargs["testbench"].path.write_text(TB + "// tampered\n", encoding="utf-8")
            return ToolResult("passed", "must not be accepted")

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            output = Workspace(root / "out")
            events = Events(root / "trace.jsonl")
            self.addCleanup(events.close)
            model = QueueModel([response(), RTL_A])
            archive = RunArtifacts(root / "runs", "tamper-case", {"problem": PROMPT})
            with self.assertRaisesRegex(TestbenchError, "Frozen testbench changed"):
                Runtime(model, lambda *args, **kwargs: ToolResult("unavailable", "unused"),
                        Limits(rounds=1), selftest_mode="generate",
                        availability=lambda: ToolResult("passed", "injected"),
                        simulation_verifier=mutate_testbench).solve(
                            prompt=PROMPT, interface=INTERFACE, output=output,
                            events=events, archive=archive)

    def test_generate_mode_must_not_generate_rtl_when_testbench_generation_fails(self):
        result, output, model, _, default_calls, simulation_calls = self.run_runtime(
            ["not JSON", RTL_A], mode="generate", simulation=[], rounds=1)
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(default_calls, [])
        self.assertEqual(simulation_calls, [])
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(result["selftest"], "generation_failed")
        self.assertNotEqual(result["official_level"], 0)


if __name__ == "__main__":
    unittest.main()
