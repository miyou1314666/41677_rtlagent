"""Numbered prompt views preserve pure candidate and diagnostic coordinates."""

from copy import deepcopy
import hashlib
import unittest

from agent.context.prompts import build_messages
from agent.solver.candidates import extract_candidate
from tests.prompt_assertions import assert_numbered_source


class NumberedPromptTests(unittest.TestCase):
    def test_physical_lines_include_blanks_and_preserve_other_whitespace(self):
        for newline in ("\n", "\r\n", "\r"):
            for trailing in ("", newline):
                with self.subTest(newline=repr(newline), trailing=bool(trailing)):
                    source = newline.join(["module TopModule;", "", "\twire a;\f", "endmodule"]) + trailing
                    bundle = build_messages("Implement TopModule.", "", source, "", 20000,
                                            repair_response=True)
                    text = bundle.messages[-1]["content"]
                    self.assertIn("1 | module TopModule;\n2 | \n3 | \twire a;\f\n4 | endmodule\n", text)
                    self.assertNotIn("5 |", text)
                    assert_numbered_source(self, text, source)

    def test_display_does_not_change_candidate_extraction_or_diagnostic_binding(self):
        source = "module TopModule;\n\fwire a;\nassign a=0;\nendmodule\n"
        digest = hashlib.sha256(source.encode()).hexdigest()
        record = {"stage": "compile", "severity": "error", "message": "fault in assignment",
                  "diagnostic_codes": [], "source_sha256": digest,
                  "location": {"file": "candidate.sv", "line": 3}}
        observation = {"candidate_hash": "sha256:" + digest, "outcome": "failed",
                       "cause": {"owner": "candidate", "actionable": True},
                       "stages": [{"name": "compile", "outcome": "failed"}],
                       "diagnostic": {**record, "summary": record["message"]},
                       "vivado_diagnostics": [record]}
        before = deepcopy(observation)
        bundle = build_messages("Implement TopModule.", "", source, "", 20000,
                                observation=observation, repair_response=True)
        text = bundle.messages[-1]["content"]
        self.assertIn("3 | assign a=0;", text)
        self.assertIn("Error 1: Current source line 3", text)
        self.assertEqual(text.count("assign a=0;"), 1)
        self.assertEqual(observation, before)
        self.assertIn("Return complete RTL without line numbers", bundle.messages[0]["content"])
        extracted = extract_candidate("```verilog\n" + source + "```\n")
        self.assertEqual(extracted.source, source)

    def test_actual_numbered_messages_reach_token_counter(self):
        class Counter:
            metadata = {"safety_margin_tokens": 0}

            def count(self, messages):
                self.last = deepcopy(messages)
                return sum(len(item["content"]) for item in messages)

        counter = Counter()
        source = "module TopModule;\nendmodule\n"
        bundle = build_messages("Implement TopModule.", "", source, "", 20000,
                                repair_response=True, token_counter=counter)
        self.assertEqual(counter.last, bundle.messages)
        self.assertEqual(bundle.manifest["estimated_input_tokens"],
                         sum(len(item["content"]) for item in bundle.messages))
        assert_numbered_source(self, counter.last[-1]["content"], source)

    def test_first_generation_has_no_numbering_instruction(self):
        bundle = build_messages("Implement TopModule.", "", "", "", 20000)
        self.assertNotIn("line numbers", bundle.messages[0]["content"])
        self.assertNotIn("## Current source", bundle.messages[-1]["content"])


if __name__ == "__main__":
    unittest.main()
