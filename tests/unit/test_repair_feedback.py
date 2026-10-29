"""Offline repair requests retain current evidence and exact source ownership."""

from copy import deepcopy
import hashlib
import json
from pathlib import Path
import unittest

from tests.prompt_assertions import assert_numbered_source

from agent.context.observation import model_observation_view, model_repair_focus
from agent.context.prompts import build_messages
from agent.run.context_metrics import ContextBudgetExceeded
from agent.solver.stages import static_observation, verification_observation
from agent.tools.rtl_structure import assignment_scope_feedback
from agent.tools.types import ToolResult
from tests.unit.test_runtime import source_error


FIXTURES = Path(__file__).parents[1] / "fixtures/rtl_structure"
SPEC = "Implement TopModule. Preserve the specified clock, reset priority and all command modes."


def digest(source):
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def structural(source):
    return static_observation(
        "attempt_002", digest(source), ToolResult("passed", "supported"), None,
        semantic_results=(("slang", source_error(source)),), source=source)


def compiler(source, line):
    staged = Path.cwd() / "virtual-compiler/solution.sv"
    log = f"ERROR: [VRFC 10-4982] syntax error near '<=' [{staged}:{line}]"
    issues = [{"owner": "candidate", "kind": "rtl_diagnostic", "summary": log,
               "diagnostic_codes": ["[VRFC 10-4982]"], "source_sha256": digest(source),
               "location": {"file": str(staged), "line": line}}]
    result = ToolResult("failed", log, True, {
        "report": {"stages": [{"name": "compile", "success": False}],
                   "diagnostic": {"primary": issues[0],
                                  "classification": {"category": "rtl", "issues": issues}}}})
    return verification_observation("attempt_002", digest(source), result, source=source)


