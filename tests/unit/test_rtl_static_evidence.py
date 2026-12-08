"""Static evidence boundaries: legitimate alternatives must reach the compiler."""

import unittest

from agent.context.observation import model_additional_diagnostics, model_observation_view
from agent.solver.routing import next_stage
from agent.solver.stages import static_observation
from agent.tools.rtl import (
    check_mixed_output_drivers, check_retry_attempt_bound,
    check_retry_public_state_ownership, check_retry_undriven_state,
    module_code_view,
)
from agent.tools.types import ToolResult
from agent.verification.rtl import review_semantics


class StaticEvidenceTests(unittest.TestCase):
    def test_whole_and_partial_writes_in_distinct_processes_conflict(self):
        for declaration, publish in (("output logic [4:0] q", ""),
                                     ("output y", "logic [4:0] q; assign y=|q;")):
            for lhs in ("q[0]", "q[idx]", "q[3:1]"):
                with self.subTest(declaration=declaration, lhs=lhs):
                    source = (f"module TopModule(input [2:0] idx, input d, {declaration});\n"
                              + publish + "\nalways @* q=0;\n"
                              + f"always @* {lhs}=d;\nendmodule")
                    result = check_mixed_output_drivers(source, "TopModule")
                    self.assertEqual(result.status, "failed")
                    self.assertIn("`q`", result.summary)
                    self.assertEqual(result.evidence["location"]["line"], 4)

    def test_partial_writes_do_not_create_spurious_process_owners(self):
        for body in (
            "always @* begin q=0; q[idx]=d; end",
            "always @* q[1:0]=a; always @* q[4:2]=b;",
            "always @* q=a; always @* other=q[idx];",
            "always @* q=a; always @* other=(q[idx]==d);",
        ):
            with self.subTest(body=body):
                source = ("module TopModule(input [4:0] a,b, input [2:0] idx,input d,"
                          "output logic [4:0] q,other);" + body + " endmodule")
                self.assertEqual(check_mixed_output_drivers(source, "TopModule").status, "passed")

    def test_helper_writes_do_not_belong_to_top_output(self):
        top = ("module TopModule(input logic clk, d, output logic q);\n"
               "always_ff @(posedge clk) q <= d;\nendmodule\n")
        helper = ("module Helper(input logic clk, d, output logic q);\n"
                  "always_ff @(posedge clk) q <= d;\nendmodule\n")
        for source in (helper + top, top + helper):
            with self.subTest(source=source):
                self.assertEqual(check_mixed_output_drivers(
                    source, "TopModule").status, "passed")
                self.assertFalse(any(result.status == "failed" for _, result in
                                     review_semantics(source, "", "TopModule")))

    def test_target_conflict_keeps_original_line_number(self):
        source = ("module Helper;\nendmodule\n"
                  "module TopModule(input logic clk, d, output logic q);\n"
                  "always_ff @(posedge clk) q <= d;\n"
                  "always_comb q = d;\nendmodule\n")
        result = check_mixed_output_drivers(source, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["location"]["line"], 5)

    def test_unrelated_local_temporary_does_not_hide_multiple_writers(self):
        source = ("module TopModule(input logic clk, d, output logic q);\n"
                  "always_ff @(posedge clk) begin q <= 0; end\n"
                  "always_ff @(posedge clk) begin reg temp; temp = d; q <= temp; end\n"
                  "endmodule\n")
        result = check_mixed_output_drivers(source, "TopModule")
        self.assertEqual(result.status, "failed")
        self.assertIn("`q`", result.summary)

    def test_local_variable_named_like_output_is_not_a_second_writer(self):
        source = ("module TopModule(input logic clk, d, output logic q);\n"
                  "always_ff @(posedge clk) q <= d;\n"
                  "always_comb begin logic q; q = d; end\nendmodule\n")
        self.assertEqual(check_mixed_output_drivers(source, "TopModule").status, "passed")

    def test_unresolved_scopes_do_not_produce_name_based_failures(self):
        for body in ("function automatic logic f; logic q; q = 0; return q; endfunction",
                     "generate if (1) begin : local_scope logic q; end endgenerate",
                     "always_ff @(posedge clk) begin : local_scope logic q; q <= 0; end"):
            with self.subTest(body=body):
                source = ("module TopModule(input logic clk, output logic q);\n"
                          + body + "\nendmodule\n")
                self.assertIsNone(module_code_view(source, "TopModule"))
                self.assertFalse(any(result.status == "failed" for _, result in
                                     review_semantics(source, "", "TopModule")))

    def test_duplicate_or_nested_top_is_not_a_resolved_scope(self):
        self.assertIsNone(module_code_view(
            "module TopModule; endmodule module TopModule; endmodule", "TopModule"))
        self.assertIsNone(module_code_view(
            "module TopModule; module Inner; endmodule endmodule", "TopModule"))

    def test_unsupported_declarations_are_left_to_compiler(self):
        for declaration in ("integer current_attempts_used = 0;",
                            "typedef logic [2:0] counter_t; counter_t current_attempts_used;",
                            "logic [2:0] current_attempts_used [0:1];",
                            "logic current_attempts_used; Helper u(clk, current_attempts_used);"):
            with self.subTest(declaration=declaration):
                source = ("module TopModule(input logic clk, output logic busy);\n"
                          + declaration + "\n"
                          "always_ff @(posedge clk) busy <= current_attempts_used == 0;\n"
                          "endmodule\n")
                self.assertIsNone(check_retry_undriven_state(
                    source, "TopModule", ["retry_controller"]))

    def test_case_item_assignment_is_a_driver(self):
        source = ("module TopModule(input logic clk, choose, output logic busy);\n"
                  "logic x;\nalways_ff @(posedge clk) begin\n"
                  "case (choose) 0: x <= 0; 1: x <= 1; endcase\n"
                  "busy <= x;\nend\nendmodule\n")
        self.assertEqual(check_retry_undriven_state(
            source, "TopModule", ["retry_controller"]).status, "passed")

    def test_zero_based_retries_are_not_forced_to_start_at_one(self):
        prompt = "Allow 1 + max_retries attempts. The counter records retries used."
        for name in ("retries_used", "attempt_count", "n"):
            source = ("module TopModule(input logic clk, start, input logic [2:0] max_retries);\n"
                      f"logic [2:0] {name};\nalways_ff @(posedge clk) begin\n"
                      f"if (start) {name} <= 0;\n"
                      f"else if ({name} < max_retries) {name} <= {name} + 1;\n"
                      "end\nendmodule\n")
            with self.subTest(name=name):
                self.assertIsNone(check_retry_attempt_bound(
                    source, prompt, ["retry_controller"]))

    def test_partial_write_is_not_reported_as_no_driver(self):
        source = ("module TopModule(input logic clk, output logic busy);\n"
                  "logic [1:0] x;\nalways_ff @(posedge clk) begin\n"
                  "x[0] <= 1; x[1] <= 0; busy <= x[0];\nend\nendmodule\n")
        self.assertEqual(check_retry_undriven_state(
            source, "TopModule", ["retry_controller"]).status, "passed")

    def test_concatenated_assignment_drives_each_declared_variable(self):
        source = ("module TopModule(input logic clk, input logic [1:0] data, output logic busy);\n"
                  "logic a, b;\nalways_ff @(posedge clk) begin\n"
                  "{a, b} <= data; busy <= a | b;\nend\nendmodule\n")
        self.assertEqual(check_retry_undriven_state(
            source, "TopModule", ["retry_controller"]).status, "passed")

    def test_another_increment_path_prevents_a_single_branch_bound_claim(self):
        source = ("module TopModule(input logic clk, start, input logic [2:0] max_retries);\n"
                  "logic [2:0] n;\nalways_ff @(posedge clk) begin\n"
                  "if (start) n <= 1; else if (n < max_retries) n <= n + 1;\n"
                  "else if (n == max_retries) n <= n + 1;\nend\nendmodule\n")
        prompt = "Allow 1 + max_retries attempts. n counts all attempts."
        self.assertIsNone(check_retry_attempt_bound(source, prompt, ["retry_controller"]))

    def test_negated_comparison_does_not_mean_strict_retry_bound(self):
        source = ("module TopModule(input logic clk, start, input logic [2:0] max_retries);\n"
                  "logic [2:0] n;\nalways_ff @(posedge clk) begin\n"
                  "if (start) n <= 1; else if (!(n < max_retries)) n <= n + 1;\n"
                  "end\nendmodule\n")
        prompt = "Allow 1 + max_retries attempts. n counts all attempts."
        self.assertIsNone(check_retry_attempt_bound(source, prompt, ["retry_controller"]))

    def test_counter_role_is_not_taken_from_a_negated_requirement(self):
        prompt = ("Allow 1 + max_retries attempts. n does not count all attempts "
                  "including the initial attempt; it counts retries only.")
        source = ("module TopModule(input logic clk, input logic [2:0] max_retries);\n"
                  "logic [2:0] n;\nalways_ff @(posedge clk) begin\n"
                  "n <= 1; if (n < max_retries) n <= n + 1;\nend\nendmodule\n")
        self.assertIsNone(check_retry_attempt_bound(source, prompt, ["retry_controller"]))

    def test_other_counter_role_and_monitor_comparison_do_not_trigger_repair(self):
        source = ("module TopModule(input logic clk, input logic [2:0] max_retries);\n"
                  "logic [2:0] n; logic flag;\nalways_ff @(posedge clk) begin\n"
                  "n <= 1; if (n < max_retries) flag <= 1;\nend\nendmodule\n")
        for prompt in ("Allow 1 + max_retries attempts. n counts retries; m counts all attempts.",
                       "Allow 1 + max_retries attempts. n counts all attempts."):
            with self.subTest(prompt=prompt):
                self.assertIsNone(check_retry_attempt_bound(source, prompt, ["retry_controller"]))

    def test_explicit_total_count_error_is_independent_of_counter_name(self):
        for name in ("attempt_count", "n"):
            source = ("module TopModule(input logic clk, start, input logic [2:0] max_retries);\n"
                      f"logic [2:0] {name};\nalways_ff @(posedge clk) begin\n"
                      f"if (start) {name} <= 1;\n"
                      f"else if ({name} < max_retries) {name} <= {name} + 1;\n"
                      "end\nendmodule\n")
            prompt = (f"Allow 1 + max_retries attempts. {name} counts all attempts, "
                      "including the initial attempt.")
            with self.subTest(name=name):
                result = check_retry_attempt_bound(source, prompt, ["retry_controller"])
                self.assertEqual(result.status, "failed")
                self.assertNotIn("single retained", result.summary)

    def test_mirror_with_overrides_is_advisory_and_reaches_vivado(self):
        source = ("module TopModule(input logic clk, start, finish, output logic busy);\n"
                  "logic state;\nalways_ff @(posedge clk) begin\n"
                  "state <= start; busy <= state;\n"
                  "if (start) busy <= 1; if (finish) busy <= 0;\n"
                  "end\nendmodule\n")
        result = check_retry_public_state_ownership(source, "TopModule", ["retry_controller"])
        self.assertEqual(result.status, "passed")
        self.assertTrue(result.evidence["advisory"])
        self.assertFalse(result.retryable)
        self.assertNotIn("sole retained state", result.summary)
        results = review_semantics(source, "", "TopModule", features=["retry_controller"])
        passed = ToolResult("passed", "ok")
        observation = static_observation("attempt_001", "c" * 64, passed, passed,
                                         semantic_results=results, source=source)
        self.assertEqual(observation["status"], "passed")
        self.assertTrue(observation["eligible_for_vivado"])
        self.assertEqual(next_stage("static_check", observation, round_number=1,
                                    round_limit=3, remaining_s=100), "vivado_verification")
        primary = model_observation_view(observation)
        self.assertEqual(model_additional_diagnostics(observation, primary), [])


if __name__ == "__main__":
    unittest.main()
