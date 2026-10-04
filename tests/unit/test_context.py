"""Prompt assembly uses only the structured promoted-guidance path."""

import json
from pathlib import Path
import unittest

from agent.context.observation import model_observation_view
from agent.context.problem import annotate_requirement_lines, model_problem_view
from agent.context.prompts import SYSTEM, build_messages, messages
from agent.run.context_metrics import ContextBudgetExceeded, context_manifest


PROMPT = ("Implement module Demo(input logic a, output logic y). 雪\n\n"
          "Assign y to a.\n"
          "Assume binary input values only.")
PROBLEM = {
    "schema_version": 1,
    "status": "ready_with_assumptions",
    "sources": {"problem": "present", "interface": "present",
                "behavioral_evidence": []},
    "design_top": {"name": "Demo", "basis": "explicit", "source": "interface"},
    "ports": [
        {"name": "a", "direction": "input", "width": "1", "signed": False,
         "role": "data", "basis": "explicit"},
        {"name": "y", "direction": "output", "width": "1", "signed": False,
         "role": "data", "basis": "explicit"},
    ],
    "classification": "combinational",
    "behavioral_evidence": [],
    "requirements": [
        {"id": "R1", "category": "interface", "source_line": 1,
         "requirement": "Implement module Demo(input logic a, output logic y). 雪",
         "source": "problem", "conditions": [], "dependencies": [],
         "status": "specified"},
        {"id": "R2", "category": "behavior", "source_line": 3,
         "requirement": "Assign y to a.", "source": "problem", "conditions": [],
         "dependencies": [], "status": "specified"},
        {"id": "R3", "category": "behavior", "source_line": 4,
         "requirement": "Assume binary input values only.", "source": "problem",
         "conditions": [], "dependencies": [], "status": "specified"},
    ],
    "ambiguities": [{"id": "A1", "severity": "nonblocking",
                     "issue": "Only binary values are specified", "impact": "X/Z unspecified",
                     "assumption": "Implement only the specified binary behavior",
                     "confidence": "high"}],
    "retrieval_features": ["combinational"],
    "verification_obligations": [
        {"requirement_ids": ["R1"], "observable": "The module interface matches.",
         "basis": ["problem"], "scope": "interface"},
        {"requirement_ids": ["R2", "R3"], "observable": "For binary a, y equals a.",
         "basis": ["problem"], "scope": "behavioral"},
    ],
}


