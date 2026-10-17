"""Runtime wiring for AGENT_SELFTEST=config (T06 S3).

These checks use a scripted Completion and an injected verifier: no Vivado starts and no paid
model is called. They prove timing, single-use, shared frozen identity and mode compatibility.
"""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.models.base import Completion, ModelError
from agent.run.artifacts import RunArtifacts
from agent.run.events import Events
from agent.run.workspace import Workspace
from agent.solver.runtime import CONFIG_MODEL_TIMEOUT_CAP_S, Limits, Runtime
from agent.tools.testbench.evaluate import config_sha256
from agent.verification.base import ToolResult
from agent.verification.selftest import TESTBENCH_TOP

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/testbench_config/positive"
PROPERTIES = FIXTURES / "t05_properties"
PROMPT = (PROPERTIES / "prompt.txt").read_text(encoding="utf-8")
CONFIG = json.loads((PROPERTIES / "config.json").read_text(encoding="utf-8"))
DESIGN_TOP = CONFIG["interface"]["design_top"]
INTERFACE = ("module %s(\n  input clk,\n  input rst_n,\n  input en,\n  input [2:0] d,\n"
             "  input req,\n  output [2:0] q,\n  output ack,\n  output pulse\n);\nendmodule\n"
             % DESIGN_TOP)

PORT_LIST = ("module %s(input clk, input rst_n, input en, input [2:0] d, input req, "
             "output [2:0] q, output ack, output pulse);" % DESIGN_TOP)
RTL_GOOD = (PORT_LIST + "\n reg [2:0] s1; reg [2:0] s2;\n"
            " always @(posedge clk or negedge rst_n) if (!rst_n) begin s1 <= 0; s2 <= 0; end"
            " else if (en) begin s1 <= d; s2 <= s1; end\n"
            " assign q = s2; assign ack = req; assign pulse = s2[0];\nendmodule\n")
RTL_ZERO_LATENCY = (PORT_LIST + "\n assign q = d; assign ack = req; assign pulse = d[0];\n"
                    "endmodule\n")


class QueueModel:
    name = "configured-selftest-model"

    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, Completion):
            return reply
        return Completion(reply, self.name, "stop", 40, 10)


def stage_report(source, testbench, evidence, *, statuses=None):
    stages = []
    for index, name in enumerate(("preflight", "compile", "elaborate", "simulate",
                                  "synthesize")):
        log = evidence / f"{name}.console.log"
        log.write_text("FODEX_CHECKS=11\n", encoding="utf-8")
        failed = (statuses or {}).get(name, True) is False
        stages.append({"name": name, "log": str(log), "returncode": 1 if failed else 0,
                       "success": not failed, "timed_out": False, "cleanup_error": None,
                       "marker_found": not failed, "missing_artifacts": []})
    return {"success": not any(item.get("success") is False for item in stages),
            "status": "passed_with_drc_findings", "workdir": str(evidence),
            "top": DESIGN_TOP, "part": "test-part",
            "inputs": [{"role": "rtl",
                        "sha256": hashlib.sha256(Path(source).read_bytes()).hexdigest()},
                       {"role": "tb", "sha256": testbench.sha256}],
            "stages": stages, "artifacts": {}, "result_file": str(evidence / "result.json")}


