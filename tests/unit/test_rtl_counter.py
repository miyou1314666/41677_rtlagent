"""Conservative counter transition-pulse anti-pattern checks."""

import unittest

from agent.solver.routing import next_stage
from agent.solver.stages import static_observation
from agent.tools.rtl import check_counter_transition_pulse
from agent.verification.rtl import review_text


FEATURES = ["sequential", "counter_rollover"]
PROMPT = (
    "Implement TopModule. If en is 1 and count is greater than 0, decrement "
    "count by 1. Assert done_pulse for exactly one cycle only when the "
    "transition is 1 to 0. Otherwise done_pulse is 0."
)
INTERFACE = (
    "module TopModule(input logic clk, input logic rst_n, input logic en, "
    "output logic [7:0] count, output logic done_pulse);"
)
BAD = (INTERFACE + "\nalways_ff @(posedge clk or negedge rst_n) begin\n"
       "  if (!rst_n) begin count <= 0; done_pulse <= 0; end\n"
       "  else if (en && count > 8'h0) begin\n"
       "    count <= count - 8'h1;\n"
       "    done_pulse <= 1'b1;\n"
       "  end else done_pulse <= 1'b0;\nend\nendmodule\n")
GOOD = BAD.replace("done_pulse <= 1'b1;", "done_pulse <= (count == 8'h1);")


class CounterTransitionPulseStaticTests(unittest.TestCase):
    def test_every_positive_decrement_pulse_is_candidate_error(self):
        result = check_counter_transition_pulse(
            BAD, PROMPT, "TopModule", FEATURES)
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-COUNTER-PULSE-001")
        self.assertEqual(result.evidence["location"],
                         {"file": "candidate.sv", "line": 6})
        self.assertIn("sampled pre-update count being exactly 1", result.summary)

    def test_common_internal_port_aliases_are_checked(self):
        aliased = (INTERFACE + "\nlogic [7:0] count_reg;\n"
                   "logic done_pulse_reg;\n"
                   "always_ff @(posedge clk or negedge rst_n) begin\n"
                   "  if (!rst_n) begin count_reg <= 0; done_pulse_reg <= 0; end\n"
                   "  else if (en && count_reg > 0) begin\n"
                   "    count_reg <= count_reg - 1;\n"
                   "    done_pulse_reg <= 1'b1;\n"
                   "  end else done_pulse_reg <= 0;\nend\n"
                   "assign count = count_reg;\n"
                   "assign done_pulse = done_pulse_reg;\nendmodule\n")
        self.assertEqual(check_counter_transition_pulse(
            aliased, PROMPT, "TopModule", FEATURES).status, "failed")
        unconnected = aliased.replace("assign count = count_reg;\n", "").replace(
            "assign done_pulse = done_pulse_reg;\n", "")
        self.assertEqual(check_counter_transition_pulse(
            unconnected, PROMPT, "TopModule", FEATURES).status, "passed")

    def test_exact_transition_predicates_and_nested_qualification_are_not_rejected(self):
        nested = BAD.replace(
            "done_pulse <= 1'b1;",
            "if (count == 8'h1) done_pulse <= 1'b1;\n"
            "    else done_pulse <= 1'b0;")
        for source in (GOOD, nested):
            with self.subTest(source=source):
                self.assertEqual(check_counter_transition_pulse(
                    source, PROMPT, "TopModule", FEATURES).status, "passed")

    def test_gate_requires_affirmed_feature_and_explicit_only_transition(self):
        self.assertIsNone(check_counter_transition_pulse(
            BAD, PROMPT, "TopModule", []))
        broad_prompt = (
            "Implement a counter and assert done_pulse on each enabled decrement.")
        self.assertIsNone(check_counter_transition_pulse(
            BAD, broad_prompt, "TopModule", FEATURES))
        comment_only = GOOD.replace(
            "done_pulse <= (count == 8'h1);",
            "// done_pulse <= 1'b1;\n    done_pulse <= (count == 8'h1);")
        self.assertEqual(check_counter_transition_pulse(
            comment_only, PROMPT, "TopModule", FEATURES).status, "passed")

    def test_failed_gate_records_code_and_enters_existing_repair_route(self):
        standalone, interface_result, arithmetic, counter = review_text(
            BAD, PROMPT, INTERFACE, "TopModule", features=FEATURES)
        observation = static_observation(
            "attempt_001", "b" * 64, standalone, interface_result,
            arithmetic_result=arithmetic, counter_result=counter, source=BAD)
        failed = [gate for gate in observation["gates"]
                  if gate["status"] == "failed"]
        self.assertEqual([gate["name"] for gate in failed],
                         ["counter_transition_pulse"])
        self.assertEqual(failed[0]["diagnostic_code"],
                         "FODEX-STATIC-COUNTER-PULSE-001")
        self.assertEqual(next_stage(
            "static_check", observation, round_number=1, round_limit=3,
            remaining_s=10), "error_memory_retrieval")


if __name__ == "__main__":
    unittest.main()
