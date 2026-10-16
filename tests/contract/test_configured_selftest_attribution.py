"""Attribution, log-retention transport and false-pass contracts for T06 S4.

Injected fakes stand in for Vivado here; none of these checks start an EDA tool. They pin who
owns each failure and what evidence a configured pass must carry.
"""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.run.artifacts import RunArtifacts
from agent.run.events import Events
from agent.tools.vivado import candidate as native_candidate
from agent.tools.vivado import flow as vivado_flow
from adapter.windows import worker as windows_worker
from agent.verification.base import ToolResult
from agent.verification.selftest import TestbenchArtifact
from agent.verification.selftest_flow import verify_selftest
from adapter.windows import bridge, protocol

STAGES = ("preflight", "compile", "elaborate", "simulate", "synthesize")
CHECK_LINE = ('FODEX_CHECK id=equal_q req=R2 cycle=3 compare_cycle=4 port=q '
              'time=35000 expected=3\'h5 actual=\'h6')


class FakeBackend(unittest.TestCase):
    """verify_selftest with a scripted report, so attribution is tested without Vivado."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.sv = self.root / "tb_fodex.sv"
        self.sv.write_text("module tb_fodex; endmodule\n", encoding="utf-8")
        self.config_path = self.root / "config.json"
        self.config_bytes = json.dumps({
            "interface": {"design_top": "Top"},
            "requirements": [{"id": "R2", "text": "q captures d when en is one",
                              "source": {"quotes": [{"text": "q captures d"}]}}],
            "checks": [{"id": "equal_q", "requirement_id": "R2", "kind": "output_equals"}]},
            indent=2).encode("utf-8")
        self.config_path.write_bytes(self.config_bytes)
        self.artifact = TestbenchArtifact(
            self.sv, hashlib.sha256(self.sv.read_bytes()).hexdigest(),
            ({"id": "R2", "requirement": "q captures d", "checks": ["equal_q:output_equals"],
              "evidence_kind": "runtime_check"},),
            origin="model", method="configured", config_path=self.config_path,
            config_sha256="a" * 64,
            config_file_sha256=hashlib.sha256(self.config_bytes).hexdigest(), max_log_bytes=1_000_000)
        self.source = self.root / "dut.v"
        self.source.write_text("module Top; endmodule\n", encoding="utf-8")

    def configured(self, *, success=True, stage_overrides=None, logs=None, error="",
                   current_stage=None, mutate=None):
        self._case = getattr(self, "_case", 0) + 1
        evidence = self.root / f"evidence-{self._case}"
        evidence.mkdir(parents=True, exist_ok=True)
        stages = []
        for name in STAGES:
            log = evidence / f"{name}.console.log"
            log.write_text((logs or {}).get(name, "ok\n"), encoding="utf-8")
            record = {"name": name, "log": str(log), "returncode": 0, "success": True,
                      "timed_out": False, "cleanup_error": None, "marker_found": True,
                      "missing_artifacts": []}
            record.update((stage_overrides or {}).get(name, {}))
            stages.append(record)
        if mutate:
            mutate(stages)
        report = {"success": success, "status": "passed_with_drc_findings",
                  "workdir": str(evidence), "top": "Top", "part": "test-part",
                  "current_stage": current_stage,
                  "inputs": [{"role": "rtl",
                              "sha256": hashlib.sha256(self.source.read_bytes()).hexdigest()},
                             {"role": "tb", "sha256": self.artifact.sha256}],
                  "stages": stages, "artifacts": {},
                  "result_file": str(evidence / "result.json"), "error": error}
        return report

    def verify(self, report, *, run_design=None):
        def design(**kwargs):
            self.captured = kwargs
            return report

        return verify_selftest(self.source, testbench=self.artifact, top="Top", timeout=60.0,
                               run_design=run_design or design,
                               check_availability=lambda: ToolResult("passed", "available"))


class LogBudgetPassthroughTests(FakeBackend):
    def test_configured_budget_reaches_the_backend(self):
        self.verify(self.configured())
        self.assertEqual(self.captured["max_log_bytes"], 1_000_000)

    def test_generated_bench_keeps_the_legacy_unset_budget(self):
        generated = TestbenchArtifact(self.artifact.path, self.artifact.sha256,
                                      self.artifact.requirements)
        def design(**kwargs):
            self.captured = kwargs
            return self.configured()
        verify_selftest(self.source, testbench=generated, top="Top", timeout=60.0,
                        run_design=design, check_availability=lambda: ToolResult("passed", "ok"))
        self.assertEqual(self.captured["max_log_bytes"], None)
        self.assertEqual(self.captured["tb_top"], "tb_fodex")

    def test_evidence_records_method_and_both_hashes(self):
        result = self.verify(self.configured())
        self.assertEqual(result.status, "passed")
        self.assertEqual(result.evidence["testbench_method"], "configured")
        self.assertEqual(result.evidence["testbench_origin"], "model")
        self.assertEqual(result.evidence["config_sha256"], "a" * 64)
        self.assertEqual(result.evidence["config_file_sha256"],
                         hashlib.sha256(self.config_bytes).hexdigest())
        self.assertEqual(result.evidence["coverage"], "configured_requirements_unreviewed")
        self.assertNotIn("model-generated", result.summary)

    def test_integrity_break_stops_before_the_backend(self):
        self.artifact.path.write_text("tampered\n", encoding="utf-8")
        with self.assertRaises(Exception):
            self.verify(self.configured())


class AttributionTests(FakeBackend):
    def observation(self, result, report):
        from agent.solver.stages import verification_observation
        return verification_observation("attempt_001", "sha256:" + "0" * 64, result,
                                        plan_id="sha256:0000000000000000",
                                        source=self.source.read_text(encoding="utf-8"))

    def test_valid_check_mismatch_keeps_expected_actual_and_ownership(self):
        result = self.verify(self.configured(success=False, logs={"simulate": CHECK_LINE + "\n"},
                                         current_stage="simulate"))
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        failure = result.evidence["check_failures"][0]
        self.assertEqual(failure["id"], "equal_q")
        self.assertEqual(failure["req"], "R2")
        self.assertEqual(failure["cycle"], "3")
        self.assertEqual(failure["compare_cycle"], "4")
        self.assertEqual(failure["port"], "q")
        self.assertEqual(failure["expected"], "3'h5")
        self.assertEqual(failure["actual"], "'h6")
        self.assertIn("requirements unreviewed", result.summary)
        self.assertIn("must not be edited to pass", result.summary)

    def test_directory_error_cannot_be_candidate_failure_or_false_pass(self):
        for configured in (True, False):
            for success in (True, False):
                with self.subTest(configured=configured, success=success):
                    original = self.artifact
                    if not configured:
                        self.artifact = TestbenchArtifact(original.path, original.sha256,
                                                         original.requirements)
                    try:
                        report = self.configured(
                            success=success, current_stage="synthesize", logs={"synthesize":
                                "ERROR: [Common 17-1257] Failed to create directory '/scratch'.\nFODEX_SYNTH_PASS\n"})
                        result = self.verify(report)
                        self.assertEqual(result.status, "unavailable")
                        self.assertFalse(result.retryable)
                        self.assertEqual(result.evidence["outcome_conflict"], success)
                        self.assertNotEqual(self.observation(result, report)["cause"]["owner"], "candidate")
                    finally:
                        self.artifact = original

    def test_pretruncation_filesystem_cause_prevents_rtl_repair(self):
        report = self.configured(success=False, current_stage="synthesize",
                                 logs={"synthesize": "ERROR: earlier diagnostic\n"})
        report["stages"][-1]["filesystem_error"] = {
            "line": 1002, "text": "ERROR: couldn't open \"utilization.rpt\": permission denied"}
        result = self.verify(report)
        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.retryable)
        self.assertIn("permission denied", result.summary)

    def test_tcl_resource_context_requires_matching_stage_even_in_metadata(self):
        header = ('FODEX_TCL_STAGE=synthesize\n'
                  'FODEX_TCL_ERRORCODE=POSIX EROFS {OS message}\n'
                  'FODEX_TCL_ERRORINFO_BEGIN')
        for stage, code, expected in (("synthesize", "EROFS", "unavailable"),
                                       ("preflight", "EROFS", "unknown"),
                                       ("synthesize", "ENOENT", "unknown")):
            with self.subTest(stage=stage, code=code):
                report = self.configured(success=False, current_stage="synthesize",
                    logs={"synthesize": "ERROR: [Common 17-69] Command failed\n"})
                report["stages"][-1]["tcl_resource_error"] = {
                    "line": 1002, "text": header.replace("synthesize",stage).replace("EROFS",code)}
                result = self.verify(report)
                self.assertEqual(result.status, expected)
                self.assertFalse(result.retryable)
        original = self.artifact
        self.artifact = TestbenchArtifact(original.path, original.sha256, original.requirements)
        try:
            report = self.configured(success=False, current_stage="synthesize",
                                     logs={"synthesize": header})
            result = self.verify(report)
            self.assertEqual(result.status, "unavailable")
            self.assertFalse(result.retryable)
        finally:
            self.artifact = original

    def test_unknown_check_id_is_not_attributed_to_the_candidate(self):
        line = ('FODEX_CHECK id=ghost req=R9 cycle=1 compare_cycle=1 port=q '
                'time=1 expected=0 actual=1')
        report = self.configured(success=False, logs={"simulate": line + "\n"},
                                 current_stage="simulate")
        result = self.verify(report)
        observation = self.observation(result, report)
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.retryable)
        self.assertNotEqual(observation["cause"]["owner"], "candidate")
        self.assertFalse(observation["cause"]["actionable"])
        self.assertEqual(result.evidence["refused_findings"][0]["reason"], "unknown_check_id")

    def test_generated_testbench_compile_error_belongs_to_the_tool(self):
        result = self.verify(self.configured(
            success=False, current_stage="compile",
            logs={"compile": "ERROR [VRFC10-641]: tb_0.sv:12: syntax near endmodule\n"}))
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.retryable)
        self.assertTrue(result.summary.startswith("Frozen testbench needs review;"))
        self.assertIn("tool-emitted bench owns this failure", result.summary)

    def test_environment_and_license_failures_are_not_candidate_failures(self):
        cases = {
            "preflight": self.configured(success=False, current_stage="preflight",
                                         logs={"preflight": "ERROR: no such tool\n"}),
            "license": self.configured(success=False, current_stage="simulate",
                                       logs={"simulate": "ERROR: license checkout failed\n"}),
            "timeout": self.configured(success=False, current_stage="simulate",
                                       stage_overrides={"simulate": {"timed_out": True}}),
            "cleanup": self.configured(success=False, current_stage="synthesize",
                                       stage_overrides={"synthesize": {"cleanup_error": "kill failed"}}),
        }
        for label, report in cases.items():
            with self.subTest(label):
                result = self.verify(report)
                self.assertEqual(result.status, "unavailable")
                self.assertFalse(result.retryable)

    def test_missing_marker_without_candidate_causality_is_unknown(self):
        result = self.verify(self.configured(success=False, current_stage="simulate",
                                         logs={"simulate": "simulation ended silently\n"}))
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.retryable)

    def test_generated_mode_message_is_unchanged(self):
        generated = TestbenchArtifact(self.artifact.path, self.artifact.sha256,
                                      self.artifact.requirements)
        def design(**kwargs):
            return self.configured(success=False, current_stage="compile",
                                   logs={"compile": "ERROR [VRFC10-641]: tb_0.sv:3\n"})
        result = verify_selftest(self.source, testbench=generated, top="Top", timeout=60.0,
                                 run_design=design,
                                 check_availability=lambda: ToolResult("passed", "ok"))
        self.assertEqual(result.status, "unknown")
        self.assertIn("Frozen testbench needs review", result.summary)


class FalsePassedRejectionTests(FakeBackend):
    """A configured pass needs every stage, a real zero code, a marker and its artifacts."""

    def reject(self, label, mutate):
        result = self.verify(self.configured(success=True, mutate=mutate))
        self.assertEqual(result.status, "unknown", label)
        self.assertIn("complete stage evidence", result.summary)

    def test_missing_stage_is_rejected(self):
        self.reject("missing stage", lambda stages: stages.pop(3))

    def test_renamed_stage_is_rejected(self):
        self.reject("renamed stage", lambda stages: stages[2].update(name="simulated"))

    def test_null_return_code_is_rejected(self):
        self.reject("null rc", lambda stages: stages[0].update(returncode=None))

    def test_boolean_return_code_is_rejected(self):
        self.reject("bool rc", lambda stages: stages[0].update(returncode=True))

    def test_non_integer_return_code_is_rejected(self):
        self.reject("string rc", lambda stages: stages[0].update(returncode="0"))

    def test_nonzero_return_code_is_rejected(self):
        self.reject("nonzero rc", lambda stages: stages[0].update(returncode=1))

    def test_missing_marker_is_rejected(self):
        self.reject("no marker", lambda stages: stages[3].update(marker_found=False))

    def test_missing_artifact_is_rejected(self):
        self.reject("artifact", lambda stages: stages[3].update(missing_artifacts=["simulation.vcd"]))

    def test_timed_out_stage_is_unavailable_not_passed(self):
        result = self.verify(self.configured(success=True,
                                          stage_overrides={"simulate": {"timed_out": True}}))
        self.assertEqual(result.status, "unavailable")

    def test_genuine_complete_pass_is_still_accepted(self):
        self.assertEqual(self.verify(self.configured(success=True)).status, "passed")


class WindowsLimitTransportTests(unittest.TestCase):
    def request_from_invoke(self, **kwargs):
        captured = {}
        original = bridge.write_json

        def spy(path, value):
            if path.name == "request.json":
                captured["request"] = value
            return original(path, value)

        class Dead:
            returncode = 1
            def poll(self):
                return 1

        config = bridge.WindowsConfig(Path("C:/python/python.exe"), "D:/Vivado/2026.1")
        with patch.object(bridge.WindowsConfig, "from_env", return_value=config), \
                patch.object(bridge, "translate", side_effect=lambda path, target: str(path)), \
                patch.object(bridge, "write_json", side_effect=spy), \
                patch.object(bridge.subprocess, "Popen", return_value=Dead()):
            with self.assertRaises(bridge.BridgeError):
                bridge.invoke("full", top="Top", tb_top="tb_fodex", part="p", **kwargs)
        return captured["request"]

    def test_unset_limit_keeps_the_previous_wire_shape(self):
        self.assertNotIn("max_log_bytes", self.request_from_invoke())

    def test_limit_is_transmitted_when_configured(self):
        request = self.request_from_invoke(max_log_bytes=1_000_000)
        self.assertEqual(request["max_log_bytes"], 1_000_000)

    def test_absurd_limits_are_rejected_before_any_launch(self):
        for value in (999, "1000", 1000.0, True):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    self.request_from_invoke(max_log_bytes=value)


class WorkerPassthroughTests(unittest.TestCase):
    def run_worker(self, request):
        seen = {}

        def fake_run_flow(**kwargs):
            seen.update(kwargs)
            result_file = folder / "result.json"
            result_file.write_text(json.dumps({"success": True, "stages": []}), encoding="utf-8")
            return {"success": True, "stages": [], "inputs": [],
                    "result_file": str(result_file), "workdir": str(folder)}

        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        folder = Path(temporary.name)
        (folder / "inputs").mkdir()
        (folder / "request.json").write_text(json.dumps(request), encoding="utf-8")
        with patch.object(windows_worker, "contain_current_process", return_value=None), \
                patch("adapter.windows.worker.watch_request", lambda *a, **k: None), \
                patch("agent.tools.vivado.flow.run_flow", side_effect=fake_run_flow):
            windows_worker.serve_request(folder)
        return seen

    def base_request(self, **extra):
        request = {"schema_version": 1, "request_id": "r", "mode": "full", "inputs": [],
                   "vivado_root": "D:/Vivado", "timeout": 120, "stage_timeout": 60,
                   "top": "Top", "tb_top": "tb_fodex", "part": "p",
                   "pass_marker": "FODEX_TB_PASS", "required_version": None,
                   "allow_latches": False}
        request.update(extra)
        return request

    def test_missing_field_leaves_the_old_full_log_semantics(self):
        self.assertIsNone(self.run_worker(self.base_request())["max_log_bytes"])

    def test_supplied_field_reaches_the_flow(self):
        self.assertEqual(self.run_worker(self.base_request(max_log_bytes=1_000_000))
                         ["max_log_bytes"], 1_000_000)

    def test_invalid_field_is_rejected_as_a_bad_request(self):
        with self.assertRaises(ValueError):
            self.run_worker(self.base_request(max_log_bytes=10))


class TruncatedEvidenceRoundTripTests(unittest.TestCase):
    """Metadata decided on the full log must survive the Windows bundle."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def build_report(self):
        workdir = self.root / "work"
        workdir.mkdir()
        dut = self.root / "dut.v"
        dut.write_text("module Top; endmodule\n", encoding="utf-8")
        self.dut_digest = protocol.digest(dut)
        self.dut_path = str(dut)
        log = workdir / "simulate.console.log"
        body = ("INFO: start\n" + "x" * 4000 + "\nFATAL: mid-log cause\n"
                + CHECK_LINE + "\n" + "y" * 4000 + "\nFODEX_TB_PASS\n")
        log.write_text(body, encoding="utf-8")
        metadata = vivado_flow._retain_stage_log(
            log, "FODEX_TB_PASS", 2000)
        (workdir / "result.json").write_text(json.dumps({"placeholder": True}), encoding="utf-8")
        return {"schema_version": 1, "success": False, "status": "failed",
                "workdir": str(workdir), "current_stage": "simulate",
                "inputs": [{"role": "rtl", "path": str(dut), "sha256": self.dut_digest}],
                "stages": [{"name": "simulate", "log": str(log), "returncode": 0,
                            "success": False, "timed_out": False, **metadata}],
                "artifacts": {}, "result_file": str(workdir / "result.json"),
                "error": "simulation failed"}

    def test_causal_diagnostic_scanned_before_truncation_survives(self):
        report = self.build_report()
        log_text = Path(report["stages"][0]["log"]).read_text(encoding="utf-8")
        self.assertIn("TRUNCATED", log_text)
        self.assertNotIn("FATAL: mid-log cause", log_text,
                         "the retained window should have dropped the middle FATAL")
        exported = protocol.export_report(report, self.root / "bundle")
        imported = protocol.import_report(exported, self.root / "bundle",
                                          [{"role": "rtl", "path": str(self.root / "dut.v"),
                                            "sha256": self.dut_digest}])
        stage = imported["stages"][0]
        self.assertEqual(stage["first_error"]["text"], "FATAL: mid-log cause")
        self.assertEqual(stage["first_check"]["text"], CHECK_LINE)
        self.assertTrue(stage["marker_found"])
        self.assertTrue(stage["log_truncated"])
        self.assertGreater(stage["original_log_bytes"], 2000)

    def test_retained_log_alone_cannot_recover_the_cause(self):
        """The pre-truncation metadata is authoritative; re-scanning the window loses the cause."""
        report = self.build_report()
        exported = protocol.export_report(report, self.root / "bundle")
        imported = protocol.import_report(exported, self.root / "bundle",
                                          [{"role": "rtl", "path": str(self.root / "dut.v"),
                                            "sha256": self.dut_digest}])
        retained = Path(imported["stages"][0]["log"]).read_text(encoding="utf-8")
        self.assertNotIn("FATAL: mid-log cause", retained)
        self.assertEqual(imported["stages"][0]["first_error"]["text"], "FATAL: mid-log cause")
        self.assertEqual(imported["stages"][0]["retained_byte_intervals"][1][1],
                         imported["stages"][0]["original_log_bytes"])