class SelftestHarness:
    def solve(self, replies, *, mode="config", outcomes=None, availability_status="passed",
              rounds=2, skills_enabled=False, hard_deadline=None,
              prompt=PROMPT, interface=INTERFACE):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        output = Workspace(root / "out")
        events = Events(root / "trace.jsonl")
        self.addCleanup(events.close)
        model = QueueModel(replies)
        archive = RunArtifacts(root / "runs", "configured-case",
                               {"problem": prompt, "interface": interface})
        dut_calls, simulation_calls = [], []
        outcomes = list(outcomes or [])
        counter = {"n": 0}

        def default_verifier(path, **kwargs):
            dut_calls.append((Path(path).read_text(encoding="utf-8"), kwargs))
            return ToolResult("unavailable", "native Vivado not configured")

        def simulation_verifier(path, *, testbench, top, timeout, allow_latches=False):
            counter["n"] += 1
            evidence = root / f"fake-vivado-{counter['n']}"
            evidence.mkdir()
            simulation_calls.append((Path(path).read_text(encoding="utf-8"), testbench, kwargs
                                     if False else {"top": top, "timeout": timeout,
                                                    "allow_latches": allow_latches,
                                                    "max_log_bytes": testbench.max_log_bytes}))
            outcome = outcomes.pop(0) if outcomes else ToolResult("passed", "ok")
            report = stage_report(path, testbench, evidence, statuses=outcome.evidence.get("statuses"))
            return ToolResult(outcome.status, outcome.summary, outcome.retryable,
                              {**outcome.evidence, "report": report,
                               "result_file": report["result_file"]})

        availability = ToolResult(availability_status, "injected")
        runtime = Runtime(model, default_verifier, Limits(rounds=rounds),
                          selftest_mode=mode, skills_enabled=skills_enabled,
                          availability=lambda: availability,
                          simulation_verifier=(simulation_verifier if outcomes is not None
                                               and mode != "off" else None))
        result = runtime.solve(prompt=prompt, interface=interface, output=output,
                               events=events, archive=archive, hard_deadline=hard_deadline)
        records = [json.loads(line) for line in
                   (root / "trace.jsonl").read_text(encoding="utf-8").splitlines()]
        return (result, output, model, archive, dut_calls, simulation_calls, records, root)

    def config_calls(self, model):
        """Count only the configuration-purpose calls, not candidate generations."""
        return [(call, kwargs) for call, kwargs in model.calls
                if any(marker in json.dumps(call) for marker in
                       ("Configuration schema:", "Testbench fill-in form:"))]


class FillInRuntimeTests(SelftestHarness, unittest.TestCase):
    interface = ("module %s(input clk, input reset, input [7:0] d, output [7:0] q);"
                 % DESIGN_TOP)
    prompt = ("Implement a two-stage pipeline. At each rising edge of clk. "
              "Synchronous active-high reset. Reset value: 0.\n" + interface)
    bad_rtl = interface + "\nassign q = d;\nendmodule\n"
    good_rtl = (interface + "\nreg [7:0] s1, s2;\n"
                "always @(posedge clk) if (reset) begin s1 <= 0; s2 <= 0; end "
                "else begin s1 <= d; s2 <= s1; end\nassign q = s2;\nendmodule\n")

    def test_single_number_reaches_runtime_and_freezes_once_across_repair(self):
        result, output, model, archive, dut, simulations, records, root = self.solve(
            [self.bad_rtl, '{"stages":2}', self.good_rtl],
            prompt=self.prompt, interface=self.interface, rounds=3,
            outcomes=[ToolResult("failed", "check mismatch", True,
                                 {"statuses": {"simulate": False}}), ToolResult("passed", "ok")])
        self.assertEqual(result["selftest"], "passed_coverage_unreviewed")
        calls = self.config_calls(model)
        self.assertEqual(len(calls), 1)
        self.assertNotIn(self.bad_rtl, json.dumps(calls[0][0]))
        self.assertEqual(len(simulations), 2)
        self.assertEqual(simulations[0][0], self.bad_rtl)
        self.assertEqual(simulations[1][0], self.good_rtl)
        for field in ("sha256", "config_sha256", "config_file_sha256"):
            self.assertEqual(getattr(simulations[0][1], field), getattr(simulations[1][1], field))
        self.assertEqual(len([item for item in records if item["event"] == "frozen"]), 1)
        self.assertEqual(dut, [])
        form = json.loads((archive.path / "selftest/form.json").read_text())
        self.assertEqual(form["templates"]["register"]["fill"], {"stages": "integer"})
        for name in ("form-completion", "expansion", "validation", "evaluation", "build"):
            self.assertEqual(json.loads((archive.path / f"selftest/{name}.json").read_text())
                             ["status"], "passed", name)

    def test_invalid_flat_form_continues_dut_verification_without_blame(self):
        result, output, model, archive, dut, simulations, records, root = self.solve(
            [self.good_rtl, '{"stages":2,"reset_mode":"async"}'],
            prompt=self.prompt, interface=self.interface,
            outcomes=[ToolResult("passed", "ok")])
        self.assertEqual(result["selftest"], "config_failed")
        self.assertEqual(len(self.config_calls(model)), 1)
        self.assertEqual(simulations, [])
        self.assertEqual(len(dut), 1)
        self.assertEqual(dut[0][0], self.good_rtl)
        self.assertFalse((archive.path / "selftest/tb_fodex.sv").exists())
        completion = json.loads((archive.path / "selftest/form-completion.json").read_text())
        self.assertEqual(completion["status"], "unknown")
        self.assertEqual(completion["evidence"]["findings"][0]["path"], ["reset_mode"])


