"""Prompt-only indexing and evidence binding, without APIs or EDA tools."""

import copy
import re
import unittest

from agent.context.problem import annotate_referenced_requirements
from agent.context.prompts import build_messages
from agent.solver.requirements import bind_observation_requirements, source_requirements
from agent.solver.stages import decompose_problem


class RequirementIndexTests(unittest.TestCase):
    def assert_source_coverage(self, prompt, rows):
        covered = set()
        for row in rows:
            start, end = row["source_span"]["start"], row["source_span"]["end"]
            self.assertEqual(prompt[start:end], row["requirement"])
            self.assertEqual(row["source_line"], prompt.count("\n", 0, start) + 1)
            self.assertFalse(covered.intersection(range(start, end)))
            covered.update(range(start, end))
        self.assertTrue({i for i, char in enumerate(prompt) if not char.isspace()} <= covered)

    def test_dense_behavior_is_split_without_splitting_conditional_clauses(self):
        prompt = ("Implement a module named Receiver.\n - output digest (8 bits)\n"
                  "While idle, START opens a frame. If full, abort; otherwise accept. "
                  "Success updates digest. Failed frames retain digest.\n")
        rows = source_requirements(prompt)
        self.assertEqual(len(rows), 6)
        self.assertEqual(rows[2]["conditions"], ["While idle"])
        self.assertEqual(rows[3]["requirement"], "If full, abort; otherwise accept.")
        self.assertEqual(rows[4]["conditions"], [])
        self.assertTrue(all(not row["dependencies"] for row in rows))
        self.assert_source_coverage(prompt, rows)

    def test_no_hundred_line_cutoff(self):
        prompt = "\n".join(f"Rule {i}: preserve bit {i}." for i in range(140))
        rows = source_requirements(prompt)
        self.assertEqual(len(rows), 140)
        self.assertEqual(rows[-1]["source_line"], 140)
        self.assert_source_coverage(prompt, rows)

    def test_literals_quotes_and_code_are_preserved(self):
        prompt = ('Delay is 1.25 ns, e.g. one sample. Keep `bus.data` unchanged.\n'
                  'When tag == "a,b", hold.\n'
                  '```systemverilog\nassign y = a.b | c.d; // Keep. Both.\n```\n'
                  'assign y = a || b || c;\n')
        rows = source_requirements(prompt)
        self.assertEqual(len(rows), 5)
        self.assertEqual(rows[2]["conditions"], ['When tag == "a,b"'])
        self.assertEqual(rows[3]["category"], "evidence")
        self.assert_source_coverage(prompt, rows)

    def test_table_rows_depend_on_header_and_keep_column_order(self):
        prompt = "State | input=0 | input=1 | output\nA | B | A | 0\nB | A | B | 1\n"
        rows = source_requirements(prompt)
        self.assertEqual(rows[0]["dependencies"], [])
        self.assertEqual(rows[1]["dependencies"], ["R1"])
        self.assertEqual(rows[2]["dependencies"], ["R1"])
        self.assertEqual(rows[2]["requirement"], "B | A | B | 1")
        self.assert_source_coverage(prompt, rows)
        rendered = annotate_referenced_requirements(prompt, {"requirements": rows}, ["R3"])
        self.assertTrue(rendered.startswith("[R1] State |"))
        self.assertIn("[R3] B | A | B | 1", rendered)
        self.assertEqual(re.sub(r"\[R\d+\] ", "", rendered), prompt)

    def test_same_line_references_mark_exact_sentence_and_preserve_crlf(self):
        prompt = "  Reset clears q. Enable updates q. Otherwise hold.\r\n"
        rows = source_requirements(prompt)
        rendered = annotate_referenced_requirements(prompt, {"requirements": rows}, ["R2"])
        self.assertEqual(rendered, "  Reset clears q. [R2] Enable updates q. Otherwise hold.\r\n")
        self.assert_source_coverage(prompt, rows)

    def test_invalid_span_cannot_label_an_unrelated_sentence(self):
        prompt = "Reset clears q. Enable updates q."
        problem = {"requirements": source_requirements(prompt)}
        problem["requirements"][1]["source_span"]["start"] = 0
        with self.assertRaisesRegex(ValueError, "source span"):
            annotate_referenced_requirements(prompt, problem, ["R2"])

    def test_fence_labels_stay_outside_code_and_preserve_indentation_and_crlf(self):
        for fence, newline in (("```", "\n"), ("~~~", "\r\n"), ("````", "\r\n")):
            with self.subTest(fence=fence, newline=repr(newline)):
                block = newline.join((f"  {fence}verilog", "module T; endmodule", f"  {fence}"))
                prompt = "Implement module T." + newline + block + newline
                problem = decompose_problem(prompt, "")
                rendered = annotate_referenced_requirements(prompt, problem, ["R2"])
                self.assertEqual(rendered, "Implement module T." + newline + "[R2]" + newline
                                 + block + newline)
                bundle = build_messages(prompt, "", "module T; endmodule", "", 20_000,
                                        problem_definition=problem, repair_response=True,
                                        observation={"cause": {"owner": "candidate"}, "diagnostic": {
                                            "summary": "review code", "requirement_ids": ["R2"]}})
                self.assertIn(rendered, bundle.messages[-1]["content"])
                self.assert_source_coverage(prompt, problem["requirements"])
                # Archived line-only rows get the same formatting protection.
                for row in problem["requirements"]:
                    row.pop("source_span")
                self.assertEqual(annotate_referenced_requirements(prompt, problem, ["R2"]), rendered)

    def test_shorter_or_nonclosing_fences_do_not_split_a_code_block(self):
        prompt = "````verilog\n// Example:\n```\n```text\nmodule T; endmodule\n````\n"
        rows = source_requirements(prompt)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["requirement"], prompt.rstrip())
        self.assert_source_coverage(prompt, rows)

    def test_legacy_references_inside_code_are_grouped_outside_the_fence(self):
        prompt = "Implement module T.\n```sv\nmodule T;\nendmodule\n```\n"
        legacy = {"requirements": [
            {"id": "R1", "source_line": 3}, {"id": "R2", "source_line": 4}]}
        rendered = annotate_referenced_requirements(prompt, legacy, ["R2", "R1"])
        self.assertEqual(rendered, prompt.replace("```sv", "[R1][R2]\n```sv", 1))

    def test_referenced_unclosed_code_fence_still_starts_on_its_own_line(self):
        prompt = "```verilog\nmodule T; endmodule"
        rows = source_requirements(prompt)
        rendered = annotate_referenced_requirements(prompt, {"requirements": rows}, ["R1"])
        self.assertEqual(rendered, "[R1]\n" + prompt)

    def test_paragraph_membership_is_source_context_not_inherited_conditions(self):
        paragraph = ("In RUN: token 0 consumes one event.\r\n"
                     "Token 2 reloads the timer. In PAUSE: token 0 is ignored.")
        prompt = paragraph + "\r\n\r\nAbort always locks.\n"
        rows = source_requirements(prompt)
        self.assertEqual(len(rows), 4)
        for row in rows[:3]:
            span = row["source_paragraph"]
            self.assertEqual(prompt[span["start"]:span["end"]], paragraph)
        self.assertNotEqual(rows[3]["source_paragraph"], rows[0]["source_paragraph"])
        self.assertEqual(rows[0]["conditions"], ["In RUN"])
        self.assertEqual(rows[1]["conditions"], [])
        self.assertEqual(rows[2]["conditions"], ["In PAUSE"])
        self.assertTrue(all(not row["dependencies"] for row in rows))
        self.assert_source_coverage(prompt, rows)

    def test_tables_and_code_end_prose_paragraph_groups(self):
        prompt = ("Use this table.\nState | Input | Output\nA | 0 | 1\n"
                  "Use this code.\n```sv\nmodule T; endmodule\n```\n"
                  "Keep y unchanged.\nassign y = a;\nHold on stalls.\n")
        rows = source_requirements(prompt)
        for row in rows:
            if row["category"] == "evidence" or row["requirement"].startswith("assign"):
                self.assertNotIn("source_paragraph", row)
            else:
                self.assertEqual(row["source_paragraph"], row["source_span"])
        self.assert_source_coverage(prompt, rows)

    def test_actual_prompt_uses_exact_requirement_labels_without_duplicate_body(self):
        prompt = "Implement module Demo(input a, output y). Assign y = a. Hold nothing."
        problem = decompose_problem(prompt, "")
        observation = {"cause": {"owner": "candidate"},
                       "diagnostic": {"summary": "output mismatch", "requirement_ids": ["R2"]}}
        bundle = build_messages(prompt, "", "module Demo; endmodule", "", 20_000,
                                problem_definition=problem, observation=observation,
                                repair_response=True)
        user = bundle.messages[-1]["content"]
        self.assertIn(". [R2] Assign y = a. Hold nothing.", user)
        self.assertEqual(user.count("Assign y = a."), 1)


