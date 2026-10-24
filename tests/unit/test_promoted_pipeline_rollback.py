"""Native retrieval and prompt boundaries for the two reviewed design lessons."""

import json
import unittest

from agent.context.experience import DEFAULT_CATALOGS, catalog_snapshot
from agent.context.prompts import build_messages
from agent.solver.stages import decompose_problem, design_guidance


PIPELINE = "pipeline-data-tag-valid-same-predecessor"
ROLLBACK = "transactional-ring-rollback-reclaims-suffix"
INTERFACE = "module TopModule(input logic clk, input logic reset, output logic y);"


class PromotedPipelineRollbackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog, cls.snapshot = catalog_snapshot(DEFAULT_CATALOGS)

    def retrieve(self, text):
        problem = decompose_problem(text, INTERFACE)
        return design_guidance(problem, self.catalog, self.snapshot)

    def ids(self, text):
        return {identifier for item in self.retrieve(text)["guidance"]
                for identifier in item["memory_ids"]}

    def test_pipeline_requires_stage_relationship_and_associated_metadata(self):
        for text in (
            "On each rising edge, run a pipeline. Each stage receives its OLD "
            "predecessor. Tags and valid bits travel with each item.",
            "Run a clocked pipeline. Stage i+1 receives the OLD stage i. "
            "Each stage stores a tag and a valid bit.",
            "Run a clocked pipeline with a combinational transform in each stage. "
            "Each stage replaces its contents from its old predecessor. "
            "Metadata and validity belong to that same item.",
        ):
            with self.subTest(text=text):
                result = self.retrieve(text)
                self.assertIn(PIPELINE, self.ids(text))
                self.assertTrue(all(item["applies_to_requirement_ids"]
                                    for item in result["guidance"]))

    def test_pipeline_does_not_match_a_simple_or_unrelated_design(self):
        for text in (
            "Implement a clocked counter with an enable and reset.",
            "Implement a pipeline. Each stage receives its old predecessor.",
            "Implement a pipeline with tag and valid outputs.",
            "Do not use a pipeline. Forward a tag and a valid bit.",
            "Run a pipeline with tag and valid bits. "
            "Stages must not receive their old predecessor.",
            "Run a pipeline with tag and valid bits. "
            "Stages receive data, not the old predecessor.",
        ):
            with self.subTest(text=text):
                self.assertNotIn(PIPELINE, self.ids(text))

    def test_rollback_requires_discarding_the_staged_suffix(self):
        for text in (
            "On the rising edge, operate a FIFO containing a committed prefix "
            "and an uncommitted suffix. Rollback discards the entire staged suffix.",
            "A clocked FIFO has a committed prefix and a staged suffix. "
            "Commit first. Rollback then removes the remaining staged suffix.",
            "Implement a FIFO with combinational next-state logic and clocked storage. "
            "It has a committed prefix and a staged suffix. "
            "On rollback, clear the staged suffix.",
        ):
            with self.subTest(text=text):
                self.assertIn(ROLLBACK, self.ids(text))

    def test_rollback_does_not_match_other_fifo_or_checkpoint_semantics(self):
        for text in (
            "Implement a clocked FIFO with push and pop.",
            "Implement a clocked FIFO with a committed prefix and a staged suffix. "
            "Rollback restores the latest checkpoint and retains staged entries.",
            "Implement a clocked FIFO with a committed prefix and a staged suffix. "
            "Rollback does not discard the staged suffix.",
            "Implement a clocked FIFO with a committed prefix and a staged suffix. "
            "Rollback must never clear the staged suffix.",
            "Implement a clocked FIFO with a committed prefix and a staged suffix. "
            "Do not use rollback to discard the staged suffix.",
        ):
            with self.subTest(text=text):
                self.assertNotIn(ROLLBACK, self.ids(text))

    def test_selected_knowledge_reaches_prompt_without_audit_metadata(self):
        cases = (
            (PIPELINE, "Run a clocked pipeline. Each stage receives its old predecessor. "
             "Tags and valid bits travel with each item."),
            (ROLLBACK, "Run a clocked FIFO with a committed prefix and a staged suffix. "
             "Rollback discards the entire staged suffix."),
        )
        for identifier, text in cases:
            with self.subTest(lesson=identifier):
                guidance = self.retrieve(text)
                selected = next(item for item in guidance["guidance"]
                                if identifier in item["memory_ids"])
                bundle = build_messages(text, INTERFACE, "", "", 20_000,
                                        guidance=guidance)
                payload = bundle.messages[-1]["content"].split(
                    "Bounded stage guidance:\n", 1)[1]
                visible = json.loads(payload)
                self.assertIn(selected["design_decision"],
                              [item["design_decision"] for item in visible])
                self.assertIn(selected["guidance_id"], bundle.guidance_ids)
                for hidden in ("dataset:", "source_hashes", "reviewer", "promotion",
                               "verification_scope", "memory_ids", "E:\\"):
                    self.assertNotIn(hidden, payload)

    def test_small_context_drops_whole_items_and_preserves_catalog(self):
        before = json.dumps(self.catalog, sort_keys=True)
        text = ("Run a clocked pipeline. Each stage receives its old predecessor. "
                "Tags and valid bits travel with each item.")
        problem = decompose_problem(text, INTERFACE)
        result = design_guidance(problem, self.catalog, self.snapshot,
                                 max_context_chars=1)
        self.assertEqual(result["guidance"], [])
        self.assertGreater(result["rejection_summary"]["outside_budget"], 0)
        self.assertEqual(json.dumps(self.catalog, sort_keys=True), before)


if __name__ == "__main__":
    unittest.main()
