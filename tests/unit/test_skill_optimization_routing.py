"""Independent requirement controls for the new domain routes; no live dependencies."""

import unittest

from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import decompose_problem


class SkillOptimizationRoutingTests(unittest.TestCase):
    def selected(self, prompt, phase="generation"):
        problem = decompose_problem(prompt, "module TopModule(input clk, output y);")
        return RuntimeSkillCatalog().retrieve(problem["retrieval_features"], phase=phase)

    def test_arbitrary_fifo_depths_have_storage_knowledge_in_both_model_stages(self):
        for depth in (1, 3, 5, 8, 17):
            for phase in ("generation", "repair"):
                with self.subTest(depth=depth, phase=phase):
                    selection = self.selected(f"Implement a FIFO with depth {depth}. "
                                              "On each clock edge accept push and pop.", phase)
                    ids = {rule.metadata.id for rule in selection.rules}
                    self.assertIn("fifo_storage", ids)
                    self.assertIn("sequential_base", ids)
                    self.assertNotIn("two_entry_fifo_template", ids)

    def test_bus_ram_stack_and_negated_fifo_do_not_receive_ring_queue_recipe(self):
        for prompt in (
            "Implement a ready/valid handshake with backpressure.",
            "Implement a RAM with five locations and two read ports.",
            "Implement a last-in-first-out stack with depth five.",
            "Implement a register, not a FIFO.",
            "No FIFOs or handshakes are required; capture d on each clock.",
        ):
            with self.subTest(prompt=prompt):
                self.assertNotIn("fifo_storage", {r.metadata.id for r in self.selected(prompt).rules})

    def test_two_entry_fifo_retains_existing_scoped_knowledge(self):
        selection = self.selected("Implement a two-entry FIFO with ready/valid handshake.")
        ids = {rule.metadata.id for rule in selection.rules}
        self.assertIn("two_entry_fifo", ids)
        self.assertNotIn("fifo_storage", ids)

    def test_spelled_out_fifo_semantics_also_route_storage_knowledge(self):
        selection = self.selected("Implement first-in-first-out storage for five words.")
        self.assertIn("fifo_storage", {r.metadata.id for r in selection.rules})

    def test_rotation_routes_bit_mapping_without_inventing_storage(self):
        for text in ("Rotate the input word left by one bit.",
                     "Compute a right rotation of the input vector."):
            with self.subTest(text=text):
                ids = {r.metadata.id for r in self.selected(text).rules}
                self.assertIn("bit_rotation", ids)
                self.assertNotIn("packing_mapping", ids)
                self.assertNotIn("serial_capture", ids)
                self.assertNotIn("fifo_storage", ids)

    def test_negated_rotation_does_not_route_bit_mapping(self):
        selection = self.selected("Implement a combinational mux. Do not rotate the input.")
        self.assertNotIn("bit_rotation", {r.metadata.id for r in selection.rules})


if __name__ == "__main__":
    unittest.main()