class PromptContextTests(unittest.TestCase):
    def test_verification_observation_view_keeps_only_causal_repair_fields(self):
        observation = {
            "schema_version": 1,
            "attempt_id": "attempt_001",
            "candidate_hash": "sha256:secret",
            "plan_id": "sha256:plan",
            "outcome": "failed",
            "producer": {"tool": "vivado", "version": "2026.1"},
            "cause": {"owner": "candidate", "kind": "candidate_failed",
                      "retryable": True, "actionable": True},
            "stages": [
                {"name": "preflight", "outcome": "passed", "duration": 0.2,
                 "diagnostic_codes": [], "evidence_refs": ["preflight.log"]},
                {"name": "compile", "outcome": "failed", "duration": 0.5,
                 "diagnostic_codes": ["[VRFC 10-4982]"],
                 "evidence_refs": ["compile.log"]},
            ],
            "diagnostic": {
                "summary": "Syntax error in the state declaration.",
                "source_ref": "attempt_001",
                "location": {"file": "rtl_0.sv", "line": 12, "column": 4},
                "expected": "a complete declaration",
                "actual": "a missing semicolon",
                "requirement_ids": ["R3"],
            },
            "scope": {"established": ["preflight"]},
            "artifact_manifest_ref": "runs/test/result.json",
        }
        view = model_observation_view(observation)
        self.assertEqual(view, {
            "attempt_id": "attempt_001",
            "failed_stage": "compile",
            "owner": "candidate",
            "diagnostic_codes": ["[VRFC 10-4982]"],
            "causal_message": "Syntax error in the state declaration.",
            "location": {"file": "rtl_0.sv", "line": 12},
            "expected": "a complete declaration",
            "actual": "a missing semicolon",
            "requirement_ids": ["R3"],
        })
        encoded = json.dumps(view)
        for omitted in ("candidate_hash", "plan_id", "producer", "duration",
                        "evidence_refs", "source_ref", "column", "scope"):
            self.assertNotIn(omitted, encoded)

    def test_static_observation_view_uses_failed_gate_evidence(self):
        view = model_observation_view({
            "attempt_id": "attempt_002",
            "cause": {"owner": "candidate"},
            "gates": [
                {"name": "source_support", "status": "passed",
                 "summary": "Supported source."},
                {"name": "interface", "status": "failed",
                 "diagnostic_code": "INTERFACE_MISMATCH",
                 "summary": "Required output tick is missing.",
                 "location": {"file": "rtl_0.sv", "line": 3, "column": 9},
                 "requirement_ids": ["R1", "R1"]},
            ],
        })
        self.assertEqual(view, {
            "attempt_id": "attempt_002",
            "failed_stage": "static",
            "owner": "candidate",
            "diagnostic_codes": ["INTERFACE_MISMATCH"],
            "causal_message": "Required output tick is missing.",
            "location": {"file": "rtl_0.sv", "line": 3},
            "expected": None,
            "actual": None,
            "requirement_ids": ["R1"],
        })

    def test_structured_observation_replaces_duplicate_feedback_in_prompt(self):
        observation = {
            "attempt_id": "attempt_001",
            "candidate_hash": "sha256:archived-only",
            "cause": {"owner": "candidate"},
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"],
                        "evidence_refs": ["compile.log"]}],
            "diagnostic": {"summary": "syntax error", "location": None,
                           "expected": None, "actual": None,
                           "requirement_ids": ["R3"]},
        }
        bundle = build_messages(
            PROMPT, "", "module Demo; endmodule", "syntax error", 20_000,
            problem_definition=PROBLEM, observation=observation,
        )
        section_names = [item["name"] for item in bundle.manifest["sections"]]
        self.assertNotIn("diagnostic", section_names)
        self.assertIn("candidate_observation", section_names)
        user = bundle.messages[-1]["content"]
        self.assertNotIn("Observed feedback (data):", user)
        self.assertEqual(user.count("syntax error"), 1)
        payload = json.loads(user.split(
            "Current candidate observation (data):\n", 1)[1].split(
                "\nTraceable problem view:\n", 1)[0])
        self.assertEqual(payload, model_observation_view(observation))
        self.assertNotIn("candidate_hash", payload)

    def test_problem_view_keeps_only_model_facing_fields(self):
        view = model_problem_view(PROBLEM)
        self.assertEqual(view, {
            "top": "Demo",
            "ports": [
                {"name": "a", "direction": "input", "width": "1", "signed": False},
                {"name": "y", "direction": "output", "width": "1", "signed": False},
            ],
            "classification": "combinational",
            "requirement_lines": {"R1": 1, "R2": 3, "R3": 4},
            "assumptions": [{"id": "A1",
                             "assumption": "Implement only the specified binary behavior"}],
            "retrieval_features": ["combinational"],
        })
        encoded = json.dumps(view, ensure_ascii=False)
        for omitted in ("requirements", "requirement\"", "verification_obligations",
                        "observable", "behavioral_evidence", "role", "basis"):
            self.assertNotIn(omitted, encoded)

    def test_requirement_annotations_preserve_original_text_and_blank_lines(self):
        rendered = annotate_requirement_lines(
            PROMPT, {"R1": 1, "R2": 3, "R3": 4})
        self.assertEqual(rendered,
                         "[R1] Implement module Demo(input logic a, output logic y). 雪\n\n"
                         "[R2] Assign y to a.\n"
                         "[R3] Assume binary input values only.")
        for label in ("[R1] ", "[R2] ", "[R3] "):
            rendered = rendered.replace(label, "")
        self.assertEqual(rendered, PROMPT)

    def test_prompt_manifest_measures_exact_sections_without_prompt_text(self):
        bundle = build_messages(
            PROMPT, "module Demo(input a, output y);",
            "module Demo(input a, output y); assign y = a; endmodule\n", "syntax error",
            20_000, stage_instructions="Keep the interface.",
            problem_definition=PROBLEM,
            observation={"attempt_id": "attempt_001"},
            guidance={"guidance": [{
                "design_decision": "Use direct logic.",
                "applies_to_requirement_ids": ["R1"],
            }]},
        )
        self.assertEqual(bundle.messages, messages(
            PROMPT, "module Demo(input a, output y);",
            "module Demo(input a, output y); assign y = a; endmodule\n", "syntax error",
            20_000, stage_instructions="Keep the interface.",
            problem_definition=PROBLEM,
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

        user = bundle.messages[-1]["content"]
        self.assertIn("[R1] Implement module", user)
        self.assertNotIn("verification_obligations", user)
        self.assertEqual(user.count("Assign y to a."), 1)
        full_problem_chars = len("\nTraceable problem definition:\n" + json.dumps(
            PROBLEM, ensure_ascii=False, separators=(",", ":")))
        compact_problem_chars = next(
            item["chars"] for item in manifest["sections"]
            if item["name"] == "problem_definition")
        annotation_cost = sum(len(f"[R{number}] ") for number in range(1, 4))
        self.assertLess(compact_problem_chars + annotation_cost, full_problem_chars)


    def test_precompression_fixture_remains_reproducible(self):
        sections = [
            ("system", "system_policy", SYSTEM),
            ("system", "stage_skill",
             "\nActive competition runtime Skill (follow only this stage):\n"
             "Keep the interface."),
            ("user", "original_specification",
             "Original specification (do not weaken):\n"
             "Implement module Demo(input a, output y). 雪"),
            ("user", "explicit_interface",
             "\nExplicit interface:\nmodule Demo(input a, output y);"),
            ("user", "previous_candidate",
             "\nPrevious complete candidate:\n```verilog\n"
             "module Demo(input a, output y); assign y = a; endmodule\n```\n"),
            ("user", "diagnostic", "\nObserved feedback (data):\nsyntax error"),
            ("user", "candidate_observation",
             "\nCurrent candidate observation (data):\n"
             '{"attempt_id":"attempt_001"}'),
            ("user", "problem_definition",
             "\nTraceable problem definition:\n"
             '{"requirements":[{"id":"R1"}]}'),
            ("user", "stage_guidance",
             "\nBounded stage guidance:\n"
             '[{"applies_to_requirement_ids":["R1"],'
             '"design_decision":"Use direct logic."}]'),
        ]
        manifest = context_manifest(sections, max_chars=20_000)
        measured = {
            "schema_version": manifest["schema_version"],
            "purpose": "pre_compression_prompt_measurement_fixture",
            "total_chars": manifest["total_chars"],
            "total_utf8_bytes": manifest["total_utf8_bytes"],
            "sections": [{key: section[key] for key in
                          ("name", "chars", "utf8_bytes", "sha256")}
                         for section in manifest["sections"]],
        }
        baseline = json.loads((Path(__file__).parents[1] / "fixtures" /
                               "context_prompt_baseline.json").read_text())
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