if __name__ == "__main__":
    unittest.main()


class RealConfigHarness(unittest.TestCase):
    """Attribution against the real frozen configuration identity."""

    CONFIG_PATH = (Path(__file__).resolve().parents[2]
                   / "tests/fixtures/testbench_config/positive/t05_properties/config.json")

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.counter = iter(range(1, 100000))
        self.config = json.loads(self.CONFIG_PATH.read_text(encoding="utf-8"))
        self.design_top = self.config["interface"]["design_top"]
        self.source = self.root / "dut.sv"
        self.source.write_text(f"module {self.design_top}; endmodule\n", encoding="utf-8")
        self.sv = self.root / "tb_fodex.sv"
        self.sv.write_text(f"module tb_fodex; {self.design_top} dut(); endmodule\n",
                           encoding="utf-8")
        self.config_bytes = self.CONFIG_PATH.read_bytes()
        self.artifact = TestbenchArtifact(
            self.sv, hashlib.sha256(self.sv.read_bytes()).hexdigest(), (), origin="model",
            method="configured", config_path=self.CONFIG_PATH,
            config_sha256="a" * 64,
            config_file_sha256=hashlib.sha256(self.config_bytes).hexdigest(),
            max_log_bytes=1_000_000)

    def report(self, *, name="simulate", logs=None, metadata=None, success=False):
        evidence = self.root / f"ev-{next(self.counter)}"
        evidence.mkdir()
        stages = []
        for index, stage in enumerate(STAGES):
            log = evidence / f"{stage}.console.log"
            log.write_text((logs or {}).get(stage, "ok\n"), encoding="utf-8")
            record = {"name": stage, "log": str(log), "returncode": 0,
                      "success": success if stage == name else True,
                      "timed_out": False, "cleanup_error": None, "marker_found": True,
                      "missing_artifacts": []}
            if stage == name and metadata:
                record.update(metadata)
            stages.append(record)
        (evidence / "result.json").write_text(json.dumps({"placeholder": True}),
                                             encoding="utf-8")
        return {"schema_version": 1, "success": success, "status": "failed",
                "workdir": str(evidence), "current_stage": name, "top": self.design_top,
                "part": "test-part",
                "inputs": [{"role": "rtl", "name": "rtl_0.sv",
                            "sha256": hashlib.sha256(self.source.read_bytes()).hexdigest()}],
                "stages": stages, "artifacts": {},
                "result_file": str(evidence / "result.json"), "error": ""}

    def verify(self, report):
        return verify_selftest(self.source, testbench=self.artifact, top=self.design_top,
                               timeout=60.0, run_design=lambda **kwargs: report,
                               check_availability=lambda: ToolResult("passed", "available"))

    def observation(self, result, report):
        from agent.solver.stages import verification_observation
        return verification_observation("attempt_001", "sha256:" + "0" * 64, result,
                                        plan_id="sha256:0000000000000000",
                                        source=self.source.read_text(encoding="utf-8"))


