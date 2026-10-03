"""Route contracts and execution without development documentation or live tools."""

from dataclasses import replace
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agent.context.runtime_skills import RUNTIME_SKILL_IDS
from agent.solver.routing import ROUTES, next_stage


class RoutingTests(unittest.TestCase):
    def test_skill_names_and_destinations_resolve(self):
        self.assertEqual({route.skill for route in ROUTES.values()}, set(RUNTIME_SKILL_IDS))
        for route in ROUTES.values():
            self.assertTrue(set(route.transitions.values()) <= set(ROUTES) | {"complete"})
            self.assertIn(route.fallback, set(ROUTES) | {"complete"})
        self.assertEqual({key for key, route in ROUTES.items() if route.execution == "model"},
                         {"candidate_generation", "candidate_repair"})
        with self.assertRaisesRegex(ValueError, "outside the solve loop"):
            next_stage("experience_promotion", {"status": "promoted"})

    def test_each_handoff_keeps_its_existing_result_field(self):
        self.assertEqual(next_stage("static_check", {"status": "passed"}), "vivado_verification")
        self.assertEqual(next_stage("static_check", {"outcome": "passed"}), "candidate_selection")
        self.assertEqual(next_stage("vivado_verification", {"outcome": "passed"}), "candidate_selection")
        cause = {"owner": "candidate", "actionable": True, "retryable": True}
        budget = {"round_number": 1, "round_limit": 3, "remaining_s": 10}
        self.assertEqual(next_stage("vivado_verification", {"outcome": "failed", "cause": cause},
                                    **budget), "error_memory_retrieval")
        self.assertEqual(next_stage("vivado_verification", {"status": "failed", "cause": cause},
                                    **budget), "candidate_selection")
        for stage, value in (("candidate_generation", "generated"), ("candidate_repair", "repaired")):
            self.assertEqual(next_stage(stage, {"status": value}), "static_check")
        for status in ("matched", "empty"):
            self.assertEqual(next_stage("design_memory_retrieval", {"status": status}),
                             "candidate_generation")
            self.assertEqual(next_stage("error_memory_retrieval", {"status": status}),
                             "candidate_repair")

    def test_repair_requires_code_error_and_both_budgets(self):
        for stage, field in (("static_check", "status"), ("vivado_verification", "outcome")):
            for owner, actionable, retryable, round_number, remaining_s in (
                    ("environment", True, True, 1, 10),
                    ("testbench", True, True, 1, 10),
                    ("candidate", False, True, 1, 10),
                    ("candidate", True, False, 1, 10),
                    ("candidate", True, True, 3, 10),
                    ("candidate", True, True, 1, 0)):
                with self.subTest(stage=stage, owner=owner, round=round_number, time=remaining_s):
                    observation = {field: "failed", "cause": {
                        "owner": owner, "actionable": actionable, "retryable": retryable}}
                    self.assertEqual(next_stage(stage, observation, round_number=round_number,
                                                round_limit=3, remaining_s=remaining_s),
                                     "candidate_selection")

    def test_runtime_reads_transition_table_before_running_verifier(self):
        # A changed route must affect execution, not just the trace label.
        from tests.unit.test_runtime import RuntimeTests, GOOD
        runner = RuntimeTests()
        self.addCleanup(runner.doCleanups)
        routes = {**ROUTES, "static_check": replace(
            ROUTES["static_check"], transitions={"passed": "candidate_selection"})}
        with patch("agent.solver.routing.ROUTES", routes):
            result, output, model, calls, _ = runner.run_solve([GOOD], [])
        self.assertFalse(calls)
        self.assertEqual(len(model.contexts), 1)
        self.assertIsNone(result["selected_attempt"])
        self.assertEqual(output.read("solution.v"), "")

    def test_generation_and_repair_work_without_docs(self):
        root = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            for folder in ("agent", "skill"):
                shutil.copytree(root / folder, target / folder,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            (target / "tests/unit").mkdir(parents=True)
            for name in ("tests/__init__.py", "tests/unit/__init__.py", "tests/unit/test_runtime.py"):
                shutil.copy2(root / name, target / name)
            self.assertFalse((target / "docs").exists())
            env = {key: value for key, value in os.environ.items()
                   if key not in ("PYTHONPATH", "PYTHONHOME")}
            result = subprocess.run([
                sys.executable, "-X", "utf8", "-B", "-m", "unittest",
                "tests.unit.test_runtime.RuntimeTests.test_three_rounds_route_generation_then_two_repairs",
            ], cwd=target, env=env, capture_output=True, text=True, encoding="utf-8", timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
