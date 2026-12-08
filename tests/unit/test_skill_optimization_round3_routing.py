"""Explicit output packing selects mapping without broadening unrelated lanes."""

import unittest

from agent.context.runtime_skills import RuntimeSkillCatalog
from agent.solver.stages import decompose_problem


class OutputPackingRoutingTests(unittest.TestCase):
    def selected(self, prompt, phase):
        problem = decompose_problem(prompt, "module TopModule(input [35:0] x, output [47:0] y);")
        return {rule.metadata.id for rule in RuntimeSkillCatalog().retrieve(
            problem["retrieval_features"], phase=phase).rules}

    def test_explicit_value_and_index_packing_loads_mapping(self):
        for prompt in (
            "Sort six signed values and pack sorted values into nine-bit output slots.",
            "Pack ranked indices into four-bit slots regardless of the internal ID width.",
            "Unpack unsigned lanes from the incoming bus in the specified order.",
            "The output packs the result values into independently padded slots.",
            "Compute each result and pack results into the output bus.",
        ):
            for phase in ("generation", "repair"):
                with self.subTest(prompt=prompt, phase=phase):
                    self.assertIn("packing_mapping", self.selected(prompt, phase))

    def test_unrelated_lane_and_pack_descriptions_do_not_load_mapping(self):
        for prompt in (
            "Add six signed lanes independently and return their sum.",
            "Choose the highest ranked index and return only that index.",
            "Count shipping packs and keep a running total.",
        ):
            for phase in ("generation", "repair"):
                with self.subTest(prompt=prompt, phase=phase):
                    self.assertNotIn("packing_mapping", self.selected(prompt, phase))

    def test_negated_packing_does_not_select_mapping(self):
        for prompt in (
            "Return one selected lane. Do not pack sorted values.",
            "Compute a sum without packing indices.",
            "Do not unpack unsigned lanes; return the bus unchanged.",
        ):
            for phase in ("generation", "repair"):
                with self.subTest(prompt=prompt, phase=phase):
                    self.assertNotIn("packing_mapping", self.selected(prompt, phase))


if __name__ == "__main__":
    unittest.main()
