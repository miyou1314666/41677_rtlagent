"""Route contracts and execution without development documentation or live tools."""

from dataclasses import replace
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from agent.context.runtime_skills import MODEL_EXECUTION_SKILL_IDS, RUNTIME_SKILL_IDS
from agent.solver.routing import ROUTES, next_stage


class RoutingTests(unittest.TestCase):
    def test_execution_mismatch_is_rejected_before_loading_skills(self):
        from tests.unit.test_runtime import RuntimeTests
        for stage, route in ROUTES.items():
            for execution in ({"host", "model", "external", "invalid"} - {route.execution}):
                with self.subTest(stage=stage, execution=execution):
                    runner = RuntimeTests()
                    self.addCleanup(runner.doCleanups)
                    routes = {**ROUTES, stage: replace(route, execution=execution)}
                    with patch("agent.solver.routing.ROUTES", routes), patch(
                            "agent.solver.runtime.RuntimeSkillCatalog.load") as load:
                        with self.assertRaisesRegex(ValueError, f"Invalid execution for {stage}:"):
                            runner.run_solve([], [])
                        load.assert_not_called()

    def test_default_routes_follow_stage_contracts(self):
        self.assertEqual(
            {route.skill for route in ROUTES.values() if route.execution == "model" and route.skill},
            set(MODEL_EXECUTION_SKILL_IDS),
        )
        cases = {
            "initialized": ("status", {"ready": "problem_decomposition", "blocked": "candidate_selection"}),
            "problem_decomposition": ("status", {
                "ready": "design_memory_retrieval", "ready_with_assumptions": "design_memory_retrieval",
                "blocked": "candidate_selection"}),
            "design_memory_retrieval": ("status", {
                "matched": "candidate_generation", "empty": "candidate_generation",
                "skipped": "candidate_generation",
                "unavailable": "candidate_selection"}),
            "candidate_generation": ("status", {"generated": "static_check"}),
            "static_check": ("status", {
                "passed": "vivado_verification", "failed": "error_memory_retrieval"}),
            "vivado_verification": ("outcome", {
                "passed": "candidate_selection", "failed": "error_memory_retrieval",
                "unknown": "candidate_selection", "unavailable": "candidate_selection"}),
            "error_memory_retrieval": ("status", {
                "matched": "candidate_repair", "empty": "candidate_repair", "skipped": "candidate_selection"}),
            "candidate_repair": ("status", {"repaired": "static_check"}),
            "candidate_selection": ("status", {
                "published": "experience_extraction", "published_empty": "complete"}),
            "experience_extraction": ("status", {
                "extracted": "complete", "empty": "complete", "failed": "complete", "skipped": "complete"}),
        }
        self.assertEqual(next_stage("solving_workflow"), "initialized")
        for stage, (field, outcomes) in cases.items():
            for outcome, expected in outcomes.items():
                with self.subTest(stage=stage, outcome=outcome):
                    result = {field: outcome, "cause": {
                        "owner": "candidate", "actionable": True, "retryable": True}}
                    self.assertEqual(next_stage(stage, result, round_number=1,
                                                round_limit=3, remaining_s=10), expected)
            fallback = "complete" if stage in ("candidate_selection", "experience_extraction") else "candidate_selection"
            for result in ({}, {field: "unrecognized"}):
                with self.subTest(stage=stage, fallback=result):
                    self.assertEqual(next_stage(stage, result), fallback)

    def test_default_execution_trace_agrees_with_final_records(self):
        import json
        from tests.unit.test_runtime import RuntimeTests, GOOD, BAD
        from agent.models.base import ModelError
        from agent.verification.base import ToolResult
        prefix = ["solving_workflow", "initialized", "problem_decomposition",
                  "design_memory_retrieval", "candidate_generation"]
        for replies, outcomes, middle, selected, suffix in (
                ([GOOD], [ToolResult("passed", "checked")],
                 ["static_check", "vivado_verification"], 1,
                 ["candidate_selection", "experience_extraction"]),
                ([BAD, GOOD], [ToolResult("passed", "checked")],
                 ["static_check", "error_memory_retrieval", "candidate_repair",
                  "static_check", "vivado_verification"], 2,
                 ["candidate_selection", "experience_extraction"]),
                ([GOOD], [ToolResult("unavailable", "missing backend")],
                 ["static_check", "vivado_verification"], None, ["candidate_selection"]),
                ([ModelError("mock failure")], [], [], None, ["candidate_selection"])):
            with self.subTest(selected=selected, middle=middle):
                runner = RuntimeTests()
                self.addCleanup(runner.doCleanups)
                result, output, _, _, trace = runner.run_solve(replies, outcomes)
                entered = [row["phase"] for row in trace if row.get("tool") == "runtime_skill"]
                self.assertEqual(entered, prefix + middle + suffix)
                root = Path(result["archive"])
                state = json.loads((root / "state/solve-state.json").read_text(encoding="utf-8"))
                selection = json.loads((root / "final/selection-record.json").read_text(encoding="utf-8"))
                self.assertEqual(state["phase"], "complete")
                self.assertEqual(state["run"]["phase"], "complete")
                self.assertEqual(state["status"], "complete")
                self.assertEqual(state["invoked_skills"], result["invoked_skills"])
                self.assertEqual(selection["solve_stop_reason"], result["stop_reason"])
                self.assertEqual(result["selected_attempt"], selected)
                self.assertEqual(output.read("solution.v"), GOOD if selected else "")

    def test_early_stages_reject_unsupported_jumps(self):
        from tests.unit.test_runtime import RuntimeTests, GOOD, BAD
        for stage, replies in (("solving_workflow", [GOOD]), ("initialized", [GOOD]),
                               ("problem_decomposition", [GOOD]),
                               ("design_memory_retrieval", [GOOD]),
                               ("error_memory_retrieval", [BAD, GOOD])):
            with self.subTest(stage=stage):
                runner = RuntimeTests()
                self.addCleanup(runner.doCleanups)
                routes = {**ROUTES, stage: replace(
                    ROUTES[stage], transitions={}, fallback="static_check")}
                with patch("agent.solver.routing.ROUTES", routes):
                    with self.assertRaisesRegex(ValueError, "Unsupported.*" + stage):
                        runner.run_solve(replies, [])

    def test_early_selection_does_not_enter_later_stages(self):
        from tests.unit.test_runtime import RuntimeTests, GOOD, BAD
        for stage, replies, reason, model_calls in (
                ("initialized", [GOOD], "initialization_routed_to_selection", 0),
                ("problem_decomposition", [GOOD], "problem_blocked", 0),
                ("design_memory_retrieval", [GOOD], "design_guidance_unavailable", 0),
                ("error_memory_retrieval", [BAD, GOOD], "error_guidance_unavailable", 1)):
            with self.subTest(stage=stage):
                runner = RuntimeTests()
                self.addCleanup(runner.doCleanups)
                routes = {**ROUTES, stage: replace(
                    ROUTES[stage], transitions={}, fallback="candidate_selection")}
                with patch("agent.solver.routing.ROUTES", routes):
                    result, output, model, calls, _ = runner.run_solve(replies, [])
                self.assertEqual(result["stop_reason"], reason)
                self.assertEqual(len(model.contexts), model_calls)
                self.assertFalse(calls)
                self.assertEqual(output.read("solution.v"), "")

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
                                    round_number=budget["round_number"], round_limit=budget["round_limit"],
                                    remaining_s=budget["remaining_s"]), "error_memory_retrieval")
        self.assertEqual(next_stage("vivado_verification", {"status": "failed", "cause": cause},
                                    round_number=budget["round_number"], round_limit=budget["round_limit"],
                                    remaining_s=budget["remaining_s"]), "candidate_selection")
        for stage, value in (("candidate_generation", "generated"), ("candidate_repair", "repaired")):
            self.assertEqual(next_stage(stage, {"status": value}), "static_check")
        for status in ("matched", "empty"):
            self.assertEqual(next_stage("design_memory_retrieval", {"status": status}),
                             "candidate_generation")
            self.assertEqual(next_stage("error_memory_retrieval", {"status": status}),
                             "candidate_repair")
        self.assertEqual(next_stage("design_memory_retrieval", {"status": "skipped"}),
                         "candidate_generation")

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

    def test_route_cannot_override_static_tool_eligibility(self):
        from tests.unit.test_runtime import RuntimeTests, GOOD, BAD
        from agent.solver.stages import static_observation
        for skills_enabled in (True, False):
            for status, eligible, source in (
                    ("failed", False, BAD), ("unknown", False, GOOD),
                    ("passed", False, GOOD), ("passed", "true", GOOD)):
                with self.subTest(skills=skills_enabled, status=status, eligible=eligible):
                    runner = RuntimeTests()
                    self.addCleanup(runner.doCleanups)
                    routes = {**ROUTES, "static_check": replace(
                        ROUTES["static_check"], transitions={status: "vivado_verification"})}

                    def observation(*args, **kwargs):
                        value = static_observation(*args, **kwargs)
                        value.update(status=status, eligible_for_vivado=eligible)
                        return value

                    with patch("agent.solver.routing.ROUTES", routes), \
                            patch("agent.solver.runtime.static_observation", side_effect=observation), \
                            patch("agent.solver.runtime.generate_testbench") as selftest:
                        with self.assertRaisesRegex(ValueError, "passed, eligible static observation"):
                            # No verification outcomes: an accidental tool call fails the test.
                            runner.run_solve([source], [], skills_enabled=skills_enabled)
                    selftest.assert_not_called()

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

    def test_static_selection_keeps_explicit_unverified_publication(self):
        from tests.unit.test_runtime import RuntimeTests, GOOD, BAD
        for code in (GOOD, BAD):
            for allowed in (False, True):
                with self.subTest(static_passed=code == GOOD, allow_unverified=allowed):
                    runner = RuntimeTests()
                    self.addCleanup(runner.doCleanups)
                    routes = {**ROUTES, "static_check": replace(
                        ROUTES["static_check"], transitions={
                            "passed": "candidate_selection", "failed": "candidate_selection"})}
                    with patch("agent.solver.routing.ROUTES", routes):
                        result, output, _, calls, _ = runner.run_solve(
                            [code], [], allow_unverified=allowed)
                    self.assertFalse(calls)
                    self.assertEqual(output.read("solution.v"), code if allowed else "")
                    self.assertEqual(result["unverified_publication"], allowed)
                    record = json.loads((Path(result["archive"]) /
                                         "final/selection-record.json").read_text(encoding="utf-8"))
                    self.assertEqual(record["selection"]["verification_status"],
                                     "unverified" if allowed else "none")
                    self.assertFalse(record["selection"]["required_plan_complete"])
                    if allowed:
                        self.assertEqual(record["selection"]["known_candidate_failure"], code == BAD)

    def test_static_check_rejects_unsupported_jump(self):
        from tests.unit.test_runtime import RuntimeTests, GOOD
        runner = RuntimeTests()
        self.addCleanup(runner.doCleanups)
        routes = {**ROUTES, "static_check": replace(
            ROUTES["static_check"], transitions={"passed": "candidate_generation"})}
        with patch("agent.solver.routing.ROUTES", routes):
            with self.assertRaisesRegex(ValueError, "Unsupported.*static_check"):
                runner.run_solve([GOOD], [])

    def test_invalid_targets_are_reported_for_transition_and_fallback(self):
        for target in ("missing_stage", "experience_promotion"):
            for transitions in ({"ready": target}, {}):
                with self.subTest(target=target, transitions=transitions):
                    routes = {**ROUTES, "initialized": replace(
                        ROUTES["initialized"], transitions=transitions, fallback=target)}
                    with patch("agent.solver.routing.ROUTES", routes):
                        with self.assertRaisesRegex(ValueError, "initialized.*" + target):
                            next_stage("initialized", {"status": "ready"})

    def test_candidate_route_to_selection_skips_remaining_checks(self):
        from tests.unit.test_runtime import RuntimeTests, GOOD, BAD
        for stage, status, replies, static_calls in (
                ("candidate_generation", "generated", [GOOD], 0),
                ("candidate_repair", "repaired", [BAD, GOOD], 1)):
            with self.subTest(stage=stage):
                runner = RuntimeTests()
                self.addCleanup(runner.doCleanups)
                routes = {**ROUTES, stage: replace(
                    ROUTES[stage], transitions={status: "candidate_selection"})}
                with patch("agent.solver.routing.ROUTES", routes):
                    result, output, model, calls, trace = runner.run_solve(replies, [])
                self.assertFalse(calls)
                self.assertEqual(len(model.contexts), len(replies))
                self.assertEqual(sum(row.get("tool") == "check_standalone" for row in trace),
                                 static_calls)
                self.assertIsNone(result["selected_attempt"])
                self.assertEqual(output.read("solution.v"), "")
                self.assertEqual(sum(row.get("name") == "rtl-candidate-selection"
                                     for row in trace), 1)

    def test_successful_verification_consults_route(self):
        from tests.unit.test_runtime import RuntimeTests, GOOD
        from agent.verification.base import ToolResult
        runner = RuntimeTests()
        self.addCleanup(runner.doCleanups)
        routes = {**ROUTES, "vivado_verification": replace(
            ROUTES["vivado_verification"], transitions={"passed": "candidate_generation"})}
        # Unsupported jumps must not be ignored while a candidate is published.
        with patch("agent.solver.routing.ROUTES", routes):
            with self.assertRaisesRegex(ValueError, "Unsupported.*vivado_verification"):
                runner.run_solve([GOOD], [ToolResult("passed", "checked")])

    def test_complete_after_publication_skips_extraction(self):
        from tests.unit.test_runtime import RuntimeTests, GOOD
        from agent.models.base import ModelError
        from agent.verification.base import ToolResult
        import json
        for replies, outcomes, expected in (
                ([GOOD], [ToolResult("passed", "checked")], GOOD),
                ([ModelError("mock connection error")], [], "")):
            with self.subTest(published=bool(expected)):
                runner = RuntimeTests()
                self.addCleanup(runner.doCleanups)
                routes = {**ROUTES, "candidate_selection": replace(
                    ROUTES["candidate_selection"], transitions={
                        "published": "complete", "published_empty": "complete"})}
                with patch("agent.solver.routing.ROUTES", routes), \
                        patch("agent.solver.runtime.extract_experience") as extract:
                    result, output, _, _, trace = runner.run_solve(replies, outcomes)
                extract.assert_not_called()
                self.assertEqual(output.read("solution.v"), expected)
                self.assertEqual(result["experience_extraction"]["status"], "skipped")
                self.assertNotIn("rtl-experience-extraction", result["invoked_skills"])
                self.assertFalse(any(row.get("tool") == "experience_extraction" for row in trace))
                state = json.loads((Path(result["archive"]) / "state/solve-state.json").read_text(
                    encoding="utf-8"))
                self.assertEqual(state["phase"], "complete")
                self.assertEqual(state["status"], "complete")


if __name__ == "__main__":
    unittest.main()
