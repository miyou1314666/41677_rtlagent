"""Skill ablation keeps the same tool loop without reading runtime knowledge."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from agent import bootstrap, config
from agent.context.prompts import SYSTEM
from agent.solver.runtime import Limits, Runtime
from agent.verification.base import ToolResult
from tests.unit import test_runtime as fixtures
from tests.unit import test_selftest as selftest_fixtures


class SkillSwitchTests(unittest.TestCase):
    def test_best_effort_default_and_explicit_strict_override_are_frozen_at_startup(self):
        with patch.dict(os.environ, {"LLM_BACKEND": "mock", "AGENT_SELFTEST": "off"}, clear=True):
            default_runtime = bootstrap.build_runtime(Limits())
            self.assertTrue(default_runtime.allow_unverified)
            os.environ["AGENT_ALLOW_UNVERIFIED"] = "off"
            strict_runtime = bootstrap.build_runtime(Limits())
            self.assertFalse(strict_runtime.allow_unverified)
            self.assertTrue(default_runtime.allow_unverified)

    def test_guidance_context_budget_is_loaded_from_environment(self):
        with patch.dict(os.environ, {
                "AGENT_CONTEXT_CHARS": "12000",
                "AGENT_CONTEXT_TOKENS": "9000",
                "AGENT_GUIDANCE_CHARS": "1500",
        }, clear=True):
            limits = config.limits_from_env()
        self.assertEqual(limits.context_chars, 12_000)
        self.assertEqual(limits.context_tokens, 9_000)
        self.assertEqual(limits.guidance_chars, 1_500)

    def test_explicit_generate_mode_is_preserved(self):
        with patch.dict(os.environ, {"LLM_BACKEND": "mock", "AGENT_SELFTEST": "generate"}, clear=True):
            self.assertEqual(bootstrap.build_runtime(Limits()).selftest_mode, "generate")

    def test_startup_switches_are_independent_for_all_six_combinations(self):
        for skill_mode in ("off", "on"):
            for selftest_mode in ("off", "auto", "generate"):
                with self.subTest(skill=skill_mode, selftest=selftest_mode), patch.dict(
                        os.environ, {"LLM_BACKEND": "mock", "AGENT_SKILLS": skill_mode,
                                     "AGENT_SELFTEST": selftest_mode}, clear=True):
                    runtime = bootstrap.build_runtime(Limits())
                    os.environ["AGENT_SKILLS"] = "off" if skill_mode == "on" else "on"
                    os.environ["AGENT_SELFTEST"] = "off" if selftest_mode != "off" else "generate"
                    self.assertEqual(runtime.skills_enabled, skill_mode == "on")
                    self.assertEqual(runtime.selftest_mode, selftest_mode)

    def test_runtime_switch_matrix_with_available_and_unavailable_tools(self):
        for enabled in (False, True):
            for mode in ("off", "auto", "generate"):
                for available in ("passed", "unavailable"):
                    with self.subTest(skills=enabled, selftest=mode, availability=available):
                        generates = mode == "generate" or (mode == "auto" and available == "passed")
                        replies = ([selftest_fixtures.response(), selftest_fixtures.RTL_A]
                                   if mode == "generate" else
                                   [selftest_fixtures.RTL_A, selftest_fixtures.response()]
                                   if generates else [selftest_fixtures.RTL_A])
                        runner = selftest_fixtures.RuntimeSelftestTests()
                        self.addCleanup(runner.doCleanups)
                        result, _, model, archive, dut_calls, simulation_calls = runner.run_runtime(
                            replies, mode=mode, skills_enabled=enabled, rounds=1,
                            availability_status=available,
                            simulation=[ToolResult("passed", "fake simulation checked")])
                        self.assertEqual(len(model.calls), 2 if generates else 1)
                        self.assertEqual(len(simulation_calls), int(generates))
                        self.assertEqual(len(dut_calls), int(not generates))
                        self.assertEqual(result["skills_enabled"], enabled)
                        self.assertEqual(bool(result["invoked_skills"]), enabled)
                        self.assertEqual(result["selftest"], "passed_coverage_unreviewed" if generates
                                         else "disabled" if mode == "off" else "tool_unavailable")
                        self.assertEqual((archive.path / "selftest/manifest.json").exists(), generates)
                        rtl_call = 1 if mode == "generate" else 0
                        testbench_call = 0 if mode == "generate" else 1
                        rtl_messages = model.calls[rtl_call][0]
                        self.assertEqual("Active competition runtime Skill" in rtl_messages[0]["content"], enabled)
                        self.assertTrue(rtl_messages[0]["content"].startswith(SYSTEM))
                        if generates:
                            self.assertNotIn("Active competition runtime Skill",
                                             model.calls[testbench_call][0][0]["content"])
                            simulation_calls[0][1]["testbench"].check_integrity()

    def test_selftest_repair_freezes_same_bench_in_both_skill_modes(self):
        for enabled in (False, True):
            with self.subTest(skills=enabled):
                runner = selftest_fixtures.RuntimeSelftestTests()
                self.addCleanup(runner.doCleanups)
                result, output, model, _, dut_calls, calls = runner.run_runtime(
                    [selftest_fixtures.response(), selftest_fixtures.RTL_A, selftest_fixtures.RTL_B],
                    skills_enabled=enabled, simulation=[
                        ToolResult("failed", "testbench assertion failed", retryable=True),
                        ToolResult("passed", "fake simulation checked")])
                self.assertEqual(len(model.calls), 3)
                self.assertEqual(len(calls), 2)
                self.assertFalse(dut_calls)
                first, second = (call[1]["testbench"] for call in calls)
                self.assertEqual(first.sha256, second.sha256)
                self.assertEqual(first.path, second.path)
                second.check_integrity()
                self.assertEqual(output.read("solution.v"), selftest_fixtures.RTL_B)
                self.assertEqual(result["selftest"], "passed_coverage_unreviewed")
                self.assertEqual("Active competition runtime Skill" in model.calls[-1][0][0]["content"], enabled)

    def run_solve(self, replies, outcomes, **kwargs):
        runner = fixtures.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        return runner.run_solve(replies, outcomes, **kwargs)

    def test_startup_defaults_on_and_freezes_explicit_mode(self):
        with patch.dict(os.environ, {"LLM_BACKEND": "mock"}, clear=True):
            self.assertTrue(config.skills_from_env())
            runtime = bootstrap.build_runtime(Limits())
            self.assertTrue(runtime.skills_enabled)
            self.assertEqual(runtime.selftest_mode, "generate")
            os.environ["AGENT_SKILLS"] = "off"
            os.environ["AGENT_SELFTEST"] = "off"
            self.assertTrue(runtime.skills_enabled)
            self.assertEqual(runtime.selftest_mode, "generate")
            disabled = bootstrap.build_runtime(Limits())
            self.assertFalse(disabled.skills_enabled)
            self.assertEqual(disabled.selftest_mode, "off")
        direct = Runtime(runtime.model, runtime.verifier, Limits())
        self.assertTrue(direct.skills_enabled)
        self.assertEqual(direct.selftest_mode, "generate")

    def test_invalid_mode_rejected_before_building_model(self):
        for value in ("", "false", "auto", "enabled"):
            with self.subTest(value=value), patch.dict(os.environ, {"AGENT_SKILLS": value}), \
                    patch("agent.bootstrap.chat.ChatClient.from_env") as model:
                with self.assertRaisesRegex(ValueError, "AGENT_SKILLS"):
                    bootstrap.build_runtime(Limits())
                model.assert_not_called()

    def test_disabled_never_reads_skills_or_retrieves_and_repairs_static_failure(self):
        with ExitStack() as stack:
            for name in ("RuntimeSkillCatalog.load", "catalog_snapshot", "design_guidance",
                         "error_guidance", "extract_experience"):
                stack.enter_context(patch("agent.solver.runtime." + name,
                                          side_effect=AssertionError("Skill path invoked")))
            result, output, model, calls, trace = self.run_solve(
                [fixtures.BAD, fixtures.GOOD], [ToolResult("passed", "checked")],
                skills_enabled=False)
        self.assertEqual(output.read("solution.v"), fixtures.GOOD)
        self.assertEqual(result["selected_attempt"], 2)
        self.assertEqual(len(calls), 1)
        self.assertFalse(result["skills_enabled"])
        self.assertEqual(result["invoked_skills"], [])
        self.assertEqual(result["knowledge_snapshot"]["status"], "disabled")
        self.assertEqual(result["experience_extraction"]["status"], "skipped")
        self.assertFalse(any(row.get("tool") == "runtime_skill" for row in trace))
        phases = [row["phase"] for row in trace if row.get("tool") == "solver_stage"]
        self.assertNotIn("design_memory_retrieval", phases)
        self.assertNotIn("error_memory_retrieval", phases)
        self.assertIn("candidate_repair", phases)
        for context in model.contexts:
            text = json.dumps(context)
            for marker in ("Active competition runtime Skill", "Bounded stage guidance",
                           "Traceable problem definition", "Verified historical guidance"):
                self.assertNotIn(marker, text)
        self.assertIn("Required module", model.contexts[1][-1]["content"])
        root = Path(result["archive"])
        state = json.loads((root / "state/solve-state.json").read_text())
        self.assertEqual(state["retrieved_memory_ids"], [])
        self.assertFalse(state["skills_enabled"])
        self.assertEqual(state["phase"], "complete")
        self.assertFalse(list(root.glob("attempts/*/retrieval/*")))
        for path in (root / "calls").glob("*.json"):
            self.assertIsNone(json.loads(path.read_text())["stage_skill"])

    def test_tool_feedback_repair_works_in_both_modes(self):
        fixed = fixtures.GOOD.replace("assign y = a", "assign y = (a)")
        for enabled in (False, True):
            with self.subTest(enabled=enabled):
                result, output, model, calls, _ = self.run_solve(
                    [fixtures.GOOD, fixed], [ToolResult("failed", "syntax error", True),
                                             ToolResult("passed", "checked")],
                    skills_enabled=enabled)
                self.assertEqual(output.read("solution.v"), fixed)
                self.assertEqual(len(calls), 2)
                self.assertEqual(result["skills_enabled"], enabled)
                self.assertEqual(bool(result["invoked_skills"]), enabled)
                self.assertIn("syntax error", model.contexts[1][-1]["content"])
                self.assertEqual("Active competition runtime Skill" in model.contexts[0][0]["content"], enabled)
                self.assertTrue(model.contexts[1][0]["content"].startswith(SYSTEM))

    def test_disabled_keeps_attempt_limit_and_publication_policy(self):
        result, output, model, _, _ = self.run_solve(
            [fixtures.BAD, fixtures.BAD.replace("Wrong", "Wrong2")], [],
            limits=Limits(rounds=2), skills_enabled=False)
        self.assertEqual(len(model.contexts), 2)
        self.assertEqual(output.read("solution.v"), "")
        result, output, model, _, _ = self.run_solve(
            [fixtures.GOOD], [ToolResult("unavailable", "missing tool")], skills_enabled=False)
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(result["verification"], "unavailable")

    def test_enabled_retains_knowledge_failure_gate(self):
        with patch("agent.solver.runtime.catalog_snapshot", side_effect=FileNotFoundError):
            result, output, model, _, _ = self.run_solve([], [], skills_enabled=True)
        self.assertEqual(result["stop_reason"], "knowledge_unavailable")
        self.assertFalse(model.contexts)
        self.assertEqual(output.read("solution.v"), "")
