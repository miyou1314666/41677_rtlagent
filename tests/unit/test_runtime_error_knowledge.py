"""Exercise shipped error knowledge through the real retrieval/prompt path."""

from copy import deepcopy
from pathlib import Path
import shutil
import tempfile
import unittest

from agent.context.experience import DEFAULT_CATALOGS, catalog_snapshot
from agent.context.prompts import build_messages
from agent.solver.stages import error_guidance, static_observation, verification_observation
from agent.tools.rtl import check_interface
from agent.tools.types import ToolResult
from agent.tools.vivado.candidate import diagnostic_record
from scripts.experience_catalog import sync_reviewed_error_seeds


ROOT = Path(__file__).resolve().parents[2]


class RuntimeErrorKnowledgeTests(unittest.TestCase):
    def ansi_observations(self):
        source = (ROOT / "tests/fixtures/runtime_error_experience/ansi_failed.sv").read_text()
        interface = "module ansi_fixture(input clk, input d, output q);"
        static = static_observation("attempt_001", "a" * 64,
                                    ToolResult("passed", "standalone"),
                                    check_interface(source, "", interface, "ansi_fixture"),
                                    source=source)
        diagnostic = diagnostic_record(
            "ERROR: [VRFC 10-9336] redeclaration of ANSI port 'q' is not allowed [source.sv:2]",
            stage="compile")
        compiled = verification_observation("attempt_001", "a" * 64, ToolResult(
            "failed", diagnostic["summary"], True, {"report": {
                "diagnostic": diagnostic, "vivado_version": "2026.1",
                "stages": [{"name": "compile", "success": False}]}}), source=source)
        return source, interface, (static, compiled)

    def test_shipped_ansi_lesson_reaches_prompt_from_both_real_diagnostic_paths(self):
        catalog, snapshot = catalog_snapshot(DEFAULT_CATALOGS)
        source, interface, observations = self.ansi_observations()
        for observation in observations:
            with self.subTest(producer=observation["producer"]):
                guidance = error_guidance(observation, {}, catalog, snapshot)
                self.assertEqual(len(guidance["guidance"]), 1)
                lesson = guidance["guidance"][0]
                self.assertEqual(lesson["memory_ids"], ["ansi-port-redeclaration"])
                bundle = build_messages("Implement a clocked data register.", interface,
                                        source, "", 60000, repair_response=True,
                                        observation=observation, guidance=guidance)
                self.assertIn("declare reg/logic once", bundle.messages[1]["content"])
                self.assertIn("without adding a register stage", bundle.messages[1]["content"])
                self.assertNotIn("Prob094", bundle.messages[1]["content"])
                self.assertNotIn("ansi_review.json", bundle.messages[1]["content"])

    def test_ansi_lesson_excludes_wrong_owner_stage_version_and_unrelated_error(self):
        catalog, snapshot = catalog_snapshot(DEFAULT_CATALOGS)
        _, _, observations = self.ansi_observations()
        for original in observations:
            for mutation in ("owner", "actionable", "version", "stage", "construct", "message"):
                obs = deepcopy(original)
                if mutation == "owner":
                    obs["cause"]["owner"] = "environment"
                elif mutation == "actionable":
                    obs["cause"]["actionable"] = False
                elif mutation == "version":
                    obs["producer"]["version"] = "unknown"
                elif mutation == "stage":
                    obs.pop("gates", None)
                    obs["stages"] = [{"name": "simulate", "outcome": "failed",
                                      "diagnostic_codes": ["[VRFC 10-9336]"]}]
                elif mutation == "construct":
                    obs["rtl_constructs"] = []
                elif "gates" in obs:
                    obs["gates"][-1]["summary"] = "Required module is missing"
                else:
                    obs["diagnostic"]["summary"] = "syntax error"
                    obs["stages"][0]["diagnostic_codes"] = ["[VRFC 10-4982]"]
                with self.subTest(producer=original["producer"], mutation=mutation):
                    guidance = error_guidance(obs, {}, catalog, snapshot)
                    self.assertFalse(any("ansi-port-redeclaration" in g["memory_ids"]
                                         for g in guidance["guidance"]))

    def observation(self):
        return {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax", "sequential_logic"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "syntax error near declaration"},
        }

    def test_shipped_lesson_reaches_repair_request_and_matches_seed(self):
        catalog, snapshot = catalog_snapshot(DEFAULT_CATALOGS)
        observation = self.observation()
        guidance = error_guidance(observation, {}, catalog, snapshot)
        item = next(g for g in guidance["guidance"]
                    if "vivado-candidate-declaration-syntax" in g["memory_ids"])
        self.assertTrue(any("a branch that holds state" in a
                            for a in item["corrective_actions"]))
        bundle = build_messages(
            "Implement module Demo(input clk, output y).", "",
            "module Demo(input clk, output y); assign y=1'b0; endmodule\n",
            "", 60000, repair_response=True, observation=observation,
            guidance=guidance)
        self.assertIn("a branch that holds state", bundle.messages[1]["content"])
        self.assertIn("Do not preserve parent behavior", bundle.messages[1]["content"])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sources = tuple(root / f"catalog-{i}.json" for i in range(2))
            for source, target in zip(DEFAULT_CATALOGS, sources):
                shutil.copy2(source, target)
            result = sync_reviewed_error_seeds(
                history_root=root / "history", sources=sources,
                manifest_path=ROOT / "scripts/runtime_error_experience_seeds.json",
                repository_root=ROOT)
            self.assertEqual(result["status"], "no_change")

    def test_shipped_lesson_stays_outside_unrelated_failures(self):
        catalog, snapshot = catalog_snapshot(DEFAULT_CATALOGS)
        for field, value in (("owner", "environment"), ("stage", "simulate"),
                             ("version", "2025.1"), ("constructs", [])):
            with self.subTest(field=field):
                obs = deepcopy(self.observation())
                if field == "owner":
                    obs["cause"]["owner"] = value
                elif field == "stage":
                    obs["stages"][0]["name"] = value
                elif field == "version":
                    obs["producer"]["version"] = value
                else:
                    obs["rtl_constructs"] = value
                result = error_guidance(obs, {}, catalog, snapshot)
                self.assertFalse(any("vivado-candidate-declaration-syntax" in g["memory_ids"]
                                     for g in result["guidance"]))