class CheckIdentityTests(RealConfigHarness):
    """F1: an unknown or mismatched check id is not evidence about the candidate."""

    def line(self, check_id, requirement_id, expected="3'h5", actual="3'h6"):
        return (f"FODEX_CHECK id={check_id} req={requirement_id} cycle=3 compare_cycle=4 "
                f"port=q time=35000 expected={expected} actual={actual}\n")

    def assert_not_candidate(self, result, observation, label):
        self.assertEqual(result.status, "unknown", label)
        self.assertFalse(result.retryable, label)
        self.assertNotEqual(observation["cause"]["owner"], "candidate", label)
        self.assertFalse(observation["cause"]["actionable"], label)

    def test_valid_check_id_and_requirement_is_a_candidate_mismatch(self):
        report = self.report(logs={"simulate": self.line("equal_q", "R2")})
        result = self.verify(report)
        observation = self.observation(result, report)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(observation["cause"]["owner"], "candidate")
        failure = result.evidence["check_failures"][0]
        self.assertEqual(failure["expected"], "3'h5")
        self.assertEqual(failure["actual"], "3'h6")
        self.assertTrue(failure["requirement_quotes"], "prompt quote was dropped")

    def test_unknown_check_id_is_not_attributed_to_the_candidate(self):
        report = self.report(logs={"simulate": self.line("ghost_check", "R2")})
        result = self.verify(report)
        self.assert_not_candidate(result, self.observation(result, report), "unknown check id")

    def test_unknown_requirement_id_is_not_attributed_to_the_candidate(self):
        report = self.report(logs={"simulate": self.line("equal_q", "R9")})
        result = self.verify(report)
        self.assert_not_candidate(result, self.observation(result, report), "unknown requirement")

    def test_known_check_attached_to_a_different_requirement_is_not_candidate_evidence(self):
        """R1 exists but is structural, so no check may legitimately cite it."""
        report = self.report(logs={"simulate": self.line("equal_q", "R1")})
        result = self.verify(report)
        self.assert_not_candidate(result, self.observation(result, report), "mismatched pair")

    def test_missing_identity_fields_are_not_candidate_evidence(self):
        report = self.report(logs={"simulate": "FODEX_CHECK id=equal_q port=q\n"})
        result = self.verify(report)
        self.assert_not_candidate(result, self.observation(result, report), "missing fields")