class RepairFeedbackTests(unittest.TestCase):
    def test_first_repair_requires_actual_edit_without_conversation_history(self):
        source = "module x;\nq <= 1;\nendmodule\n"
        observation = compiler(source, 2)
        for instructions in ("", "Preserve the required behavior."):
            with self.subTest(skills=bool(instructions)):
                bundle = build_messages(
                    SPEC, "", source, "", 30000, repair_response=True,
                    observation=observation, stage_instructions=instructions)
                user = bundle.messages[-1]["content"]
                self.assertIn("Resolve the errors in Current check", user)
                self.assertIn("reported statements, related notes", user)
                self.assertIn("Do not generate // line comments", bundle.messages[0]["content"])
                assert_numbered_source(self, user, source)
                self.assertIn("syntax error near '<='", user)
                self.assertNotIn("Previous repair evidence", user)
        generation = build_messages(SPEC, "", "", "", 30000)
        self.assertNotIn("Fix the reported errors in Current source.", generation.messages[-1]["content"])

    def setUp(self):
        self.source = (FIXTURES / "set5_on_prob092.sv").read_text(encoding="utf-8")
        self.observation = structural(self.source)

    def request(self, observation=None, source=None, **kwargs):
        return build_messages(SPEC, "", source if source is not None else self.source, "", 30000,
                              repair_response=True,
                              observation=observation if observation is not None else self.observation,
                              **kwargs)

    def test_prob092_current_error_source_and_action_are_last_in_both_arms(self):
        focus = model_repair_focus(self.observation, model_observation_view(self.observation), self.source)
        self.assertIsNotNone(focus)
        self.assertEqual(focus["message"], "expected 'end'")
        self.assertIsNone(focus["required_change"])
        tails = []
        for instructions in ("", "Preserve the required state transitions."):
            bundle = self.request(stage_instructions=instructions,
                                  guidance={"guidance": [{"guidance_id": "G1",
                                                         "design_decision": "Preserve the clocked behavior."}]})
            user = bundle.messages[-1]["content"]
            self.assertIn(SPEC, user)
            assert_numbered_source(self, user, self.source)
            self.assertLess(user.index("Bounded stage guidance"), user.index("## Current check"))
            self.assertLess(user.index("## Current check"), user.index("## Source excerpts"))
            self.assertLess(user.index("## Source excerpts"), user.index("## Task"))
            self.assertEqual(user.count(focus["message"]), 1)
            self.assertIn("Keep required ports, operating modes, reset conditions and output timing", user)
            self.assertNotIn("- Line:", user)
            self.assertNotIn("source_sha256", user)
            for excerpt in focus["excerpts"]:
                self.assertIn(excerpt, self.source)
                self.assertIn(excerpt, user)
            tails.append(user[user.index("## Current check"):])
        self.assertEqual(tails[0], tails[1])

    def test_prob091_current_source_and_diagnostic_visible_without_archived_diff(self):
        source = (FIXTURES / "set5_on_prob091_after_edit.sv").read_text(encoding="utf-8")
        self.assertTrue(source.splitlines()[42].startswith("q <="))
        observation = compiler(source, 43)
        focus = model_repair_focus(observation, model_observation_view(observation), source)
        self.assertIn("\nend\n", focus["excerpts"][0])
        before = deepcopy(observation)
        history = json.loads((FIXTURES / "set5_on_prob091_repair.json").read_text(encoding="utf-8"))
        bundle = self.request(observation, source, previous_repair=history)
        user = bundle.messages[-1]["content"]
        assert_numbered_source(self, user, source)
        self.assertNotIn("+end", user)
        self.assertNotIn("Applied changes (already in Current source", user)
        self.assertLess(user.index("Previous repair evidence"), user.index("## Current check"))
        current = user.split("## Current check", 1)[1]
        self.assertIn("syntax error near '<='", current)
        self.assertIn("Current source line 43", current)
        self.assertIn("43 | q <= (history[7]", user)
        self.assertNotIn(str(Path.cwd()), current)
        self.assertNotIn("- Line:", current)
        self.assertNotIn("@@ -38", user)
        self.assertNotIn("--- attempt_001", user)
        self.assertIn("Repaired candidate: attempt_002", user)
        self.assertEqual(observation, before)

    def test_stale_or_corrupted_structural_evidence_never_gets_precise_focus(self):
        mutations = [
            lambda record: record.update(candidate_hash="sha256:other"),
            lambda record: record["gates"][-1]["evidence"].update(source_sha256="other"),
            lambda record: record["gates"][-1]["evidence"]["source_spans"][0].update(start=True),
            lambda record: record["gates"][-1]["evidence"]["source_spans"][0].update(end=999999),
            lambda record: record["gates"][-1]["evidence"].update(compiler_code="other"),
            lambda record: record["gates"][-1]["evidence"]["excerpts"].__setitem__(0, "other code"),
            lambda record: record["gates"][-1]["evidence"].update(error_message="guessed replacement"),
        ]
        for mutate in mutations:
            with self.subTest(mutation=mutations.index(mutate)):
                observation = deepcopy(self.observation)
                mutate(observation)
                self.assertIsNone(model_repair_focus(observation, model_observation_view(observation), self.source))
                user = self.request(observation).messages[-1]["content"]
                self.assertNotIn("## Source excerpts", user)
                expected = self.observation["gates"][-1]["summary"].replace("\n", "\n  ")
                self.assertIn("- Message: " + expected, user)

    def test_other_failed_gate_keeps_primary_ownership_and_additional_error(self):
        observation = deepcopy(self.observation)
        observation["gates"].insert(0, {"name": "interface", "status": "failed",
                                      "summary": "Missing required output valid"})
        user = self.request(observation).messages[-1]["content"]
        self.assertNotIn("## Source excerpts", user)
        self.assertIn("Additional independently proven static failures", user)
        current = user.split("## Current check", 1)[1]
        self.assertIn("Missing required output valid", current)
        self.assertNotIn("`begin` / `end`", current)
        self.assertIn("Correct each interface difference", current)

    def test_budget_removes_duplicate_excerpt_before_current_inputs(self):
        full = self.request()
        snippet = next(section for section in full.manifest["sections"]
                       if section["name"] == "repair_source_excerpt")
        minimum = full.manifest["total_chars"] - snippet["chars"]
        compact = build_messages(SPEC, "", self.source, "", minimum,
                                 repair_response=True, observation=self.observation)
        user = compact.messages[-1]["content"]
        self.assertIn(SPEC, user)
        assert_numbered_source(self, user, self.source)
        self.assertIn("expected 'end'", user)
        self.assertNotIn("## Source excerpts", user)
        self.assertEqual(compact.manifest["total_chars"], minimum)
        with self.assertRaises(ContextBudgetExceeded):
            build_messages(SPEC, "", self.source, "", minimum - 1,
                           repair_response=True, observation=self.observation)

    def test_compiler_focus_requires_both_hashes_and_candidate_owned_failure(self):
        source = "module x;\nq <= 1;\nendmodule\n"
        observation = compiler(source, 2)
        mutations = [
            lambda value: value.update(candidate_hash="sha256:old"),
            lambda value: value["diagnostic"].pop("source_sha256"),
            lambda value: value["diagnostic"].update(source_sha256="old"),
            lambda value: value["diagnostic"]["location"].update(line=500),
            lambda value: value["diagnostic"]["location"].update(line=True),
            lambda value: value["cause"].update(owner="environment"),
            lambda value: value.update(outcome="unavailable"),
        ]
        for mutate in mutations:
            changed = deepcopy(observation)
            mutate(changed)
            self.assertIsNone(model_repair_focus(changed, model_observation_view(changed), source))

    def test_compiler_excerpt_uses_physical_newlines(self):
        for newline in ("\n", "\r\n", "\r"):
            source = newline.join(["module x;", "// quoted separators \v \f \u2028", "q <= 1;", "endmodule", ""])
            observation = compiler(source, 3)
            focus = model_repair_focus(observation, model_observation_view(observation), source)
            self.assertIn("q <= 1;", "".join(focus["excerpts"]))
            self.assertIn(focus["excerpts"][0], source)

    def test_invalid_scope_detail_keeps_the_original_compiler_feedback(self):
        source = (FIXTURES / "set5_on_prob091_after_edit.sv").read_text(encoding="utf-8")
        observation = compiler(source, 43)
        original = model_repair_focus(observation, model_observation_view(observation), source)
        observation["diagnostic"]["repair_detail"] = assignment_scope_feedback(source, 43)
        mutations = [
            lambda detail: detail.update(source_sha256="old"),
            lambda detail: detail.update(kind="unrecognized"),
            lambda detail: detail.update(required_change=None),
            lambda detail: detail.update(error_message=""),
            lambda detail: detail["source_spans"][0].update(start=True),
            lambda detail: detail["source_spans"][1].update(end=len(source) + 1),
            lambda detail: detail["excerpts"].__setitem__(1, "unrelated source"),
            lambda detail: detail["statement_span"].update(start=0, end=6),
            lambda detail: detail["statement_span"].update(end=len(source)),
        ]
        for index, mutate in enumerate(mutations):
            with self.subTest(mutation=index):
                changed = deepcopy(observation)
                mutate(changed["diagnostic"]["repair_detail"])
                self.assertEqual(model_repair_focus(changed, model_observation_view(changed), source), original)
                user = self.request(changed, source).messages[-1]["content"]
                self.assertIn("syntax error near '<='", user)
                assert_numbered_source(self, user, source)
                self.assertNotIn("standalone statement at module scope", user)

    def test_scope_detail_must_intersect_the_primary_compiler_line(self):
        source = (FIXTURES / "set5_on_prob091_after_edit.sv").read_text(encoding="utf-8")
        observation = compiler(source, 40)
        original = model_repair_focus(observation, model_observation_view(observation), source)
        observation["diagnostic"]["repair_detail"] = assignment_scope_feedback(source, 43)
        self.assertEqual(model_repair_focus(observation, model_observation_view(observation), source), original)

    def test_unbound_compiler_location_and_long_line_keep_raw_diagnostic(self):
        for source in ("module x;\nq <= 1;\nendmodule\n", "module x;\n" + " " * 700 + "q <= 1;\nendmodule\n"):
            observation = compiler(source, 2)
            if len(source) < 700:
                observation["diagnostic"].pop("source_sha256")
                for issue in observation.get("issues", []):
                    issue.pop("source_sha256", None)
            user = self.request(observation, source).messages[-1]["content"]
            self.assertNotIn("## Source excerpts", user)
            self.assertIn("#### Error 1: [VRFC 10-4982] syntax error near '<='", user)
            self.assertNotIn(str(Path.cwd()), user)
            if len(source) > 700:
                self.assertIn("Current source line 2", user)
                self.assertIn("q <= 1;", user)
                self.assertNotIn("Current source lines", user)
            else:
                self.assertIn("Reported location: solution.sv:2", user)
                self.assertNotIn("Current source line 2", user)
            assert_numbered_source(self, user, source)

    def test_history_preserves_diagnostic_but_excludes_archived_diffs(self):
        history = {"from_attempt_id": "attempt_001", "to_attempt_id": "attempt_002",
                   "previous_diagnostic": "old error",
                   "previous_diagnostic_truncated": True, "change_summary_truncated": True,
                   "change_summary": "--- old\n+++ new\n@@ -3,1 +3,1 @@\n-a\n+b\n@@ -80,1 +80,1 @@\n-c\n+d\n"}
        before = deepcopy(history)
        user = self.request(previous_repair=history).messages[-1]["content"]
        self.assertIn("Previous candidate: attempt_001", user)
        self.assertIn("Repaired candidate: attempt_002", user)
        self.assertIn("Previous diagnostic: old error", user)
        self.assertIn("Previous diagnostic is truncated.", user)
        for text in ("Changed region:", "-a\n+b", "-c\n+d", "Applied changes"):
            self.assertNotIn(text, user)
        self.assertNotIn("@@ -", user)
        self.assertLess(user.index("Previous diagnostic:"), user.index("## Current check"))
        self.assertEqual(history, before)


if __name__ == "__main__":
    unittest.main()
