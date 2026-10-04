"""Prompt assembly uses only the structured promoted-guidance path."""

import json
from pathlib import Path
import unittest

from agent.context.prompts import build_messages, messages
from agent.run.context_metrics import ContextBudgetExceeded


class PromptContextTests(unittest.TestCase):
    def test_prompt_manifest_measures_exact_sections_without_prompt_text(self):
        bundle = build_messages(
            "Implement module Demo(input a, output y). 雪", "module Demo(input a, output y);",
            "module Demo(input a, output y); assign y = a; endmodule\n", "syntax error",
            20_000, stage_instructions="Keep the interface.",
            problem_definition={"requirements": [{"id": "R1"}]},
            observation={"attempt_id": "attempt_001"},
            guidance={"guidance": [{
                "design_decision": "Use direct logic.",
                "applies_to_requirement_ids": ["R1"],
            }]},
        )
        self.assertEqual(bundle.messages, messages(
            "Implement module Demo(input a, output y). 雪", "module Demo(input a, output y);",
            "module Demo(input a, output y); assign y = a; endmodule\n", "syntax error",
            20_000, stage_instructions="Keep the interface.",
            problem_definition={"requirements": [{"id": "R1"}]},
            observation={"attempt_id": "attempt_001"},
            guidance={"guidance": [{
                "design_decision": "Use direct logic.",
                "applies_to_requirement_ids": ["R1"],
            }]},
        ))
        manifest = bundle.manifest
        self.assertEqual(manifest["total_chars"], sum(
            len(message["content"]) for message in bundle.messages))
        self.assertEqual(manifest["total_chars"], sum(
            section["chars"] for section in manifest["sections"]))
        self.assertGreater(manifest["total_utf8_bytes"], manifest["total_chars"])
        self.assertEqual([section["name"] for section in manifest["sections"]], [
            "system_policy", "stage_skill", "original_specification",
            "explicit_interface", "previous_candidate", "diagnostic",
            "candidate_observation", "problem_definition", "stage_guidance",
        ])
        encoded = json.dumps(manifest, ensure_ascii=False)
        self.assertNotIn("syntax error", encoded)
        self.assertNotIn("Implement module", encoded)

        baseline = json.loads((Path(__file__).parents[1] / "fixtures" /
                               "context_prompt_baseline.json").read_text())
        measured = {
            "schema_version": manifest["schema_version"],
            "purpose": "pre_compression_prompt_measurement_fixture",
            "total_chars": manifest["total_chars"],
            "total_utf8_bytes": manifest["total_utf8_bytes"],
            "sections": [{key: section[key] for key in
                          ("name", "chars", "utf8_bytes", "sha256")}
                         for section in manifest["sections"]],
        }
        self.assertEqual(measured, baseline)

    def test_over_budget_error_retains_measurement(self):
        with self.assertRaises(ContextBudgetExceeded) as caught:
            build_messages("Implement module Demo(input a, output y).", "", "", "", 1)
        self.assertTrue(caught.exception.manifest["over_budget"])
        self.assertGreater(caught.exception.manifest["total_chars"], 1)

    def test_model_receives_only_compact_design_guidance_view(self):
        guidance = {
            "snapshot": {"snapshot_id": "sha256:catalog"},
            "query": {"features": ["counter"]},
            "limits": {"max_items": 2},
            "guidance": [{
                "guidance_id": "DG1",
                "memory_ids": ["counter-pattern"],
                "applies_to_requirement_ids": ["R2"],
                "matched_features": ["counter"],
                "applicability": ["Counters"],
                "preconditions": ["The counter wraps"],
                "design_decision": "Compare before incrementing.",
                "rationale": "This preserves the terminal transition.",
                "invariants": ["Hold while disabled"],
                "alternatives": ["Compare the widened next value"],
                "tradeoffs": ["The direct comparison is easier to review"],
                "avoid_when": ["The counter saturates"],
                "limitations": ["Does not cover clock-domain crossings"],
                "verification_scope": ["simulate"],
                "selection_basis": ["matched feature: counter"],
            }],
            "rejection_summary": {"outside_budget": 0},
        }
        result = messages(
            "Implement module Demo(input a, output y).", "", "", "", 10_000,
            guidance=guidance,
        )
        marker = "Bounded stage guidance:\n"
        payload = json.loads(result[-1]["content"].split(marker, 1)[1])
        self.assertEqual(payload, [{
            "applies_to_requirement_ids": ["R2"],
            "design_decision": "Compare before incrementing.",
            "invariants": ["Hold while disabled"],
            "preconditions": ["The counter wraps"],
            "avoid_when": ["The counter saturates"],
            "limitations": ["Does not cover clock-domain crossings"],
        }])
        self.assertEqual(guidance["guidance"][0]["memory_ids"], ["counter-pattern"])
        for omitted in ("snapshot_id", "memory_ids", "matched_features", "rationale",
                        "alternatives", "tradeoffs", "verification_scope",
                        "selection_basis", "outside_budget"):
            self.assertNotIn(omitted, result[-1]["content"].split(marker, 1)[1])

    def test_model_receives_only_compact_error_guidance_view(self):
        result = messages(
            "Implement module Demo(input a, output y).", "", "", "", 10_000,
            guidance={"guidance": [{
                "guidance_id": "EG1",
                "memory_ids": ["syntax-lesson"],
                "match_basis": ["diagnostic code: VRFC 10-1"],
                "preserve_requirement_ids": ["R1"],
                "supported_cause": "The declaration is incomplete.",
                "corrective_actions": ["Complete the declaration."],
                "applicability": ["Vivado parser failure"],
                "counterindications": ["The diagnostic belongs to the testbench"],
                "limitations": ["Version-specific syntax was not evaluated"],
                "verification_scope": ["compile"],
            }]},
        )
        marker = "Bounded stage guidance:\n"
        payload = json.loads(result[-1]["content"].split(marker, 1)[1])
        self.assertEqual(payload, [{
            "preserve_requirement_ids": ["R1"],
            "supported_cause": "The declaration is incomplete.",
            "corrective_actions": ["Complete the declaration."],
            "applicability": ["Vivado parser failure"],
            "counterindications": ["The diagnostic belongs to the testbench"],
            "limitations": ["Version-specific syntax was not evaluated"],
        }])
        self.assertNotIn("memory_ids", result[-1]["content"].split(marker, 1)[1])

    def test_empty_guidance_adds_no_memory_section(self):
        result = messages(
            "Implement module Demo(input a, output y).", "", "", "", 10_000,
            guidance={"status": "empty", "guidance": []},
        )
        self.assertNotIn("guidance", result[-1]["content"].lower())


if __name__ == "__main__":
    unittest.main()
