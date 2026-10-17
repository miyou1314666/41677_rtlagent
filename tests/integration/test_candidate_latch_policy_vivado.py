"""Opt-in real DUT-only synthesis policy controls; no model calls."""

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from agent.models.base import Completion
from agent.run.artifacts import RunArtifacts
from agent.run.events import Events
from agent.run.workspace import Workspace
from agent.solver.runtime import Limits, Runtime
from agent.tools.vivado.candidate import verify_candidate
from scripts.incident_memory import remember_failure


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests/fixtures/ablation_judge_vivado/saturating_count_latch_mutant.sv"
LATCH = ("module TopModule(input logic gate, input logic [7:0] data, "
         "output logic [7:0] q); always_latch if (gate) q = data; endmodule\n")


@unittest.skipUnless(os.environ.get("FODEX_TEST_VIVADO_ROOT"),
                     "Set FODEX_TEST_VIVADO_ROOT to run real candidate policy controls")
class CandidateLatchPolicyVivadoTests(unittest.TestCase):
    def execute(self, source, *, allow_latches=False, expected_failure=False):
        base = Path(os.environ.get("FODEX_TEST_ARTIFACT_ROOT", tempfile.gettempdir())).resolve()
        self.assertFalse(base.is_relative_to(ROOT))
        base.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="candidate-latch-policy-", dir=base))
        # Runtime report binding uses the immutable candidate's exact bytes.
        # Rewriting it on Windows would translate LF to CRLF before verification.
        rtl = source if isinstance(source, Path) else work / "dut.sv"
        if not isinstance(source, Path):
            rtl.write_text(source, encoding="utf-8")
        result = verify_candidate(
            rtl, top="TopModule", timeout=int(os.environ.get("FODEX_TEST_VIVADO_TIMEOUT", "180")),
            part=os.environ.get("FODEX_TEST_VIVADO_PART", "xczu3eg-sbva484-1-e"),
            required_version="2026.1", vivado_root=os.environ["FODEX_TEST_VIVADO_ROOT"],
            scratch=work / "eda", allow_latches=allow_latches)
        report = result.evidence["report"]
        report["test_context"] = {"test_id": self.id(),
                                  "intentional_fault_injection": expected_failure}
        remember_failure(report)
        print(f"\n{self.id()}: {report['result_file']}", flush=True)
        self.assertEqual(report["policy"], {"allow_latches": allow_latches})
        return result, report

    def assert_rejected_latches(self, result, report):
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertIn("Latches require explicit design review", result.summary)
        self.assertEqual(report["current_stage"], "synthesize")
        self.assertIsNone(report["official_level"])
        incident_path = Path(report["error_memory"]["incident"])
        incident = json.loads(incident_path.read_text(encoding="utf-8"))
        incident["resolution_status"] = "expected_fault_injection"
        incident["classification_evidence"] = (
            f"{self.id()} verified actual DUT compile/elaboration followed by latch rejection: "
            + report["result_file"])
        incident_path.write_text(json.dumps(incident, indent=2), encoding="utf-8")

    def test_missing_saturation_hold_is_rejected_by_real_dut_synthesis(self):
        result, report = self.execute(FIXTURE.read_text(encoding="utf-8"), expected_failure=True)
        self.assert_rejected_latches(result, report)

    def test_explicit_combinational_hold_default_passes_real_dut_synthesis(self):
        source = FIXTURE.read_text(encoding="utf-8")
        source = source.replace("    always_comb begin\n", "    always_comb begin\n"
                                "        next_count = count;\n", 1)
        result, report = self.execute(source)
        self.assertEqual(result.status, "passed", result.summary)
        self.assertTrue(report["success"])
        self.assertEqual([stage["name"] for stage in report["stages"]],
                         ["preflight", "compile", "elaborate", "synthesize"])

    def test_explicit_public_latch_requirement_is_still_supported(self):
        result, report = self.execute(LATCH, allow_latches=True)
        self.assertEqual(result.status, "passed", result.summary)
        self.assertTrue(report["success"])

    def test_latch_without_an_explicit_exception_is_rejected(self):
        result, report = self.execute(LATCH, expected_failure=True)
        self.assert_rejected_latches(result, report)

    def test_public_qualified_latch_contract_reaches_real_verifier_in_both_arms(self):
        source = (ROOT / "tests/fixtures/ablation_judge_vivado/transparent_async_reset_latch.sv").read_text(
            encoding="utf-8")
        interface = ("module TopModule(input logic rst_n, input logic gate, "
                     "input logic [7:0] d, output logic [7:0] q);")
        prompt = ("Implement an active-high transparent eight-bit latch with an active-low "
                  "asynchronous reset. While rst_n is zero, q must immediately clear. "
                  "While gate is high q follows d; otherwise q retains its last value. "
                  "Implement level-sensitive storage, not an edge-triggered flip-flop.")
        base = Path(os.environ.get("FODEX_TEST_ARTIFACT_ROOT", tempfile.gettempdir())).resolve()
        self.assertFalse(base.is_relative_to(ROOT))
        base.mkdir(parents=True, exist_ok=True)
        for skills_enabled in (False, True):
            with self.subTest(skills_enabled=skills_enabled):
                root = Path(tempfile.mkdtemp(prefix="public-latch-runtime-", dir=base))
                calls = []
                def verify(path, **kwargs):
                    calls.append(kwargs)
                    result, report = self.execute(
                        path,
                        allow_latches=kwargs.get("allow_latches", False))
                    self.assertTrue(report["success"], result.summary)
                    self.assertEqual(result.status, "passed", result.summary)
                    self.assertTrue(report["policy"]["allow_latches"])
                    return result
                model = Mock()
                model.name = "archived-candidate-replay-no-network"
                model.complete.return_value = Completion(source, model.name, "stop", 0, 0)
                events = Events(root / "trace.jsonl")
                try:
                    result = Runtime(model, verify, Limits(rounds=1), selftest_mode="off",
                                     skills_enabled=skills_enabled).solve(
                        prompt=prompt, interface=interface, output=Workspace(root), events=events,
                        archive=RunArtifacts(root / "runs", "public-latch", {"problem": prompt}))
                finally:
                    events.close()
                self.assertEqual(len(calls), 1)
                self.assertIs(calls[0].get("allow_latches"), True)
                self.assertEqual(result["stop_reason"], "checks_passed")
                self.assertTrue((root / "solution.v").read_text(encoding="utf-8").strip())
