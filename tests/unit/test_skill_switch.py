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


class SkillSwitchTests(unittest.TestCase):
    def test_best_effort_default_and_explicit_strict_override_are_frozen_at_startup(self):
        with patch.dict(os.environ, {"LLM_BACKEND": "mock"}, clear=True):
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


    def run_solve(self, replies, outcomes, **kwargs):
        runner = fixtures.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        return runner.run_solve(replies, outcomes, **kwargs)

    def test_startup_defaults_on_and_freezes_explicit_mode(self):
        with patch.dict(os.environ, {"LLM_BACKEND": "mock"}, clear=True):
            self.assertTrue(config.skills_from_env())
            runtime = bootstrap.build_runtime(Limits())
            self.assertTrue(runtime.skills_enabled)
            os.environ["AGENT_SKILLS"] = "off"
            self.assertTrue(runtime.skills_enabled)
            disabled = bootstrap.build_runtime(Limits())
            self.assertFalse(disabled.skills_enabled)
        direct = Runtime(runtime.model, runtime.verifier, Limits())
        self.assertTrue(direct.skills_enabled)

    def test_candidate_generation_uses_dut_stages_in_both_skill_modes(self):
        for enabled in (False, True):
            with self.subTest(skills=enabled):
                result, _, model, calls, trace = self.run_solve(
                    [fixtures.GOOD], [ToolResult("passed", "checked")],
                    skills_enabled=enabled)
                self.assertEqual(len(model.contexts), 1)
                self.assertEqual(calls, [fixtures.GOOD])
                self.assertEqual(result["verification"], "dut_checks_passed_function_unverified")
                archive = Path(result["archive"])
                plan = json.loads((archive / "attempts/attempt_001/verification-plan.json").read_text())
                self.assertEqual(plan["stages"], ["preflight", "compile", "elaborate", "synthesize"])
                self.assertEqual(set(plan), {"schema_version", "attempt_id", "candidate_hash",
                                             "verifier", "top", "stages", "allow_latches",
                                             "total_timeout", "plan_id"})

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
        result, output, model, calls, _ = self.run_solve(
            [fixtures.GOOD], [ToolResult("unavailable", "missing tool") for _ in range(2)],
            skills_enabled=False)
        self.assertEqual(output.read("solution.v"), "")
        self.assertEqual(len(model.contexts), 1)
        self.assertEqual(len(calls), 2)
        self.assertEqual(result["verification"], "unavailable")

    def test_enabled_retains_knowledge_failure_gate(self):
        with patch("agent.solver.runtime.catalog_snapshot", side_effect=FileNotFoundError):
            result, output, model, _, _ = self.run_solve([], [], skills_enabled=True)
        self.assertEqual(result["stop_reason"], "knowledge_unavailable")
        self.assertFalse(model.contexts)
        self.assertEqual(output.read("solution.v"), "")
