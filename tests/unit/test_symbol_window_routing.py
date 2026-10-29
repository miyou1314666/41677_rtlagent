"""Symbol-window retrieval follows temporal semantics, not one word order."""

import unittest

from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import decompose_problem


class SymbolWindowRoutingTests(unittest.TestCase):
    def selected(self, text):
        problem = decompose_problem("Implement module TopModule. " + text, "")
        rules = RuntimeSkillCatalog().retrieve(problem["retrieval_features"], phase="generation")
        return {rule.metadata.id for rule in rules.rules}

    def test_equivalent_symbol_type_declarations(self):
        for declaration in (
            "Inputs are unsigned 2-bit symbols.",
            "Symbols are unsigned 2-bit values.",
            "Symbols are 3-bit values.",
            "Each symbol is a signed 4-bit input.",
        ):
            with self.subTest(declaration=declaration):
                self.assertIn("symbol_sequence_window", self.selected(
                    declaration + " Detect symbol patterns on accepted events."))

    def test_non_temporal_types_do_not_select_window(self):
        for text in (
            "Symbols are unsigned 2-bit values. Decode each input independently.",
            "A parallel comparator matches symbols against a constant table.",
            "Inputs are unsigned 2-bit values. Detect a sequence of enable pulses.",
        ):
            with self.subTest(text=text):
                self.assertNotIn("symbol_sequence_window", self.selected(text))

    def test_negated_symbol_type_does_not_select_window(self):
        self.assertNotIn("symbol_sequence_window", self.selected(
            "Symbols are not unsigned 2-bit values. Detect symbol patterns on accepted events."))

    def test_named_states_without_fsm_keyword(self):
        for text in (
            "Implement an event-routing machine with states S0..S3.",
            "Implement a control machine with named states IDLE, ACTIVE."
            " On an accepted request, transition from IDLE to ACTIVE.",
        ):
            with self.subTest(text=text):
                features = decompose_problem(text, "")["retrieval_features"]
                self.assertIn("finite_state_machine", features)
        self.assertNotIn("finite_state_machine", decompose_problem(
            "The machine reports a status code. Decode the code combinationally.", ""
        )["retrieval_features"])

    def test_per_edge_clear_and_same_output_assertion(self):
        for edge in ("every non-reset", "each clock", "every rising"):
            text = (f"On {edge} edge, done defaults to zero. "
                    "If a transaction completes, set done=1.")
            with self.subTest(edge=edge):
                self.assertIn("pulse", decompose_problem(text, "")["retrieval_features"])
        for text in (
            "On reset, done defaults to zero. If a transaction completes, set done=1.",
            "On each clock edge, done defaults to zero. If an error occurs, set error=1.",
            "On each clock edge, done holds its value. If a transaction completes, set done=1.",
            "The combinational output done defaults to zero. If enabled, set done=1.",
            "On each clock edge, done defaults to zero. If disabled, do not set done=1.",
        ):
            with self.subTest(text=text):
                self.assertNotIn("pulse", decompose_problem(text, "")["retrieval_features"])

    def test_indexed_roles_do_not_depend_on_event_names_or_order(self):
        for text in (
            "error[0] sticks on rejected push; error[1] sticks on rejected pop.",
            "status[3] indicates completion; status[0] reports overflow.",
            "flags[1] is set when a read fails; flags[0] is asserted on a write failure.",
        ):
            with self.subTest(text=text):
                self.assertIn("indexed_bit_roles", self.selected(text))
                self.assertNotIn("fifo_storage", self.selected(text))
        for text in (
            "Compute y = x[3] & x[0].",
            "Store the newest word in mem[0].",
            "error[0] is not asserted on a rejected request.",
        ):
            with self.subTest(text=text):
                self.assertNotIn("indexed_bit_roles", self.selected(text))