class TruncatedMetadataTests(RealConfigHarness):
    """F2: pre-truncation metadata must reach the repair context, not just the transport."""

    CHECK_TEXT = ("Fatal: FODEX_CHECK id=equal_q req=R2 cycle=3 compare_cycle=4 port=q "
                  "time=35000 expected=3'h5 actual='h6")

    def metadata(self, text, line_number=7):
        return {"first_check": {"line": line_number, "text": text},
                "log_truncated": True, "original_log_bytes": 4096,
                "retained_byte_intervals": [[0, 900], [3196, 4096]]}

    def test_mid_log_check_recovered_from_metadata_stays_repairable(self):
        report = self.report(logs={"simulate": "[FODEX LOG TRUNCATED]\n"},
                             metadata=self.metadata(self.CHECK_TEXT))
        result = self.verify(report)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        observation = self.observation(result, report)
        self.assertEqual(observation["cause"]["owner"], "candidate")
        self.assertTrue(observation["diagnostic"]["expected"], "expected value was lost")
        self.assertTrue(observation["diagnostic"]["actual"], "actual value was lost")
        self.assertIn("R2", observation["diagnostic"]["requirement_ids"])

    def test_metadata_line_number_and_log_reference_are_preserved(self):
        report = self.report(logs={"simulate": "[FODEX LOG TRUNCATED]\n"},
                             metadata=self.metadata(self.CHECK_TEXT, line_number=42))
        result = self.verify(report)
        failure = result.evidence["check_failures"][0]
        self.assertEqual(failure["source_line"], 42)
        self.assertTrue(failure["log_ref"])

    def test_mid_log_license_failure_is_never_the_candidate(self):
        report = self.report(logs={"simulate": "[FODEX LOG TRUNCATED]\n"},
                             metadata=self.metadata("ERROR: license checkout failed"))
        result = self.verify(report)
        observation = self.observation(result, report)
        self.assertNotEqual(result.status, "failed")
        self.assertNotEqual(observation["cause"]["owner"], "candidate")

    def test_truncated_license_error_remains_an_environment_failure(self):
        report = self.report(
            logs={"simulate": "[FODEX LOG TRUNCATED]\n"},
            metadata={"first_error": {"line": 42, "text": "ERROR: license checkout failed"},
                      "log_truncated": True})
        result = self.verify(report)
        self.assertEqual(result.status, "unavailable")
        self.assertFalse(result.retryable)
        observation = self.observation(result, report)
        self.assertEqual(observation["cause"]["owner"], "license")

    def test_bundle_round_trip_into_observation_keeps_the_finding(self):
        """export -> import -> verify_selftest -> verification_observation, end to end."""
        report = self.report(logs={"simulate": "[FODEX LOG TRUNCATED]\n"},
                             metadata=self.metadata(self.CHECK_TEXT))
        dut = self.root / "dut.sv"
        exported = protocol.export_report(report, self.root / "bundle")
        imported = protocol.import_report(
            exported, self.root / "bundle",
            [{"role": "rtl", "path": str(dut),
              "sha256": hashlib.sha256(dut.read_bytes()).hexdigest()}])
        result = self.verify(imported)
        self.assertEqual(result.status, "failed", "the finding was lost across the bundle")
        observation = self.observation(result, imported)
        self.assertEqual(observation["cause"]["owner"], "candidate")
        self.assertEqual(observation["diagnostic"]["expected"], "3'h5")
        self.assertEqual(observation["diagnostic"]["actual"], "'h6")
        self.assertIn("R2", observation["diagnostic"]["requirement_ids"])


