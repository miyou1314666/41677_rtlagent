"""Real compiler and runtime knowledge routing for misplaced literal signs."""

from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest

from agent.context.experience import DEFAULT_CATALOGS, catalog_snapshot
from agent.context.prompts import build_messages
from agent.solver.stages import error_guidance, static_observation
from agent.tools.slang import check_source
from agent.tools.types import ToolResult


LESSON = "slang-sized-literal-negative-sign"


@unittest.skipUnless(os.environ.get("FODEX_TEST_STATIC_PYTHON"), "Real pyslang not configured")
class NegativeLiteralKnowledgeTests(unittest.TestCase):
    def check(self, source):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.sv"
            path.write_text(source, encoding="utf-8")
            return check_source(path, top="TopModule", timeout=10,
                                python=os.environ["FODEX_TEST_STATIC_PYTHON"])

    def observation(self, source):
        result = self.check(source)
        return result, static_observation(
            "attempt_001", result.evidence["source_sha256"],
            ToolResult("passed", "source support checked"), None,
            semantic_results=(("slang", result),), source=source)

    def test_sign_correction_compiles_across_widths_and_bases(self):
        for bad, good in [("5'sd-8", "-5'sd8"), ("9'sh-20", "-9'sh20"),
                          ("6'sb-101", "-6'sb101")]:
            source = f"module TopModule(output wire signed [15:0] y); assign y={bad}; endmodule"
            with self.subTest(literal=bad):
                failed = self.check(source)
                self.assertEqual(failed.status, "failed")
                self.assertIn("DiagCode(ExpectedVectorDigits)", failed.summary)
                self.assertEqual(self.check(source.replace(bad, good)).status, "passed")

    def test_real_diagnostic_reaches_repair_input_with_conditional_instruction(self):
        source = "module TopModule(output wire signed [7:0] y); assign y=7'sd-12; endmodule"
        result, observation = self.observation(source)
        self.assertEqual(result.status, "failed")
        catalog, snapshot = catalog_snapshot(DEFAULT_CATALOGS)
        guidance = error_guidance(observation, {}, catalog, snapshot)
        self.assertTrue(any(LESSON in item["memory_ids"] for item in guidance["guidance"]))
        bundle = build_messages("Produce signed minus twelve.", "", source, "", 60000,
                                repair_response=True, observation=observation, guidance=guidance)
        text = "\n".join(message["content"] for message in bundle.messages)
        self.assertIn("5'sd-8 becomes -5'sd8", text)
        self.assertIn("Keep the original width, base, signed marker and digits", text)
        self.assertIn("Locate the minus sign after the base marker", text)
        self.assertNotIn("Prob051", text)
        self.assertNotIn("test_negative_literal_knowledge.py", text)
        plain = build_messages("Produce signed minus twelve.", "", source, "", 60000,
                               repair_response=True, observation=observation)
        self.assertNotIn("5'sd-8 becomes -5'sd8", str(plain.messages))

        for mutation in ("owner", "stage", "diagnostic", "tool"):
            changed = deepcopy(observation)
            if mutation == "owner":
                changed["cause"]["owner"] = "environment"
            elif mutation == "stage":
                changed.pop("gates")
                changed["stages"] = [{"name": "simulate", "outcome": "failed"}]
            elif mutation == "tool":
                changed["producer"]["tool"] = "other"
            else:
                for gate in changed["gates"]:
                    if gate["status"] == "failed":
                        gate["summary"] = "pyslang DiagCode(ExpectedToken): expected 'end'"
            with self.subTest(mutation=mutation):
                routed = error_guidance(changed, {}, catalog, snapshot)
                self.assertFalse(any(LESSON in item["memory_ids"]
                                     for item in routed["guidance"]))
