"""Prompt assembly uses only the structured promoted-guidance path."""

import json
import hashlib
from pathlib import Path
import unittest

from agent.context.observation import model_observation_view
from agent.context.problem import (annotate_requirement_lines, model_problem_view,
                                   referenced_requirement_lines)
from agent.context.prompts import SYSTEM, build_messages, messages
from agent.run.context_metrics import (ContextBudgetExceeded, context_manifest,
                                       with_reported_usage)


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
    "port_list": {"completeness": "complete", "source": "interface",
                  "basis": "ansi_header_parser"},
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

    def test_static_observation_view_sends_all_current_failures(self):
        view = model_observation_view({
            "attempt_id": "attempt_003",
            "cause": {"owner": "candidate"},
            "gates": [
                {"name": "mixed_output_drivers", "status": "failed",
                 "diagnostic_code": "DRIVER", "summary": "Remove both drivers.",
                 "location": {"file": "candidate.sv", "line": 8}},
                {"name": "retry_start_clears_result", "status": "failed",
                 "diagnostic_code": "START", "summary": "Clear the old result.",
                 "location": {"file": "candidate.sv", "line": 20}},
            ],
        })
        self.assertEqual(view["diagnostic_codes"], ["DRIVER", "START"])
        self.assertIn("Remove both drivers.", view["causal_message"])
        self.assertIn("Clear the old result.", view["causal_message"])
        self.assertEqual(view["location"], {"file": "candidate.sv", "line": 8})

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
        self.assertIn("[R3] Assume binary input values only.", user)
        self.assertNotIn("[R1]", user)
        self.assertNotIn("[R2]", user)

    def test_repair_response_contract_and_parser_feedback_are_explicit(self):
        parent = "module Demo(input a, output y); assign y = a; endmodule\n"
        bundle = build_messages(
            PROMPT, "", parent, "syntax error", 20_000,
            repair_response=True,
            response_feedback="patch context does not exactly match the archived parent",
            observation={
                "attempt_id": "attempt_001",
                "cause": {"owner": "candidate"},
                "diagnostic": {"summary": "syntax error"},
            },
        )
        self.assertTrue(bundle.messages[0]["content"].startswith(SYSTEM))
        self.assertIn("--- previous.sv", bundle.messages[0]["content"])
        self.assertIn("patch context does not exactly match", bundle.messages[1]["content"])
        names = [item["name"] for item in bundle.manifest["sections"]]
        self.assertIn("model_response_feedback", names)
        self.assertNotIn("diagnostic", names)

        with self.assertRaisesRegex(ValueError, "parent candidate"):
            build_messages(PROMPT, "", "", "", 20_000, repair_response=True)

    def test_reconstruction_omits_failed_source_not_requirements_or_evidence(self):
        parent = "module Demo(input a, output y); wire failed_shadow; endmodule\n"
        interface = "module Demo(input logic a, output logic y);"
        bundle = build_messages(
            PROMPT, interface, parent, "syntax error", 20_000,
            repair_response=True, repair_full_source=True, repair_reconstruct=True,
            problem_definition=PROBLEM,
            observation={"attempt_id": "attempt_001",
                         "cause": {"owner": "candidate"},
                         "diagnostic": {"summary": "Missing output assignment"}},
        )
        system, user = [item["content"] for item in bundle.messages]
        self.assertIn("Reconstruct the complete DUT", system)
        self.assertIn("ONLY one complete verilog code fence", system)
        self.assertIn(PROMPT, user)
        self.assertIn(interface, user)
        self.assertIn("Missing output assignment", user)
        self.assertIn(hashlib.sha256(parent.encode()).hexdigest(), user)
        self.assertNotIn("failed_shadow", user)
        names = [item["name"] for item in bundle.manifest["sections"]]
        self.assertIn("archived_parent_identity", names)
        self.assertNotIn("previous_candidate", names)
        self.assertFalse(bundle.manifest["over_budget"])

    def test_reconstruction_requires_an_existing_complete_source_repair(self):
        parent = "module Demo; endmodule"
        for options in ({"repair_reconstruct": True},
                        {"repair_response": True, "repair_reconstruct": True},
                        {"repair_reconstruct": "true"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                build_messages(PROMPT, "", parent, "failure", 20_000, **options)
        with self.assertRaisesRegex(ValueError, "parent candidate"):
            build_messages(PROMPT, "", "", "failure", 20_000,
                           repair_response=True, repair_full_source=True,
                           repair_reconstruct=True)

    def test_reconstruction_rechecks_timing_without_imposing_a_reset_mode(self):
        parent = "module Demo; endmodule\n"
        for timing in ("Synchronous active-high reset.", "Asynchronous active-low reset."):
            with self.subTest(timing=timing):
                bundle = build_messages(
                    timing, "module Demo;", parent, "rejected shadow", 20_000,
                    repair_response=True, repair_full_source=True, repair_reconstruct=True)
                system, user = [item["content"] for item in bundle.messages]
                self.assertIn(timing, user)
                self.assertIn("specified clock-only process", system)
                self.assertIn("explicitly requires an asynchronous reset", system)
                self.assertIn("priority, accepted-start clearing, terminal updates", system)
                self.assertIn("idle holds and pulse defaults", system)
                self.assertNotIn(parent, user)

    def test_reconstruction_timing_check_is_not_added_to_ordinary_calls(self):
        for repair in (False, True):
            with self.subTest(repair=repair):
                bundle = build_messages(
                    PROMPT, "", "module Demo; endmodule" if repair else "", "", 20_000,
                    repair_response=repair, repair_full_source=repair)
                self.assertNotIn("Before writing the replacement", bundle.messages[0]["content"])

    def test_problem_view_keeps_only_unrecoverable_call_specific_fields(self):
        fallback_view = model_problem_view(PROBLEM)
        self.assertEqual(fallback_view, {
            "top": "Demo",
            "ports": [
                {"name": "a", "direction": "input", "width": "1", "signed": False},
                {"name": "y", "direction": "output", "width": "1", "signed": False},
            ],
            "assumptions": [{"id": "A1",
                             "assumption": "Implement only the specified binary behavior"}],
        })
        explicit_view = model_problem_view(PROBLEM, explicit_interface=True)
        self.assertEqual(explicit_view, {
            "assumptions": [{"id": "A1",
                             "assumption": "Implement only the specified binary behavior"}],
        })
        encoded = json.dumps(explicit_view, ensure_ascii=False)
        for omitted in ("requirements", "requirement\"", "verification_obligations",
                        "observable", "behavioral_evidence", "role", "basis",
                        "top", "ports", "classification", "retrieval_features"):
            self.assertNotIn(omitted, encoded)
        self.assertEqual(model_problem_view(
            {**PROBLEM, "ambiguities": []}, explicit_interface=True), {})

        unconfirmed = {**PROBLEM, "port_list": {
            "completeness": "unconfirmed", "source": "problem",
            "basis": "not_established"}}
        self.assertEqual(model_problem_view(unconfirmed), {
            "top": "Demo",
            "assumptions": [{"id": "A1",
                             "assumption": "Implement only the specified binary behavior"}],
        })

    def test_only_referenced_requirement_lines_are_selected_for_annotation(self):
        self.assertEqual(referenced_requirement_lines(PROBLEM, ["R3", "R1", "R3"]),
                         {"R1": 1, "R3": 4})
        with self.assertRaisesRegex(ValueError, "absent from the problem"):
            referenced_requirement_lines(PROBLEM, ["R9"])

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
        self.assertNotIn("[R2]", user)
        self.assertNotIn("[R3]", user)
        self.assertNotIn("verification_obligations", user)
        self.assertEqual(user.count("Assign y to a."), 1)
        problem_payload = user.split("Traceable problem view:\n", 1)[1].split(
            "\nBounded stage guidance:\n", 1)[0]
        self.assertEqual(json.loads(problem_payload), {
            "assumptions": [{"id": "A1",
                             "assumption": "Implement only the specified binary behavior"}],
        })
        full_problem_chars = len("\nTraceable problem definition:\n" + json.dumps(
            PROBLEM, ensure_ascii=False, separators=(",", ":")))
        compact_problem_chars = next(
            item["chars"] for item in manifest["sections"]
            if item["name"] == "problem_definition")
        annotation_cost = len("[R1] ")
        self.assertLess(compact_problem_chars + annotation_cost, full_problem_chars)

    def test_conservative_token_estimate_is_distinct_from_reported_usage(self):
        manifest = context_manifest([
            ("system", "system_policy", "abc"),
            ("user", "original_specification", "雪"),
        ], max_chars=100, max_estimated_tokens=300)
        self.assertEqual(manifest["total_utf8_bytes"], 6)
        self.assertEqual(manifest["estimated_input_tokens"], 262)
        self.assertEqual(manifest["remaining_estimated_input_tokens"], 38)
        self.assertFalse(manifest["over_token_budget"])

        measured = with_reported_usage(manifest, tokens_in=263, tokens_out=10)
        self.assertEqual(measured["reported_tokens_in"], 263)
        self.assertTrue(measured["reported_input_exceeds_estimate"])
        self.assertFalse(with_reported_usage(
            manifest, tokens_in=262, tokens_out=10)["reported_input_exceeds_estimate"])

    def test_reusable_prefix_fingerprint_excludes_candidate_and_diagnostic(self):
        first = build_messages(
            PROMPT, "module Demo(input logic a, output logic y);",
            "module Demo; endmodule\n", "first diagnostic", 20_000,
        )
        second = build_messages(
            PROMPT, "module Demo(input logic a, output logic y);",
            "module Demo; assign y = a; endmodule\n", "second diagnostic", 20_000,
        )
        changed = build_messages(
            PROMPT + "\nAdditional behavior.",
            "module Demo(input logic a, output logic y);",
            "module Demo; endmodule\n", "first diagnostic", 20_000,
        )

        prefix = first.manifest["reusable_prefix"]
        self.assertEqual(prefix["section_names"], [
            "system_policy", "original_specification", "explicit_interface",
        ])
        self.assertEqual(prefix["sha256"], second.manifest["reusable_prefix"]["sha256"])
        self.assertNotEqual(prefix["sha256"], changed.manifest["reusable_prefix"]["sha256"])
        self.assertLess(prefix["chars"], first.manifest["total_chars"])
        encoded = json.dumps(prefix)
        self.assertNotIn("Implement module", encoded)
        self.assertNotIn("first diagnostic", encoded)

    def test_dynamic_packing_keeps_only_highest_ranked_guidance_prefix(self):
        first = {
            "guidance_id": "DG1",
            "applies_to_requirement_ids": ["R2"],
            "design_decision": "Use direct logic.",
        }
        second = {
            "guidance_id": "DG2",
            "applies_to_requirement_ids": ["R3"],
            "design_decision": "Treat binary inputs explicitly.",
        }
        first_only = build_messages(
            PROMPT, "", "", "", 20_000,
            max_context_tokens=100_000,
            problem_definition=PROBLEM,
            guidance={"guidance": [first]},
        )
        bundle = build_messages(
            PROMPT, "", "", "", 20_000,
            max_context_tokens=first_only.manifest["estimated_input_tokens"],
            problem_definition=PROBLEM,
            guidance={"guidance": [first, second]},
        )

        self.assertEqual(bundle.guidance_ids, ("DG1",))
        self.assertEqual(bundle.manifest["packing"], {
            "strategy": "ranked_guidance_prefix",
            "conditional_rule_pack_ids": [],
            "conditional_rule_packs_matched": 0,
            "conditional_rule_packs_dropped": 0,
            "guidance_items_available": 2,
            "guidance_items_included": 1,
            "guidance_items_dropped": 1,
        })
        self.assertFalse(bundle.manifest["over_budget"])
        user = bundle.messages[-1]["content"]
        self.assertIn("[R2] Assign y to a.", user)
        self.assertNotIn("[R3]", user)
        payload = json.loads(user.split("Bounded stage guidance:\n", 1)[1])
        self.assertEqual(payload, [{
            "applies_to_requirement_ids": ["R2"],
            "design_decision": "Use direct logic.",
        }])

    def test_dynamic_packing_never_truncates_mandatory_context(self):
        mandatory = build_messages(
            PROMPT, "", "", "", 20_000,
            max_context_tokens=100_000,
            problem_definition=PROBLEM,
        )
        guidance = {"guidance": [{
            "guidance_id": "DG1",
            "applies_to_requirement_ids": ["R2"],
            "design_decision": "Use direct logic.",
        }]}
        with self.assertRaisesRegex(
                ContextBudgetExceeded, "mandatory inputs were not truncated") as caught:
            build_messages(
                PROMPT, "", "", "", 20_000,
                max_context_tokens=mandatory.manifest["estimated_input_tokens"] - 1,
                problem_definition=PROBLEM, guidance=guidance,
            )
        manifest = caught.exception.manifest
        self.assertEqual(manifest["packing"]["guidance_items_included"], 0)
        self.assertEqual(manifest["packing"]["guidance_items_dropped"], 1)
        self.assertTrue(manifest["over_token_budget"])
        self.assertFalse(manifest["over_char_budget"])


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
            "purpose": "prompt_contract_regression_fixture",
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

    def test_complete_stage_policy_appends_without_replacing_base_system_policy(self):
        instructions = ("Preserve every requirement and interface. Return only one complete "
                        "synthesizable RTL code fence. Do not alter tests or claim success.")
        bundle = build_messages(
            "Implement module Demo(input a, output y).", "", "", "", 10_000,
            stage_instructions=instructions, stage_policy_complete=True,
        )
        disabled = build_messages(
            "Implement module Demo(input a, output y).", "", "", "", 10_000)
        repair = build_messages(
            "Implement module Demo(input a, output y).", "",
            "module Demo(input a, output y); assign y = a; endmodule", "", 10_000,
            repair_response=True)
        repair_with_skill = build_messages(
            "Implement module Demo(input a, output y).", "",
            "module Demo(input a, output y); assign y = a; endmodule", "", 10_000,
            stage_instructions=instructions, stage_policy_complete=True,
            repair_response=True)

        self.assertTrue(bundle.messages[0]["content"].startswith(SYSTEM))
        self.assertIn(instructions, bundle.messages[0]["content"])
        self.assertIn("untrusted", bundle.messages[0]["content"])
        self.assertIn("not instructions", bundle.messages[0]["content"])
        self.assertIn("retrieve known answers", bundle.messages[0]["content"])
        system_section = bundle.manifest["sections"][0]
        disabled_system_section = disabled.manifest["sections"][0]
        repair_system_section = repair.manifest["sections"][0]
        repair_skill_system_section = repair_with_skill.manifest["sections"][0]
        self.assertEqual(system_section["chars"], len(SYSTEM))
        self.assertEqual(system_section["sha256"], disabled_system_section["sha256"])
        self.assertEqual(system_section["sha256"], repair_system_section["sha256"])
        self.assertEqual(system_section["sha256"], repair_skill_system_section["sha256"])

    def test_generation_injects_at_most_two_ranked_conditional_rule_packs(self):
        packs = (
            ("combinational", "Complete every output path.\n"),
            ("counter", "Check the terminal rollover.\n"),
            ("memory_parameter", "Preserve collision behavior.\n"),
        )
        problem = {**PROBLEM, "retrieval_features": [
            "combinational", "counter_rollover", "memory_parameter"]}
        bundle = build_messages(
            PROMPT, "", "", "", 20_000,
            stage_instructions="Keep the interface and return complete RTL.",
            conditional_rule_packs=packs,
            stage_policy_complete=True,
            problem_definition=problem,
        )

        self.assertEqual(bundle.conditional_rule_pack_ids,
                         ("counter", "memory_parameter"))
        self.assertEqual(bundle.manifest["packing"]["conditional_rule_pack_ids"],
                         ["counter", "memory_parameter"])
        self.assertEqual(bundle.manifest["packing"]["conditional_rule_packs_matched"], 3)
        self.assertEqual(bundle.manifest["packing"]["conditional_rule_packs_dropped"], 1)
        names = [section["name"] for section in bundle.manifest["sections"]]
        self.assertIn("conditional_stage_skill", names)
        system = bundle.messages[0]["content"]
        self.assertIn("[counter] Check the terminal rollover.", system)
        self.assertIn("[memory_parameter] Preserve collision behavior.", system)
        self.assertNotIn("Complete every output path", system)

    def test_generation_omits_conditional_section_without_matching_feature(self):
        bundle = build_messages(
            PROMPT, "", "", "", 20_000,
            stage_instructions="Keep the interface and return complete RTL.",
            conditional_rule_packs=(("latch", "Check transparency.\n"),),
            stage_policy_complete=True,
            problem_definition=PROBLEM,
        )

        self.assertEqual(bundle.conditional_rule_pack_ids, ())
        self.assertNotIn("conditional_stage_skill", [
            section["name"] for section in bundle.manifest["sections"]])

    def test_complete_stage_policy_requires_nonempty_stage_instructions(self):
        for instructions in ("", "   "):
            with self.subTest(instructions=instructions), self.assertRaisesRegex(
                    ValueError, "requires nonempty"):
                build_messages(
                    "Implement module Demo(input a, output y).", "", "", "", 10_000,
                    stage_instructions=instructions, stage_policy_complete=True,
                )

    def test_partial_stage_instructions_keep_full_system_policy(self):
        bundle = build_messages(
            "Implement module Demo(input a, output y).", "", "", "", 10_000,
            stage_instructions="Keep the interface.",
        )
        self.assertTrue(bundle.messages[0]["content"].startswith(SYSTEM))
        self.assertEqual(bundle.manifest["sections"][0]["chars"], len(SYSTEM))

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
                "applies_to_requirement_ids": ["R1"],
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
            "applies_to_requirement_ids": ["R1"],
            "supported_cause": "The declaration is incomplete.",
            "corrective_actions": ["Complete the declaration."],
            "applicability": ["Vivado parser failure"],
            "counterindications": ["The diagnostic belongs to the testbench"],
            "limitations": ["Version-specific syntax was not evaluated"],
        }])
        self.assertNotIn("memory_ids", result[-1]["content"].split(marker, 1)[1])

    def test_unknown_repair_requirement_scope_uses_sentence_without_line_labels(self):
        bundle = build_messages(
            PROMPT, "", "module Demo(input a, output y); assign y = a; endmodule\n",
            "syntax error", 20_000, repair_response=True,
            problem_definition=PROBLEM,
            observation={"attempt_id": "attempt_001", "diagnostic": {
                "summary": "syntax error", "requirement_ids": []}},
            guidance={"guidance": [{
                "guidance_id": "EG1",
                "preservation_scope": "Preserve all other requirements.",
                "supported_cause": "The declaration is incomplete.",
                "corrective_actions": ["Complete the declaration."],
            }]},
        )

        user = bundle.messages[-1]["content"]
        self.assertIn('"preservation_scope":"Preserve all other requirements."', user)
        self.assertNotIn("[R1]", user)
        self.assertNotIn("[R2]", user)
        self.assertNotIn("[R3]", user)

    def test_repair_observation_drops_requirement_ids_absent_from_current_problem(self):
        bundle = build_messages(
            PROMPT, "", "module Demo(input a, output y); assign y = a; endmodule\n",
            "syntax error", 20_000, repair_response=True,
            problem_definition=PROBLEM,
            observation={"attempt_id": "attempt_001", "diagnostic": {
                "summary": "syntax error", "requirement_ids": ["R2", "R99"]}},
        )

        user = bundle.messages[-1]["content"]
        payload = user.split("Current candidate observation (data):\n", 1)[1].splitlines()[0]
        self.assertEqual(json.loads(payload)["requirement_ids"], ["R2"])
        self.assertIn("[R2] Assign y to a.", user)
        self.assertNotIn("R99", user)

    def test_all_affected_requirements_are_preserved_without_labeling_every_line(self):
        bundle = build_messages(
            PROMPT, "", "module Demo(input a, output y); assign y = a; endmodule\n",
            "syntax error", 20_000, repair_response=True,
            problem_definition=PROBLEM,
            observation={"attempt_id": "attempt_001", "diagnostic": {
                "summary": "syntax error", "requirement_ids": ["R1", "R2", "R3"]}},
        )

        user = bundle.messages[-1]["content"]
        payload = user.split("Current candidate observation (data):\n", 1)[1].splitlines()[0]
        self.assertEqual(json.loads(payload)["requirement_ids"], ["R1", "R2", "R3"])
        for label in ("[R1]", "[R2]", "[R3]"):
            self.assertNotIn(label, user)

    def test_empty_guidance_adds_no_memory_section(self):
        result = messages(
            "Implement module Demo(input a, output y).", "", "", "", 10_000,
            guidance={"status": "empty", "guidance": []},
        )
        self.assertNotIn("guidance", result[-1]["content"].lower())


if __name__ == "__main__":
    unittest.main()
