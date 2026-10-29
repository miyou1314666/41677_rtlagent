"""All generation and repair requests require complete RTL and preserve task inputs."""

import hashlib
import unittest

from tests.prompt_assertions import assert_numbered_source

from agent.context.prompts import build_messages, infer_top
from agent.run.context_metrics import ContextBudgetExceeded


SPEC = "Implement ActualTop: output result is the inverse of input data."
INTERFACE = "module ActualTop(input wire data, output wire result);"
PARENT = (INTERFACE + '\nlocalparam NOTE = "// literal /* text */";\n'
          "assign result = data;\nendmodule\n")
NUMBERING_RULE = ("- Current source uses 'line | code' for diagnostic references only. "
                  "Return complete RTL without line numbers or these display prefixes.\n")


class OutputFormatTests(unittest.TestCase):
    def test_sample_edge_contract_is_shared_without_changing_full_source_format(self):
        sections = []
        for skills in ("", "Preserve the specified latency."):
            for repair in (False, True):
                request = self.request(stage_instructions=skills, repair_response=repair)
                system = request.messages[0]["content"]
                self.assertIn("sampling edge n, not n+1", system)
                self.assertIn("align data, valid and bubbles", system)
                self.assertIn("Trace fields across updates to required outputs or discard", system)
                self.assertIn(SPEC, request.messages[1]["content"])
                sections.append(next(s["sha256"] for s in request.manifest["sections"]
                                     if s["name"] == "system_policy"))
        self.assertEqual(len(set(sections)), 1)

    def request(self, *, stage_instructions="", max_chars=20_000, **options):
        return build_messages(
            SPEC, INTERFACE, PARENT if options.get("repair_response") else "",
            "", max_chars, stage_instructions=stage_instructions, **options)

    def test_explicit_archived_contract_is_shared_and_real_inputs_are_preserved(self):
        formats = {False: set(), True: set()}
        for options in ({}, {"repair_response": True},
                        {"repair_response": True, "response_feedback": "patch context mismatch"}):
            for skill in ("", "Preserve the specified reset and latency."):
                with self.subTest(options=options, skill=bool(skill)):
                    bundle = self.request(stage_instructions=skill, **options)
                    system, user = (m["content"] for m in bundle.messages)
                    if options:
                        self.assertIn(NUMBERING_RULE, system)
                    else:
                        self.assertNotIn(NUMBERING_RULE, system)
                    if not skill:
                        self.assertEqual(system.replace(NUMBERING_RULE, ""),
                                         self.request().messages[0]["content"])
                    self.assertIn("Do not generate // line comments or /* ... */ block comments", system)
                    self.assertIn("These markers inside string literals are not comments.", system)
                    self.assertIn("placeholders, TODOs or ellipses", system)
                    self.assertIn("not examples, alternative implementations or intermediate drafts", system)
                    self.assertIn("Do not output explanations, reasoning or self-corrections", system)
                    self.assertIn("with all declarations, statements and endmodule statements", system)
                    self.assertNotIn("```diff", system)
                    self.assertNotRegex(system.lower(), r"\b(?:diff|patch|patches)\b")
                    self.assertNotIn("Example request", system)
                    self.assertIn(SPEC, user)
                    self.assertIn(INTERFACE, user)
                    self.assertEqual(infer_top(SPEC, INTERFACE), "ActualTop")
                    if options:
                        assert_numbered_source(self, user, PARENT)
                    formats[bool(options)].add(next(s["sha256"] for s in bundle.manifest["sections"]
                                                    if s["name"] == "output_format"))
        self.assertEqual([len(group) for group in formats.values()], [1, 1])
        self.assertNotEqual(formats[False], formats[True])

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
                self.assertIn(NUMBERING_RULE, bundle.messages[0]["content"])
                self.assertEqual(bundle.messages[0]["content"].replace(NUMBERING_RULE, ""),
                                 self.request().messages[0]["content"])
                assert_numbered_source(self, bundle.messages[1]["content"], PARENT)
                self.assertIn("output does not invert input", bundle.messages[1]["content"])

    def test_repair_requires_complete_source_without_patch_instructions(self):
        system = self.request(repair_response=True).messages[0]["content"]
        self.assertIn(NUMBERING_RULE, system)
        self.assertEqual(system.replace(NUMBERING_RULE, ""), self.request().messages[0]["content"])
        self.assertIn("Return ONLY one complete verilog code fence", system)
        for text in ("```diff", "--- previous.sv", "@@ -", "Hunk line counts"):
            self.assertNotIn(text, system)

    def test_restored_contract_is_measured_and_mandatory_inputs_survive_exact_budget(self):
        options = {"repair_response": True}
        base = self.request(**options)
        self.assertEqual(base.manifest["total_chars"],
                         sum(len(m["content"]) for m in base.messages))
        section = next(s for s in base.manifest["sections"] if s["name"] == "output_format")
        system = base.messages[0]["content"]
        archived_format = system[system.index("\n## Output for this request"):]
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