class RequirementBindingTests(unittest.TestCase):
    def setUp(self):
        self.problem = decompose_problem("Implement module Demo(input a, output y).\nAssign y=a.", "")

    def test_interface_rejection_binds_only_interface_scope(self):
        observation = {"cause": {"owner": "candidate"}, "gates": [
            {"name": "interface", "status": "failed", "requirement_ids": []}]}
        bind_observation_requirements(observation, self.problem)
        self.assertEqual(observation["gates"][0]["requirement_ids"], ["R1"])
        self.assertEqual(observation["gates"][0]["requirement_binding"]["basis"], "interface_contract")

    def test_only_known_reported_ids_are_bound_and_unresolved_ids_are_retained(self):
        observation = {"cause": {"owner": "candidate"}, "diagnostic": {
            "summary": "Mismatch on y", "requirement_ids": ["R2", "R999", "R2"]}}
        bind_observation_requirements(observation, self.problem)
        self.assertEqual(observation["diagnostic"]["requirement_ids"], ["R2"])
        self.assertEqual(observation["diagnostic"]["requirement_binding"]["unresolved_ids"], ["R999"])

    def test_signal_name_in_log_does_not_invent_behavioral_dependency(self):
        observation = {"cause": {"owner": "candidate"},
                       "diagnostic": {"summary": "syntax error near y", "requirement_ids": []}}
        bind_observation_requirements(observation, self.problem)
        self.assertEqual(observation["diagnostic"]["requirement_ids"], [])

    def test_environment_failure_is_not_bound_to_rtl_requirements(self):
        observation = {"cause": {"owner": "environment"},
                       "diagnostic": {"summary": "no license", "requirement_ids": []}}
        before = copy.deepcopy(observation)
        bind_observation_requirements(observation, self.problem)
        self.assertEqual(observation, before)


if __name__ == "__main__":
    unittest.main()