class ConfiguredRuntimeTests(SelftestHarness, unittest.TestCase):
    def test_config_mode_asks_the_model_once_and_freezes_the_tools_output(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD, json.dumps(CONFIG)], outcomes=[ToolResult("passed", "ok")])
        self.assertEqual(len(self.config_calls(model)), 1)
        self.assertEqual(result["selftest"], "passed_coverage_unreviewed")
        self.assertEqual(len(simulation_calls), 1)
        frozen = [item for item in records if item["event"] == "frozen"]
        self.assertEqual(len(frozen), 1)
        self.assertEqual(frozen[0]["method"], "configured")
        archived = json.loads((archive.path / "selftest/config.json").read_text(encoding="utf-8"))
        # Host-owned provenance is part of the frozen identity, so the hash covers the
        # configuration as archived rather than the model's raw reply.
        self.assertTrue(archived["provenance"]["generated_by"]["actually_invoked"])
        self.assertEqual(frozen[0]["config_sha256"], config_sha256(archived))

    def test_candidate_rtl_never_enters_the_configuration_context(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD, json.dumps(CONFIG)], outcomes=[ToolResult("passed", "ok")])
        transmitted = json.dumps(self.config_calls(model)[0][0])
        self.assertNotIn("always @(posedge clk", transmitted)
        self.assertNotIn(RTL_ZERO_LATENCY.strip(), transmitted)
        self.assertNotIn("assign q = d;", transmitted)

    def test_initial_and_repaired_candidate_share_one_frozen_identity(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_ZERO_LATENCY, json.dumps(CONFIG), RTL_GOOD],
            outcomes=[ToolResult("failed", "check mismatch", True,
                                 {"statuses": {"simulate": False}}),
                      ToolResult("passed", "ok")], rounds=3)
        self.assertEqual(len(self.config_calls(model)), 1,
                         "the configuration must not be regenerated per round")
        self.assertEqual(len(simulation_calls), 2)
        first_bench, second_bench = simulation_calls[0][1], simulation_calls[1][1]
        self.assertEqual(first_bench.sha256, second_bench.sha256)
        self.assertEqual(first_bench.config_sha256, second_bench.config_sha256)
        self.assertEqual(first_bench.config_file_sha256, second_bench.config_file_sha256)
        self.assertEqual(len([item for item in records if item["event"] == "frozen"]), 1)

    def test_frozen_config_and_source_reach_the_attempt_inputs(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD, json.dumps(CONFIG)], outcomes=[ToolResult("passed", "ok")])
        attempt = archive.summary["attempts"][0]
        roles = [item["role"] for item in attempt["inputs"]]
        self.assertIn("tb", roles)
        tb = next(item for item in attempt["inputs"] if item["role"] == "tb")
        self.assertEqual(tb["sha256"], simulation_calls[0][1].sha256)
        record = json.loads((archive.path / "attempts/attempt_001/selftest-config.json")
                            .read_text(encoding="utf-8"))
        self.assertEqual(record["testbench_sha256"], tb["sha256"])
        archived = json.loads((archive.path / "selftest/config.json")
                            .read_text(encoding="utf-8"))
        self.assertEqual(record["config_sha256"], config_sha256(archived))
        self.assertEqual(record["origin"], "model")
        self.assertEqual(record["method"], "configured")

    def test_configuration_failure_is_recorded_once_and_never_repaired_into_the_candidate(self):
        broken = {"schema_version": 2, "config_id": "nope"}
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD, json.dumps(broken)], outcomes=[ToolResult("passed", "ok")])
        self.assertEqual(len(self.config_calls(model)), 1,
                         "a failed configuration must not be re-asked")
        self.assertEqual(result["selftest"], "config_failed")
        self.assertEqual(simulation_calls, [],
                         "the configured bench never exists, so verification cannot claim it")
        failures = [item for item in records if item["tool"] == "selftest"
                    and item["event"] == "failed"]
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["method"], "configured")
        self.assertIn("findings_ref", failures[0])
        self.assertFalse((root / "selftest/tb_fodex.sv").exists())
        solution = output.read("solution.v") if output.path("solution.v").exists() else ""
        self.assertNotIn("tb_fodex", solution, "the agent must not free-write a testbench instead")

    def test_model_error_on_configuration_does_not_fall_back_to_writing_sv(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD, ModelError("transport failed")], outcomes=[ToolResult("passed", "ok")])
        self.assertEqual(result["selftest"], "config_failed")
        self.assertEqual(len(self.config_calls(model)), 1)
        self.assertEqual(simulation_calls, [])

    def test_unavailable_backend_does_not_consume_a_configuration_call(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD], mode="config", outcomes=[], availability_status="unavailable")
        self.assertEqual(self.config_calls(model), [])
        self.assertEqual(result["selftest"], "tool_unavailable")

    def test_configuration_call_is_capped_without_touching_the_shared_deadline(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD, json.dumps(CONFIG)], outcomes=[ToolResult("passed", "ok")])
        _, kwargs = self.config_calls(model)[0]
        self.assertLessEqual(kwargs["timeout"], CONFIG_MODEL_TIMEOUT_CAP_S)
        self.assertGreater(kwargs["timeout"], 0)
        self.assertLessEqual(kwargs["max_tokens"], 1024)

    def test_configuration_is_skipped_when_it_would_borrow_verification_reserve(self):
        import time
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD], outcomes=[], hard_deadline=time.monotonic() + 50)
        self.assertEqual(self.config_calls(model), [])
        self.assertEqual(len(dut_calls), 1, "the candidate must still reach its ordinary verifier")
        self.assertEqual(simulation_calls, [])
        self.assertIn("verification time reserve", str(records))

    def test_hard_deadline_still_stops_the_configured_path(self):
        import time
        started = time.monotonic()
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD, json.dumps(CONFIG)], outcomes=[ToolResult("passed", "ok")],
            hard_deadline=started + 0.001)
        self.assertEqual(result["stop_reason"], "deadline")
        self.assertEqual(self.config_calls(model), [])

    def test_log_budget_travels_from_the_configuration_into_the_backend(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD, json.dumps(CONFIG)], outcomes=[ToolResult("passed", "ok")])
        self.assertEqual(simulation_calls[0][2]["max_log_bytes"], 1_000_000)


    def test_attempt_record_carries_the_real_file_hash_not_the_canonical_hash(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_GOOD, json.dumps(CONFIG)], outcomes=[ToolResult("passed", "ok")])
        record = json.loads((archive.path / "attempts/attempt_001/selftest-config.json")
                            .read_text(encoding="utf-8"))
        written = hashlib.sha256((archive.path / "selftest/config.json").read_bytes()).hexdigest()
        self.assertEqual(record["config_file_sha256"], written,
                         "the attempt record must hold the hash of the bytes actually written")
        canonical = config_sha256(json.loads(
            (archive.path / "selftest/config.json").read_text(encoding="utf-8")))
        self.assertEqual(record["config_sha256"], canonical)
        self.assertNotEqual(record["config_sha256"], record["config_file_sha256"],
                            "canonical and byte identity are different quantities")

    def test_every_attempt_of_the_sequence_records_the_same_frozen_identity(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = self.solve(
            [RTL_ZERO_LATENCY, json.dumps(CONFIG), RTL_GOOD],
            outcomes=[ToolResult("failed", "check mismatch", True,
                                 {"statuses": {"simulate": False}}),
                      ToolResult("passed", "ok")], rounds=3)
        self.assertEqual(len(simulation_calls), 2)
        identities = []
        for number in (1, 2):
            path = archive.path / f"attempts/attempt_{number:003d}/selftest-config.json"
            self.assertTrue(path.exists(), f"attempt {number} has no configuration identity")
            identities.append(json.loads(path.read_text(encoding="utf-8")))
        self.assertEqual(identities[0]["config_sha256"], identities[1]["config_sha256"])
        self.assertEqual(identities[0]["config_file_sha256"], identities[1]["config_file_sha256"])
        self.assertEqual(identities[0]["testbench_sha256"], identities[1]["testbench_sha256"])
        for record in identities:
            self.assertEqual(record["config_file_sha256"],
                             hashlib.sha256((archive.path / "selftest/config.json")
                                            .read_bytes()).hexdigest())
            self.assertNotEqual(record["config_file_sha256"], record["config_sha256"])


class ModeCompatibilityTests(SelftestHarness, unittest.TestCase):
    def test_selftest_defaults_off_and_explicit_modes_remain_available(self):
        import os
        from unittest.mock import patch
        from agent import bootstrap
        with patch.dict(os.environ, {"LLM_BACKEND": "mock"}, clear=True):
            self.assertEqual(bootstrap.build_runtime(Limits()).selftest_mode, "off")
            for mode in ("generate", "auto", "config", "off"):
                os.environ["AGENT_SELFTEST"] = mode
                self.assertEqual(bootstrap.build_runtime(Limits()).selftest_mode, mode)

    def test_bootstrap_rejects_an_unknown_mode(self):
        for mode in ("configured", "on", ""):
            with self.subTest(mode=mode):
                with self.assertRaises(ValueError):
                    Runtime(QueueModel([]), lambda *a, **k: ToolResult("unavailable", "x"),
                            Limits(), selftest_mode=mode)

    def test_off_mode_never_builds_the_configuration_pipeline(self):
        result, output, model, archive, dut_calls, simulation_calls, records, root = \
            self.solve( [RTL_GOOD], mode="off", outcomes=[])
        self.assertEqual(result["selftest"], "disabled")
        self.assertEqual(self.config_calls(model), [])

    def test_selecting_a_legacy_mode_never_loads_the_schema_validator(self):
        """off/auto/generate must start even where jsonschema is absent (S2 dependency rule)."""
        import subprocess
        import sys
        probe = (
            "import sys\n"
            "blocked = ['jsonschema']\n"
            "class Guard:\n"
            "    def find_module(self, name, path=None):\n"
            "        return self if name.split('.')[0] in blocked else None\n"
            "    def load_module(self, name):\n"
            "        raise ImportError('blocked: ' + name)\n"
            "sys.meta_path.insert(0, Guard())\n"
            "import agent.solver.runtime, agent.bootstrap, agent.verification.selftest_flow\n"
            "assert 'agent.tools.testbench.validate' not in sys.modules, sys.modules.keys()\n"
            "assert 'jsonschema' not in sys.modules\n"
            "print('isolated')\n"
        )
        completed = subprocess.run([sys.executable, "-B", "-c", probe], cwd=str(ROOT),
                                   capture_output=True, text=True)
        self.assertEqual(completed.returncode, 0, completed.stderr[-2000:])
        self.assertIn("isolated", completed.stdout)

    def test_skills_switch_is_independent_of_the_selftest_mode(self):
        for skills_enabled in (True, False):
            with self.subTest(skills=skills_enabled):
                result, output, model, archive, dut_calls, simulation_calls, records, root = \
                    self.solve([RTL_GOOD, json.dumps(CONFIG)],
                               outcomes=[ToolResult("passed", "ok")],
                               skills_enabled=skills_enabled)
                self.assertEqual(len(self.config_calls(model)), 1)
                self.assertEqual(result["selftest"], "passed_coverage_unreviewed")


if __name__ == "__main__":
    unittest.main()
