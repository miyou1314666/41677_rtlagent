"""Task-scoped Skill projection without models or EDA tools."""

from dataclasses import replace
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest

from agent.context.runtime_skills import RuntimeSkillCatalog, select_model_instructions
from agent.solver.stages import decompose_problem, static_observation, verification_observation
from agent.tools.rtl import check_interface
from agent.tools.vivado.candidate import diagnostic_record
from agent.verification.base import ToolResult
from tests.unit import test_runtime as runtime_fixture


GOOD = runtime_fixture.GOOD
INTERFACE = runtime_fixture.INTERFACE


PROMPT = "Implement a module named TopModule. This is purely combinational. Assign y = a."


class SkillSelectionTests(unittest.TestCase):
    def declaration_observation(self):
        log = (Path(__file__).resolve().parents[1] / "fixtures/diagnostics"
               / "set02_ansi_redeclaration.txt").read_text(encoding="utf-8")
        diagnostic = diagnostic_record(log, stage="compile")
        return verification_observation("attempt_001", "a" * 64, ToolResult(
            "failed", diagnostic["summary"], True, evidence={"report": {
                "diagnostic": diagnostic, "vivado_version": "2026.1",
                "stages": [{"name": "compile", "success": False}]}}))

    def test_retained_ansi_diagnostic_selects_local_repair_rules(self):
        skill = RuntimeSkillCatalog().load("rtl-candidate-repair")
        obs = self.declaration_observation()
        before = deepcopy(obs)
        selected, record = select_model_instructions(
            skill, {}, prompt=PROMPT, interface=INTERFACE, observation=obs)
        self.assertEqual(record["reason"], "explicit_ansi_redeclaration")
        self.assertEqual(len(record["omitted_rules"]), 5)
        self.assertLess(len(selected), len(skill.model_instructions))
        for retained in ("--- previous.sv", "+++ revised.sv", "Declaration/assignment fixes",
                         "removing a holding", "Keep the exact top", "Preserve unrelated logic",
                         "Review the changed logic"):
            self.assertIn(retained, selected)
        for omitted in ("Combinational fixes:", "Sequential fixes:", "Retry fixes:",
                        "Sequence fixes:", "Arithmetic/parameter fixes:"):
            self.assertNotIn(omitted, selected)
            self.assertIn(omitted, skill.model_instructions)
        self.assertEqual(obs, before)
        self.assertEqual(record["selected_sha256"], hashlib.sha256(selected.encode()).hexdigest())

    def test_repair_projection_falls_back_for_uncertain_or_other_failures(self):
        skill = RuntimeSkillCatalog().load("rtl-candidate-repair")
        cases = [None, {}]
        for key, value in (("owner", "environment"), ("actionable", False),
                           ("retryable", False)):
            obs = self.declaration_observation()
            obs["cause"][key] = value
            cases.append(obs)
        for field, value in (("name", "simulate"), ("name", "synthesize"),
                             ("diagnostic_codes", ["[VRFC 10-4982]"]),
                             ("diagnostic_codes", [])):
            obs = self.declaration_observation()
            obs["stages"][0][field] = value
            cases.append(obs)
        for summary in ("syntax error near declaration", "declaration missing",
                        "ERROR: [VRFC 10-9336] duplicate declaration"):
            obs = self.declaration_observation()
            obs["diagnostic"]["summary"] = summary
            cases.append(obs)
        obs = self.declaration_observation()
        obs["stages"].append({"name": "simulate", "outcome": "failed"})
        cases.append(obs)
        for obs in cases:
            with self.subTest(observation=obs):
                selected, record = select_model_instructions(
                    skill, {}, prompt=PROMPT, interface=INTERFACE, observation=obs)
                self.assertEqual(selected, skill.model_instructions)
                self.assertEqual(record["omitted_rules"], [])

    def test_repair_rule_layout_drift_preserves_full_instructions(self):
        original = RuntimeSkillCatalog().load("rtl-candidate-repair")
        for text in (original.model_instructions.replace("- Retry fixes:", "- Retry rules:"),
                     original.model_instructions + "\n- New rule: keep it.\n",
                     original.model_instructions.replace("- Declaration/assignment fixes:",
                                                         "- Declaration rules:")):
            skill = replace(original, model_instructions=text)
            selected, record = select_model_instructions(
                skill, {}, prompt=PROMPT, interface=INTERFACE,
                observation=self.declaration_observation())
            self.assertEqual(selected, text)
            self.assertEqual(record["omitted_rules"], [])

    def test_static_projection_requires_only_the_declaration_gate_to_fail(self):
        skill = RuntimeSkillCatalog().load("rtl-candidate-repair")
        source = INTERFACE + "\nreg y;\nassign y=a;\nendmodule\n"
        interface_result = check_interface(source, PROMPT, INTERFACE, "TopModule")
        self.assertEqual(interface_result.status, "failed")
        for status in ("passed", "failed", "unknown", "unavailable"):
            obs = static_observation("attempt_001", "a" * 64,
                                     ToolResult(status, "source check", status == "failed"),
                                     interface_result, source=source)
            selected, record = select_model_instructions(
                skill, {}, prompt=PROMPT, interface=INTERFACE, observation=obs)
            if status == "passed":
                self.assertEqual(record["reason"], "explicit_ansi_redeclaration")
            else:
                self.assertEqual(selected, skill.model_instructions)
                self.assertEqual(record["omitted_rules"], [])

    def project(self, prompt=PROMPT, interface=INTERFACE, name="rtl-candidate-generation"):
        skill = RuntimeSkillCatalog().load(name)
        selected, record = select_model_instructions(
            skill, decompose_problem(prompt, interface), prompt=prompt, interface=interface)
        return skill, selected, record

    def test_explicit_combinational_keeps_common_rules_and_cached_skill(self):
        skill, selected, record = self.project()
        self.assertEqual(record["omitted_rules"],
                         ["event_qualification", "retry_accounting", "sequence_prefix"])
        self.assertLess(len(selected), len(skill.model_instructions))
        for text in ("Preserve every required behavior", "Check formula operators",
                     "Return only one complete", "Declare signals",
                     "Nonblocking right-hand sides see the"):
            self.assertIn(text, selected)
        self.assertIn("Give each retry counter", skill.model_instructions)
        self.assertEqual(record["selected_sha256"], hashlib.sha256(selected.encode()).hexdigest())

    def test_ambiguous_conflicting_and_repair_tasks_keep_full_guidance(self):
        for prompt, interface, name in (
            ("Implement a module named TopModule. Assign y=a.", INTERFACE, "rtl-candidate-generation"),
            (PROMPT + " Remember previous inputs.", INTERFACE, "rtl-candidate-generation"),
            (PROMPT.replace("is purely", "is not purely"), INTERFACE, "rtl-candidate-generation"),
            (PROMPT, "module TopModule(input clk, input a, output y);", "rtl-candidate-generation"),
            (PROMPT + " Retry until accepted.", INTERFACE, "rtl-candidate-generation"),
            (PROMPT, INTERFACE, "rtl-candidate-repair"),
        ):
            with self.subTest(prompt=prompt, name=name, interface=interface):
                skill, selected, record = self.project(prompt, interface, name)
                self.assertEqual(selected, skill.model_instructions)
                self.assertEqual(record["omitted_rules"], [])

    def test_changed_skill_layout_falls_back_instead_of_partially_removing_rules(self):
        skill, _, _ = self.project()
        skill = replace(skill, model_instructions=skill.model_instructions.replace(
            "Give each retry counter", "Give each retry budget"))
        selected, record = select_model_instructions(skill, {"classification": "combinational"},
                                                    prompt=PROMPT, interface=INTERFACE)
        self.assertEqual(selected, skill.model_instructions)
        self.assertEqual(record["omitted_rules"], [])

    def test_runtime_archives_exact_projection_and_skill_off_does_not_select(self):
        for enabled in (True, False):
            with self.subTest(enabled=enabled):
                runner = runtime_fixture.RuntimeTests()
                self.addCleanup(runner.doCleanups)
                _, output, model, calls, trace = runner.run_solve(
                    [GOOD], [ToolResult("passed", "checked")], prompt=PROMPT,
                    skills_enabled=enabled)
                record = json.loads((output.root / "runs/test/calls/001.json").read_text())
                projections = [row for row in trace if row["tool"] == "skill_projection"]
                self.assertEqual(calls, [GOOD])
                self.assertEqual(record["messages"], model.contexts[0])
                if enabled:
                    self.assertEqual(len(projections), 1)
                    self.assertEqual(record["skill_projection"]["omitted_rules"],
                                     ["event_qualification", "retry_accounting", "sequence_prefix"])
                    self.assertNotIn("Give each retry counter", model.contexts[0][0]["content"])
                else:
                    self.assertIsNone(record["skill_projection"])
                    self.assertEqual(projections, [])
