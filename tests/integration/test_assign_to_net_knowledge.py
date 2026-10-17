"""Opt-in real slang diagnostics through the shipped repair knowledge path."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest

from agent.context.experience import DEFAULT_CATALOGS, catalog_snapshot
from agent.context.prompts import build_messages
from agent.solver.stages import error_guidance, static_observation, verification_observation
from agent.tools.slang import check_source
from agent.tools.types import ToolResult
from agent.tools.vivado.candidate import diagnostic_record

LESSON = "procedural-assignment-variable-target"


@unittest.skipUnless(os.environ.get("FODEX_TEST_STATIC_PYTHON"), "Real pyslang not configured")
class AssignToNetKnowledgeTests(unittest.TestCase):
    def check(self, source):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.sv"
            path.write_text(source, encoding="utf-8")
            return check_source(path, top="TopModule", timeout=10,
                                python=os.environ["FODEX_TEST_STATIC_PYTHON"])

    def test_real_compiler_repair_guidance_and_exclusions(self):
        catalog, snapshot = catalog_snapshot(DEFAULT_CATALOGS)
        for body in ("always @(*) y = a;", "always @(posedge clk) y <= a;"):
            source = ("module TopModule(input clk, input [4:0] a, "
                      "output wire [4:0] y); " + body + " endmodule")
            failed = self.check(source)
            self.assertEqual(failed.status, "failed")
            self.assertIn("DiagCode(AssignToNet)", failed.summary)
            fixed = source.replace("output wire", "output logic")
            self.assertEqual(self.check(fixed).status, "passed")
            observation = static_observation(
                "attempt_001", failed.evidence["source_sha256"],
                ToolResult("passed", "standalone"), None,
                semantic_results=(("slang", failed),), source=source)
            guidance = error_guidance(observation, {}, catalog, snapshot)
            self.assertIn(LESSON, [i for g in guidance["guidance"] for i in g["memory_ids"]])
            bundle = build_messages("Preserve the specified data path.", "", source, "",
                                    60000, repair_response=True,
                                    observation=observation, guidance=guidance)
            self.assertIn("If the interface requires a net port", str(bundle.messages))
            self.assertIn("Do not replace sequential storage", str(bundle.messages))
            plain = build_messages("Preserve the specified data path.", "", source, "",
                                   60000, repair_response=True, observation=observation)
            self.assertNotIn("If the interface requires a net port", str(plain.messages))
            for mutation in ("owner", "version", "tool", "construct", "diagnostic", "actionable", "stage"):
                obs = deepcopy(observation)
                if mutation == "owner":
                    obs["cause"]["owner"] = "environment"
                elif mutation == "actionable":
                    obs["cause"]["actionable"] = False
                elif mutation in ("tool", "version"):
                    obs["producer"][mutation] = "unknown"
                elif mutation == "construct":
                    obs["rtl_constructs"] = []
                elif mutation == "stage":
                    obs.pop("gates")
                    obs["stages"] = [{"name": "simulate", "outcome": "failed"}]
                else:
                    for gate in obs["gates"]:
                        if gate["status"] == "failed":
                            gate["summary"] = "pyslang DiagCode(ExpectedToken): expected ';'"
                with self.subTest(body=body, mutation=mutation):
                    result = error_guidance(obs, {}, catalog, snapshot)
                    self.assertNotIn(LESSON, [i for g in result["guidance"] for i in g["memory_ids"]])

        valid_net = "module TopModule(input a, output wire y); assign y=a; endmodule"
        self.assertEqual(self.check(valid_net).status, "passed")

    def test_existing_vivado_match_is_preserved(self):
        source = "module TopModule(input a, output wire y); always @(*) y=a; endmodule"
        diagnostic = diagnostic_record(
            "ERROR: [VRFC 10-1280] procedural assignment to a non-register y [source.sv:1]",
            stage="compile")
        obs = verification_observation("attempt_001", "a" * 64, ToolResult(
            "failed", diagnostic["summary"], True, {"report": {
                "diagnostic": diagnostic, "vivado_version": "2026.1",
                "stages": [{"name": "compile", "success": False}]}}), source=source)
        catalog, snapshot = catalog_snapshot(DEFAULT_CATALOGS)
        result = error_guidance(obs, {}, catalog, snapshot)
        self.assertIn(LESSON, [i for g in result["guidance"] for i in g["memory_ids"]])
