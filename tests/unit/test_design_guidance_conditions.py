"""Requirement-grounded design selection, with no model or HDL tool."""

from copy import deepcopy
from pathlib import Path
import unittest

from agent.context.experience import catalog_snapshot
from agent.solver.stages import decompose_problem, design_guidance


class DesignGuidanceConditionTests(unittest.TestCase):
    def setUp(self):
        # A fixed reviewed oracle keeps these matching assertions independent
        # of later knowledge additions and temporary experiments.
        root = Path(__file__).resolve().parents[1] / "fixtures/reviewed_experience"
        self.catalog, self.snapshot = catalog_snapshot((
            root / "design-lessons.json", root / "error-lessons.json"))

    def retrieve(self, text, *, features=None, catalog=None):
        # 故意给题目加上某个标签，检查程序是否仍会核对题目原文，而不是只看标签选经验。
        problem = decompose_problem("Implement module TopModule.\n" + text, "")
        if features is not None:
            problem["retrieval_features"] = features
        return design_guidance(problem, catalog or self.catalog, self.snapshot)

    def memory_ids(self, result):
        return [identifier for item in result["guidance"] for identifier in item["memory_ids"]]

    def test_reviewed_combinational_patterns_keep_their_valid_matches(self):
        result = self.retrieve(
            "Implement combinational logic with no clock or reset.\n"
            "Compute a bitwise AND vector and a scalar logical OR.\n"
            "Concatenate the two vector fields in the specified order.")
        self.assertEqual(set(self.memory_ids(result)),
                         {"vector-operator-semantics", "explicit-vector-packing"})
        self.assertTrue(all(item["applies_to_requirement_ids"] for item in result["guidance"]))

    def test_packing_pattern_stays_within_its_reviewed_combinational_scope(self):
        for text in (
                "On each rising edge, concatenate the two input fields into the output.",
                "Concatenate the two fields into a registered output.",
                "On each rising  edge, concatenate the fields into the output.",
                "On each falling\nedge, concatenate the fields into the output.",
                "Implement combinational status logic and clocked data logic. "
                "Concatenate the fields on the next clock.",
                "Concatenate the fields into the output."):
            with self.subTest(text=text):
                self.assertNotIn("explicit-vector-packing", self.memory_ids(self.retrieve(text)))

    def test_denied_packing_does_not_become_a_feature(self):
        for phrase in ("Do not concatenate the fields.",
                       "Use no bit packing.", "Concatenation is not required."):
            with self.subTest(phrase=phrase):
                result = self.retrieve("Implement combinational logic. " + phrase)
                self.assertNotIn("vector_packing", result["query"]["features"])
                self.assertNotIn("explicit-vector-packing", self.memory_ids(result))

    def test_binding_keeps_affirmed_requirement_and_excludes_denied_one(self):
        result = self.retrieve(
            "Implement combinational logic.\n"
            "Do not concatenate the control flags.\n"
            "Concatenate the two data fields in the specified order.")
        self.assertEqual(self.memory_ids(result), ["explicit-vector-packing"])
        self.assertEqual(result["guidance"][0]["applies_to_requirement_ids"], ["R4"])

    def test_negation_does_not_cross_requirement_lines(self):
        result = self.retrieve(
            "No clock or reset\n"
            "Combinational logic concatenates the fields in the specified order.")
        self.assertEqual(self.memory_ids(result), ["explicit-vector-packing"])
        self.assertEqual(result["query"]["features"], ["combinational", "vector_packing"])

    def test_wrapped_denial_remains_denied_in_features_and_requirement_binding(self):
        for text in ("Do not use\nbitwise or logical OR operators.",
                     "Do not use bitwise or\nlogical OR operators.",
                     "Do not use bitwise,\nlogical OR operators."):
            with self.subTest(text=text):
                result = self.retrieve("Implement combinational logic.\n" + text)
                self.assertEqual(result["status"], "empty")
                self.assertNotIn("vector_bitwise_logic", result["query"]["features"])
                self.assertNotIn("scalar_logical_logic", result["query"]["features"])
                forced = self.retrieve(text, features=[
                    "combinational", "vector_bitwise_logic", "scalar_logical_logic"])
                self.assertEqual(forced["status"], "empty")

    def test_feature_labels_cannot_replace_requirement_evidence(self):
        for text in (
                "Forward the input to the output.",
                "Implement combinational logic. Do not concatenate the fields."):
            with self.subTest(text=text):
                result = self.retrieve(text, features=["combinational", "vector_packing"])
                self.assertEqual(result["status"], "empty")

    def test_every_required_feature_needs_affirmed_evidence(self):
        catalog = deepcopy(self.catalog)
        result = self.retrieve(
            "Compute a bitwise AND. Do not use logical OR.",
            features=["combinational", "vector_bitwise_logic", "scalar_logical_logic"],
            catalog=catalog)
        self.assertEqual(result["status"], "empty")

    def test_empty_current_requirements_never_receive_guidance(self):
        problem = {"retrieval_features": ["combinational", "vector_packing"],
                   "requirements": []}
        result = design_guidance(problem, self.catalog, self.snapshot)
        self.assertEqual(result["status"], "empty")

    def test_denied_operator_list_does_not_match_both_operator_features(self):
        result = self.retrieve(
            "Implement combinational logic without bitwise or logical OR operations.")
        self.assertEqual(result["status"], "empty")
        self.assertNotIn("vector_bitwise_logic", result["query"]["features"])
        self.assertNotIn("scalar_logical_logic", result["query"]["features"])


if __name__ == "__main__":
    unittest.main()
