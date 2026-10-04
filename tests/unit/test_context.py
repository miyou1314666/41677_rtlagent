"""Prompt assembly uses only the structured promoted-guidance path."""

import json
import unittest

from agent.context.prompts import messages


class PromptContextTests(unittest.TestCase):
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
