"""Preserve the archived explicit output contract and unchanged task inputs."""

import hashlib
from pathlib import Path
import unittest

from agent.context.prompts import build_messages, infer_top
from agent.run.context_metrics import ContextBudgetExceeded


SPEC = "Implement ActualTop: output result is the inverse of input data."
INTERFACE = "module ActualTop(input wire data, output wire result);"
PARENT = (INTERFACE + '\nlocalparam NOTE = "// literal /* text */";\n'
          "assign result = data;\nendmodule\n")
ARCHIVED_SYSTEM = (Path(__file__).parents[1] / "fixtures/initial_system_policy_020.txt").read_bytes().decode("utf-8")


class OutputFormatTests(unittest.TestCase):
    def request(self, *, stage_instructions="", max_chars=20_000, **options):
        return build_messages(
            SPEC, INTERFACE, PARENT if options.get("repair_response") else "",
            "", max_chars, stage_instructions=stage_instructions, **options)

    def test_explicit_archived_contract_is_shared_and_real_inputs_are_preserved(self):
        formats = []
        for options in ({}, {"repair_response": True, "repair_full_source": True},
                        {"repair_response": True, "response_feedback": "patch context mismatch"}):
            for skill in ("", "Preserve the specified reset and latency."):
                with self.subTest(options=options, skill=bool(skill)):
                    bundle = self.request(stage_instructions=skill, **options)
                    system, user = (m["content"] for m in bundle.messages)
                    if not skill:
                        self.assertEqual(system, ARCHIVED_SYSTEM)
                    self.assertIn("Do not generate // line comments or /* ... */ block comments", system)
                    self.assertIn("These markers inside string literals are not comments.", system)
                    self.assertIn("placeholders, TODOs or ellipses", system)
                    self.assertIn("not examples, alternative implementations or intermediate drafts", system)
                    self.assertIn("Do not output explanations, reasoning or self-corrections", system)
                    self.assertIn("with all declarations, statements and endmodule statements", system)
                    self.assertNotIn("FormatExample", system)
                    self.assertNotIn("Example request", system)
                    self.assertIn(SPEC, user)
                    self.assertIn(INTERFACE, user)
                    self.assertEqual(infer_top(SPEC, INTERFACE), "ActualTop")
                    if options:
                        self.assertEqual(user.count(PARENT), 1)
                    formats.append(next(s["sha256"] for s in bundle.manifest["sections"]
                                        if s["name"] == "output_format"))
        self.assertEqual(len(set(formats)), 1)

    def test_duplicate_recovery_uses_the_same_explicit_full_source_contract(self):
        digest = "sha256:" + hashlib.sha256(PARENT.encode()).hexdigest()
        ref = "attempts/attempt_002/observations/static.json"
        observation = {"attempt_id": "attempt_002", "candidate_hash": digest,
                       "archive_ref": ref, "outcome": "failed",
                       "cause": {"owner": "candidate", "actionable": True, "retryable": True},
                       "diagnostic": {"summary": "output does not invert input"}}
        for ident, repeated_hash in (("attempt_002", digest), ("attempt_001", "sha256:" + "0" * 64)):
            with self.subTest(repeated=ident):
                bundle = self.request(repair_response=True, observation=observation,
                                      duplicate_feedback={
                                          "parent_attempt_id": "attempt_002", "parent_candidate_hash": digest,
                                          "repeated_attempt_id": ident, "repeated_candidate_hash": repeated_hash,
                                          "observation_ref": ref})
                self.assertEqual(bundle.messages[0], self.request().messages[0])
                self.assertIn(PARENT, bundle.messages[1]["content"])
                self.assertIn("output does not invert input", bundle.messages[1]["content"])

    def test_patch_request_has_no_example_or_protocol_change(self):
        bundle = self.request(repair_response=True)
        system = bundle.messages[0]["content"]
        self.assertNotIn("FormatExample", system)
        self.assertNotIn("Example request", system)
        section = next(s for s in bundle.manifest["sections"] if s["name"] == "output_format")
        # Recorded before this prompt-only change; protects the complete patch contract.
        self.assertEqual(section["sha256"],
                         "sha256:c0f7696d7b3cc834e74ac6f0e54ce6eae69c8372e7785a82ad09f9d82a3495be")

    def test_restored_contract_is_measured_and_mandatory_inputs_survive_exact_budget(self):
        options = {"repair_response": True, "repair_full_source": True}
        base = self.request(**options)
        self.assertEqual(base.manifest["total_chars"],
                         sum(len(m["content"]) for m in base.messages))
        section = next(s for s in base.manifest["sections"] if s["name"] == "output_format")
        archived_format = ARCHIVED_SYSTEM[ARCHIVED_SYSTEM.index("\n## Output for this request"):]
        self.assertEqual(section["chars"], len(archived_format))
        self.assertEqual(section["sha256"],
                         "sha256:" + hashlib.sha256(archived_format.encode("utf-8")).hexdigest())
        for limits in ({"max_chars": base.manifest["total_chars"]},
                       {"max_context_tokens": base.manifest["estimated_input_tokens"]}):
            with self.subTest(limits=limits):
                self.assertEqual(self.request(**options, **limits).messages, base.messages)
        with self.assertRaises(ContextBudgetExceeded):
            self.request(**options, max_chars=base.manifest["total_chars"] - 1)


if __name__ == "__main__":
    unittest.main()