class StageAttributionTests(RealConfigHarness):
    """F3: a proven DUT compile error must stay repairable; a TB error must not be."""

    DUT_COMPILE = ("ERROR [VRFC 10-1412]: near character: identifier is not declared"
                   " [rtl_0.sv:4]\n")
    TB_COMPILE = "ERROR [VRFC 10-641]: near character: syntax error [tb_0.sv:12]\n"

    def test_a_valid_finding_does_not_override_a_refused_finding(self):
        line = ("Fatal: FODEX_CHECK id=equal_q req=R2 cycle=3 compare_cycle=4 port=q "
                "time=35000 expected=5 actual=6")
        report = self.report(logs={"simulate": line + "\n"
                                   + line.replace("id=equal_q", "id=ghost") + "\n"})
        result = self.verify(report)
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.retryable)
        self.assertEqual(self.observation(result, report)["cause"]["owner"], "testbench")
        self.assertEqual(result.evidence["refused_findings"][0]["reason"], "unknown_check_id")

    def test_unrelated_info_files_do_not_change_dut_error_ownership(self):
        report = self.report(name="compile", logs={
            "compile": "INFO: Parsing SystemVerilog file tb_0.sv\n" + self.DUT_COMPILE})
        result = self.verify(report)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(self.observation(result, report)["cause"]["owner"], "candidate")

    def test_info_only_rtl_file_does_not_make_an_unlocated_error_actionable(self):
        report = self.report(name="compile", logs={
            "compile": "INFO: Parsing SystemVerilog file rtl_0.sv\nERROR: tool stopped\n"})
        result = self.verify(report)
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.retryable)

    def test_proven_dut_compile_error_is_a_candidate_failure(self):
        report = self.report(name="compile", logs={"compile": self.DUT_COMPILE})
        result = self.verify(report)
        observation = self.observation(result, report)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(observation["cause"]["owner"], "candidate")

    def test_generated_testbench_compile_error_belongs_to_the_tool(self):
        report = self.report(name="compile", logs={"compile": self.TB_COMPILE})
        result = self.verify(report)
        observation = self.observation(result, report)
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.retryable)
        self.assertNotEqual(observation["cause"]["owner"], "candidate")

    def test_ambiguous_compile_error_is_not_guessed_as_candidate(self):
        report = self.report(name="compile", logs={"compile": "ERROR: something odd\n"})
        result = self.verify(report)
        observation = self.observation(result, report)
        self.assertEqual(result.status, "unknown")
        self.assertNotEqual(observation["cause"]["owner"], "candidate")

    def test_missing_marker_in_simulate_without_causality_is_unknown(self):
        report = self.report(name="simulate", logs={"simulate": "simulation ended silently\n"})
        result = self.verify(report)
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.retryable)

    def test_synthesize_stage_error_uses_existing_diagnostics(self):
        report = self.report(name="synthesize",
                             logs={"synthesize": "ERROR: [Synth 8-3307] no cells found"
                                                 " [rtl_0.sv:2]\n"})
        result = self.verify(report)
        observation = self.observation(result, report)
        self.assertEqual(result.status, "failed")
        self.assertEqual(observation["cause"]["owner"], "candidate")
