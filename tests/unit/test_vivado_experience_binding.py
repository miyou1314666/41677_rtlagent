"""Vivado experience follows native diagnostics through projection and rendering."""

from copy import deepcopy
import hashlib
import unittest
from unittest.mock import patch

from agent.context.guidance import vivado_diagnostic_key
from agent.context.observation import model_vivado_diagnostics
from agent.context.prompts import build_messages
from agent.solver.stages import error_guidance


class VivadoExperienceBindingTests(unittest.TestCase):
    source = "module TopModule(output logic y);\nlogic y;\nendmodule\n"

    def setUp(self):
        self.digest = hashlib.sha256(self.source.encode()).hexdigest()
        self.record = {
            "stage": "compile", "severity": "error",
            "message": "ERROR: [VRFC 10-9336] redeclaration of ANSI port y",
            "diagnostic_codes": ["[VRFC 10-9336]"], "source_sha256": self.digest,
            "location": {"file": "/task/candidate.sv", "line": 2}, "notes": []}
        self.observation = {
            "attempt_id": "attempt_001", "candidate_hash": "sha256:" + self.digest,
            "outcome": "failed", "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1", "language": "systemverilog"},
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-9336]"]}],
            "diagnostic": dict(self.record, summary=self.record["message"]),
            "vivado_diagnostics": [self.record]}
        self.lesson = {
            "id": "ansi-conflict", "kind": "error_lesson", "trust_state": "promoted",
            "diagnostic_codes": ["[VRFC 10-9336]"], "cause": "Duplicate port declaration",
            "actions": ["Keep one permitted declaration and preserve all drivers"],
            "match_conditions": {"stages": ["compile"], "tools": ["vivado"],
                                 "languages": ["systemverilog"]}}

    def retrieve(self, observation=None, lessons=None):
        return error_guidance(observation or self.observation, {},
                              {"lessons": lessons or [self.lesson]}, {})

    def render_feedback(self, records, *, experience):
        guidance = {"guidance": [
            {"supported_cause": "Test repair guidance", **payload,
             "vivado_diagnostic_keys": keys}
            for keys, payload in experience]}
        # Keep rendering fixtures at the public projection boundary while testing
        # the actual prompt builder and its experience placement.
        with patch("agent.context.prompts.model_vivado_diagnostics", return_value=records):
            bundle = build_messages(
                "Implement TopModule.", "", self.source, "", 60000,
                observation=self.observation, guidance=guidance, repair_response=True)
        return "\n".join(message["content"] for message in bundle.messages)

    def test_retrieval_binds_only_same_stage_candidate_errors(self):
        records = self.observation["vivado_diagnostics"]
        records.extend([
            dict(self.record, stage="synthesize"),
            dict(self.record, severity="warning"),
            dict(self.record, severity="note"),
            dict(self.record, source_sha256="b" * 64)])
        result = self.retrieve()["guidance"][0]
        self.assertEqual(result["vivado_diagnostic_keys"],
                         [vivado_diagnostic_key(self.record)])

    def test_environment_license_and_testbench_failures_are_not_repair_guidance(self):
        for owner in ("environment", "license", "testbench", "cancellation"):
            with self.subTest(owner=owner):
                observation = deepcopy(self.observation)
                observation["cause"]["owner"] = owner
                self.assertEqual(self.retrieve(observation)["guidance"], [])

    def test_duplicate_records_share_experience_without_changing_grouping(self):
        self.observation["vivado_diagnostics"].append(deepcopy(self.record))
        projected = model_vivado_diagnostics(self.observation, self.source)
        self.assertEqual(len(projected), 1)
        self.assertEqual(projected[0]["experience_diagnostic_keys"],
                         [vivado_diagnostic_key(self.record)])

    def test_normalized_duplicate_preserves_both_native_associations(self):
        duplicate = dict(self.record, message=self.record["message"] + " [/task/candidate.sv:2]")
        self.observation["vivado_diagnostics"].append(duplicate)
        projected = model_vivado_diagnostics(self.observation, self.source)
        self.assertEqual(len(projected), 1)
        self.assertCountEqual(projected[0]["experience_diagnostic_keys"],
                              [vivado_diagnostic_key(self.record), vivado_diagnostic_key(duplicate)])
        text = self.render_feedback(projected, experience=[
            ([vivado_diagnostic_key(duplicate)], {"corrective_actions": ["Keep drivers"]})])
        self.assertEqual(text.count("Keep drivers"), 1)

    def test_different_locations_keep_their_own_labels_with_shared_experience(self):
        other = dict(self.record, location={"file": "/task/candidate.sv", "line": 1})
        self.observation["vivado_diagnostics"].append(other)
        projected = model_vivado_diagnostics(self.observation, self.source)
        self.assertEqual(len(projected), 2)
        text = self.render_feedback(projected, experience=[
            ([vivado_diagnostic_key(self.record), vivado_diagnostic_key(other)],
             {"corrective_actions": ["Keep drivers"]})])
        self.assertEqual(text.count("Keep drivers"), 1)
        self.assertIn("Repair experience (Error 1, Error 2)", text)
        self.assertIn("Current source line 1", text)
        self.assertIn("Current source line 2", text)

    def test_duplicate_lessons_merge_binding_sets(self):
        result = self.retrieve(lessons=[self.lesson, dict(self.lesson, id="same-fix")])
        self.assertEqual(len(result["guidance"]), 1)
        self.assertCountEqual(result["guidance"][0]["memory_ids"], ["ansi-conflict", "same-fix"])
        self.assertEqual(len(result["guidance"][0]["vivado_diagnostic_keys"]), 1)

    def test_render_reorders_stages_and_references_only_visible_records(self):
        compile_record = model_vivado_diagnostics(self.observation, self.source)[0]
        synth = dict(compile_record, stage="synthesize", message="different synthesis error",
                     experience_diagnostic_keys=["synth-key"])
        other = dict(compile_record, message="another compilation error",
                     experience_diagnostic_keys=["other-key"])
        payload = {"supported_cause": "shared fix", "corrective_actions": ["Preserve drivers"]}
        keys = [vivado_diagnostic_key(self.record), "other-key"]
        text = self.render_feedback([compile_record, synth, other], experience=[(keys, payload)])
        self.assertEqual(text.count('"shared fix"'), 1)
        self.assertIn("Repair experience (Error 1, Error 2)", text)
        self.assertNotIn("Repair experience (Error 1, Error 3)", text)
        trimmed = self.render_feedback([compile_record], experience=[(keys, payload)])
        self.assertIn("Repair experience (Error 1)", trimmed)
        self.assertNotIn("Error 2", trimmed)
        absent = self.render_feedback([synth], experience=[(keys, payload)])
        self.assertNotIn("Repair experience", absent)

    def test_distinct_experiences_can_share_a_diagnostic(self):
        records = model_vivado_diagnostics(self.observation, self.source)
        key = vivado_diagnostic_key(self.record)
        text = self.render_feedback(records, experience=[
            ([key], {"corrective_actions": ["Inspect declaration"]}),
            ([key], {"corrective_actions": ["Preserve drivers"]})])
        self.assertEqual(text.count("Inspect declaration"), 1)
        self.assertEqual(text.count("Preserve drivers"), 1)

    def test_prompt_attaches_experience_once_and_counts_final_text(self):
        guidance = self.retrieve()
        bundle = build_messages("Implement TopModule.", "", self.source, "", 60000,
                                observation=self.observation, guidance=guidance,
                                repair_response=True)
        text = "\n".join(m["content"] for m in bundle.messages)
        self.assertIn("Repair experience (Error 1)", text)
        self.assertNotIn("Bounded stage guidance", text)
        self.assertNotIn("experience_diagnostic_keys", text)
        self.assertNotIn("vivado_diagnostic_keys", text)
        self.assertEqual(text.count(self.lesson["actions"][0]), 1)
        self.assertEqual(bundle.manifest["total_chars"],
                         sum(len(m["content"]) for m in bundle.messages))
        self.assertEqual(bundle.guidance_ids, ("EG1",))

    def test_legacy_or_unbound_experience_keeps_independent_display(self):
        self.record.pop("source_sha256")
        guidance = self.retrieve()
        self.assertNotIn("vivado_diagnostic_keys", guidance["guidance"][0])
        bundle = build_messages("Implement TopModule.", "", self.source, "", 60000,
                                observation=self.observation, guidance=guidance,
                                repair_response=True)
        text = "\n".join(m["content"] for m in bundle.messages)
        self.assertIn("Bounded stage guidance", text)
        self.assertNotIn("Repair experience", text)

    def test_existing_required_edit_is_not_repeated_as_experience_action(self):
        records = model_vivado_diagnostics(self.observation, self.source)
        records[0]["required_change"] = "Keep the declaration"
        text = self.render_feedback(records, experience=[
            ([vivado_diagnostic_key(self.record)],
             {"supported_cause": "Duplicate", "corrective_actions": ["Keep the declaration"]})])
        self.assertEqual(text.count("Keep the declaration"), 1)
