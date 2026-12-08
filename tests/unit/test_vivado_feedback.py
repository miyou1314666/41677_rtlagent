"""Vivado projection preserves distinct diagnostics and source-bound repair evidence."""

from copy import deepcopy
import hashlib
import unittest

from agent.context.observation import model_vivado_diagnostics
from agent.tools.rtl_structure import assignment_scope_feedback
from tests.unit.test_repair_feedback import compiler, FIXTURES


class VivadoProjectionTests(unittest.TestCase):
    source = ("module TopModule(input clk);\ninteger i;\nreg [7:0] q;\n"
              "always @(posedge clk) begin\n"
              "  for (i=0; i<q; i=i+1) q<=i;\nend\nendmodule\n")
    path = "/tmp/vivado-task/solution.sv"

    def record(self, message="ERROR: [Synth 8-3380] loop condition does not converge after 2000 iterations",
               *, line=5, stage="synthesize", severity="error", bound=True, **kwargs):
        result = {"stage": stage, "severity": severity, "message": message,
                  "diagnostic_codes": ["[Synth 8-3380]"], "notes": [],
                  "location": {"file": self.path, "line": line} if line else None}
        if bound:
            result["source_sha256"] = hashlib.sha256(self.source.encode()).hexdigest()
        return dict(result, **kwargs)

    def observation(self, records):
        digest = hashlib.sha256(self.source.encode()).hexdigest()
        first = next((record for record in records if record["severity"] == "error"), records[0])
        return {"candidate_hash": "sha256:" + digest, "outcome": "failed",
                "cause": {"owner": "candidate", "actionable": True},
                "stages": [{"name": first["stage"], "outcome": "failed",
                            "diagnostic_codes": first["diagnostic_codes"]}],
                "diagnostic": dict(first, summary=first["message"]),
                "vivado_diagnostics": records}

    def project(self, records):
        return model_vivado_diagnostics(self.observation(records), self.source)

    def test_unknown_diagnostic_preserves_original_text_without_guessed_action(self):
        record = self.record("ERROR: [VRFC 99-1] unfamiliar 'token at line 4'", stage="compile",
                             diagnostic_codes=["[VRFC 99-1]"])
        projected = self.project([record])[0]
        self.assertEqual(projected["message"], record["message"])
        self.assertIsNone(projected["required_change"])
        self.assertTrue(projected["excerpts"])

    def test_known_loop_error_gets_conditional_bounded_guidance(self):
        projected = self.project([self.record()])[0]
        self.assertIn("If this loop scans storage with runtime limits", projected["required_change"])
        self.assertIn("do not truncate required iterations", projected["required_change"])
        self.assertIn("iteration order", projected["required_change"])

    def test_primary_without_severity_keeps_proven_guidance(self):
        record = self.record("[Synth 8-3380] loop condition does not converge after 2000 iterations")
        for legacy in (True, False):
            with self.subTest(legacy=legacy):
                observation = self.observation([record])
                observation["diagnostic"].pop("severity")
                if legacy:
                    observation.pop("vivado_diagnostics")
                else:
                    observation["vivado_diagnostics"] = [self.record("auxiliary", severity="warning")]
                result = model_vivado_diagnostics(observation, self.source)[0]
                self.assertEqual(result["severity"], "unknown")
                self.assertIn("synthesis-time bounds", result["required_change"])

    def test_unknown_secondary_and_warning_do_not_get_primary_guidance(self):
        primary = self.record("ERROR: independent error", diagnostic_codes=["[Other 1-1]"])
        for severity in ("unknown", "warning"):
            with self.subTest(severity=severity):
                extra = self.record(severity=severity)
                result = self.project([primary, extra])
                self.assertTrue(all(item["required_change"] is None for item in result))

    def test_known_code_without_matching_message_gets_no_fix(self):
        self.assertIsNone(self.project([self.record("unrecognized loop issue")])[0]["required_change"])

    def test_warning_guidance_requires_code_message_and_bound_source(self):
        message = "WARNING: [VRFC 10-3705] select index 3 into 'count' is out of bounds"
        record = self.record(message, severity="warning", diagnostic_codes=["[VRFC 10-3705]"])
        result = self.project([record])[0]
        self.assertIn("required bit selection", result["review_guidance"])
        self.assertIsNone(result["required_change"])
        for changes in ({"message": "unfamiliar warning"}, {"diagnostic_codes": ["[Future 1-1]"]},
                        {"source_sha256": None}):
            self.assertNotIn("review_guidance", self.project([dict(record, **changes)])[0])

    def test_known_instruction_survives_long_source_line_without_excerpt(self):
        self.source = "module TopModule;\n" + " " * 700 + "wire q;\nendmodule\n"
        record = self.record("ERROR: [VRFC 10-9364] second declaration of 'q' is ignored",
                             line=2, diagnostic_codes=["[VRFC 10-9364]"])
        result = self.project([record])[0]
        self.assertFalse(result["excerpts"])
        self.assertIn("same scope", result["required_change"])

    def test_compiler_proven_loop_termination_guidance_takes_precedence(self):
        self.source = ("module TopModule;\nreg [3:0] i;\nreg q;\nalways @* begin\n"
                       "for(i=0;i<=15;i=i+1) q=i[0];\nend\nendmodule\n")
        declaration = "reg [3:0] i;"
        header = "for(i=0;i<=15;i=i+1)"
        instruction = "Prevent the 4-bit loop index from wrapping 15 to 0 before termination."
        span = lambda text: {"start": self.source.index(text), "end": self.source.index(text) + len(text)}
        observation = self.observation([self.record()])
        observation["source_diagnostics"] = [{"status": "passed", "evidence": {
            "tool": "pyslang", "source_sha256": hashlib.sha256(self.source.encode()).hexdigest(),
            "loop_contexts": [{"declaration_span": span(declaration), "header_span": span(header),
                               "termination_instruction": instruction}]}}]
        result = model_vivado_diagnostics(observation, self.source)[0]
        self.assertEqual(result["required_change"], instruction)
        self.assertTrue(any(declaration in excerpt["text"] for excerpt in result["excerpts"]))
        observation["source_diagnostics"][0]["evidence"]["source_sha256"] = "stale"
        result = model_vivado_diagnostics(observation, self.source)[0]
        self.assertNotEqual(result["required_change"], instruction)

    def test_hash_mismatch_never_points_into_new_source(self):
        record = self.record()
        observation = self.observation([record])
        self.assertEqual(model_vivado_diagnostics(observation, self.source + "\n"), [])
        record["source_sha256"] = "stale"
        self.assertEqual(self.project([record]), [])

    def test_unknown_location_or_unbound_record_keeps_message_without_excerpts(self):
        for record in (self.record(line=None), self.record(bound=False), self.record(line=999)):
            with self.subTest(record=record):
                result = self.project([record])[0]
                self.assertEqual(result["message"], record["message"])
                self.assertEqual(result["excerpts"], [])
                self.assertIsNone(result["required_change"])

    def test_exact_duplicates_only_and_same_location_distinct_messages_survive(self):
        first = self.record()
        other_line = dict(first, location={"file": self.path, "line": 3})
        other_message = dict(first, message="ERROR: another issue")
        other_note = dict(first, notes=[{"message": "NOTE: another driver"}])
        result = self.project([first, deepcopy(first), other_line, other_message, other_note])
        self.assertEqual(len(result), 4)
        self.assertEqual(sum(item["message"] == first["message"] for item in result), 3)

    def test_distinct_columns_survive_projection_for_messages_and_notes(self):
        records = [self.record(f"ERROR: conflict [{self.path}:5:{column}]",
                               location={"file": self.path, "line": 5, "column": column})
                   for column in (6, 9)]
        result = self.project([*records, deepcopy(records[0])])
        self.assertEqual(len(result), 2)
        self.assertEqual([item["location"]["column"] for item in result], [6, 9])
        self.assertEqual([item["source_line"] for item in result], [5, 5])
        self.assertEqual([item["message"] for item in result], ["ERROR: conflict"] * 2)

        notes = [{"message": f"NOTE: declaration [{self.path}:2:{column}]",
                  "source_sha256": records[0]["source_sha256"],
                  "location": {"file": self.path, "line": 2, "column": column}}
                 for column in (3, 8)]
        result = self.project([self.record(notes=[note]) for note in notes])
        self.assertEqual(len(result), 2)
        self.assertEqual([item["notes"][0]["location"]["column"] for item in result], [3, 8])

    def test_unbound_column_is_reported_without_current_source_binding(self):
        record = self.record(bound=False, location={"file": self.path, "line": 5, "column": 6},
                             notes=[{"message": "NOTE: declaration",
                                     "location": {"file": self.path, "line": 2, "column": 3}}])
        result = self.project([record])[0]
        self.assertNotIn("source_line", result)
        self.assertEqual(result["excerpts"], [])
        self.assertEqual(result["reported_location"], {"file": "solution.sv", "line": 5, "column": 6})
        self.assertEqual(result["notes"][0]["reported_location"],
                         {"file": "solution.sv", "line": 2, "column": 3})
        for column in (None, 0, -1, True, "6"):
            with self.subTest(column=column):
                result = self.project([self.record(
                    location={"file": self.path, "line": 5, "column": column})])[0]
                self.assertEqual(result["location"], {"file": self.path, "line": 5})

    def test_primary_matching_distinguishes_columns_when_log_lines_are_absent(self):
        records = [self.record("ERROR: conflict",
                               location={"file": self.path, "line": 5, "column": column})
                   for column in (6, 9)]
        observation = self.observation(records)
        observation["diagnostic"] = dict(records[1], summary=records[1]["message"])
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual([item["location"]["column"] for item in result], [9, 6])

    def test_different_expected_actual_evidence_is_not_merged(self):
        first = self.record(expected="8", actual="4")
        result = self.project([first, dict(first, expected="16")])
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["expected"], "8")

    def test_note_location_requires_its_own_hash(self):
        first = self.record(notes=[{"message": "NOTE: declaration", "source_sha256":
                                   hashlib.sha256(self.source.encode()).hexdigest(),
                                   "location": {"file": self.path, "line": 2}},
                                  {"message": "NOTE: external library declaration",
                                   "location": {"file": "/other/library.sv", "line": 1}}])
        projected = self.project([first])[0]
        self.assertEqual(len(projected["notes"]), 2)
        self.assertNotIn("reported_location", projected["notes"][0])
        self.assertEqual(projected["notes"][1]["reported_location"], {"file": "library.sv", "line": 1})
        self.assertTrue(any("integer i;" in excerpt["text"] for excerpt in projected["excerpts"]))
        # No invented location in this source for the external note.
        foreign_only = self.record(line=None, notes=[first["notes"][1]])
        self.assertEqual(self.project([foreign_only])[0]["excerpts"], [])

    def test_exact_source_lines_survive_shared_excerpts_and_related_notes(self):
        digest = hashlib.sha256(self.source.encode()).hexdigest()
        records = [self.record("ERROR: same failure", line=4, notes=[{
            "message": "NOTE: declaration", "source_sha256": digest,
            "location": {"file": self.path, "line": 2}}]),
                   self.record("ERROR: same failure", line=5)]
        result = self.project(records)
        self.assertEqual([item.get("source_line") for item in result], [4, 5])
        self.assertEqual(result[0]["notes"][0].get("source_line"), 2)

    def test_long_bound_line_keeps_exact_position_without_duplicate_reported_location(self):
        self.source = "module TopModule;\n" + "a" * 601 + "\nendmodule\n"
        digest = hashlib.sha256(self.source.encode()).hexdigest()
        record = self.record(line=2, notes=[{
            "message": "NOTE: same long line", "source_sha256": digest,
            "location": {"file": self.path, "line": 2}}])
        result = self.project([record])[0]
        self.assertEqual(result.get("source_line"), 2)
        self.assertEqual(result["notes"][0].get("source_line"), 2)
        self.assertEqual(result["excerpts"], [])
        self.assertNotIn("reported_location", result)
        self.assertNotIn("reported_location", result["notes"][0])

    def test_unbound_or_invalid_positions_are_not_current_source_lines(self):
        digest = hashlib.sha256(self.source.encode()).hexdigest()
        for record in (self.record(bound=False), self.record(line=999), self.record(line=None)):
            record["notes"] = [
                {"message": "NOTE: foreign", "location": {"file": "library.sv", "line": 2}},
                {"message": "NOTE: stale", "source_sha256": "stale",
                 "location": {"file": self.path, "line": 2}},
                {"message": "NOTE: invalid", "source_sha256": digest,
                 "location": {"file": self.path, "line": 999}}]
            result = self.project([record])[0]
            self.assertNotIn("source_line", result)
            self.assertTrue(all("source_line" not in note for note in result["notes"]))

    def test_auxiliary_warning_does_not_replace_missing_primary_error(self):
        warning = self.record("WARNING: prior warning", stage="compile", severity="warning")
        fault = self.record("ERROR: [Synth 8-1] missing primary", diagnostic_codes=["[Synth 8-1]"])
        observation = self.observation([fault])
        observation["vivado_diagnostics"] = [warning]
        before = deepcopy(observation)
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual([item["message"] for item in result], [fault["message"], warning["message"]])
        self.assertEqual(result[0]["stage"], "synthesize")
        self.assertEqual(result[0]["severity"], "error")
        self.assertEqual(observation, before)

    def test_rejected_stale_record_cannot_hide_current_primary(self):
        fault = self.record("ERROR: current primary")
        observation = self.observation([fault])
        observation["vivado_diagnostics"] = [dict(fault, source_sha256="stale"),
                                             self.record("WARNING: auxiliary", severity="warning")]
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual(result[0]["message"], fault["message"])
        self.assertEqual(result[0]["source_line"], 5)

    def test_unavailable_primary_uses_failed_execution_stage_without_inventing_severity(self):
        warning = self.record("WARNING: compile warning", stage="compile", severity="warning")
        observation = self.observation([warning])
        observation.update(outcome="unavailable", cause={"owner": "environment", "actionable": False},
                           stages=[{"name": "compile", "outcome": "passed"},
                                   {"name": "synthesize", "outcome": "unavailable"}],
                           diagnostic={"summary": "license checkout failed", "location": None})
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual(result[0]["message"], "license checkout failed")
        self.assertEqual(result[0]["stage"], "synthesize")
        self.assertEqual(result[0]["severity"], "unknown")
        self.assertIsNone(result[0]["required_change"])

    def test_missing_primary_never_borrows_warning_stage_when_execution_stage_is_unknown(self):
        warning = self.record("WARNING: compile warning", stage="compile", severity="warning")
        observation = self.observation([warning])
        observation.update(outcome="unavailable", cause={"owner": "environment", "actionable": False},
                           stages=[{"name": "compile", "outcome": "passed"}],
                           diagnostic={"summary": "verification deadline exhausted", "location": None})
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual(result[0]["message"], "verification deadline exhausted")
        self.assertEqual(result[0]["stage"], "unknown")
        self.assertEqual(result[0]["severity"], "unknown")

    def test_failed_source_reference_resolves_stage_without_guessing_from_warning(self):
        warning = self.record("WARNING: compile warning", stage="compile", severity="warning")
        observation = self.observation([warning])
        observation.update(outcome="unknown", cause={"owner": "tool", "actionable": False},
                           stages=[{"name": "compile", "outcome": "passed", "evidence_refs": ["compile.log"]},
                                   {"name": "elaborate", "outcome": "unknown", "evidence_refs": ["elaborate.log"]},
                                   {"name": "synthesize", "outcome": "unknown", "evidence_refs": ["synthesize.log"]}],
                           diagnostic={"summary": "unexpected tool result", "source_ref": "elaborate.log"})
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual(result[0]["stage"], "elaborate")
        self.assertEqual(result[0]["message"], "unexpected tool result")

    def test_passed_check_does_not_add_success_summary_as_error(self):
        warning = self.record("WARNING: compile warning", stage="compile", severity="warning")
        observation = self.observation([warning])
        observation.update(outcome="passed", cause={"owner": "none", "actionable": False},
                           stages=[{"name": "compile", "outcome": "passed"}],
                           diagnostic={"summary": "verification passed"})
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual([item["message"] for item in result], [warning["message"]])

    def test_bound_paths_removed_from_native_messages_and_notes_only(self):
        message = f"ERROR: [VRFC 1-1] bad index 'at line 5' [{self.path}:5]"
        note = {"message": f'NOTE: File "{self.path}" Line 2 : declaration',
                "source_sha256": hashlib.sha256(self.source.encode()).hexdigest(),
                "location": {"file": self.path, "line": 2}}
        result = self.project([self.record(message, notes=[note])])[0]
        self.assertEqual(result["message"], "ERROR: [VRFC 1-1] bad index 'at line 5'")
        self.assertEqual(result["notes"][0]["message"], "NOTE: declaration")
        unbound = self.project([self.record(message, bound=False)])[0]
        self.assertEqual(unbound["message"], result["message"])
        self.assertEqual(unbound["excerpts"], [])

    def test_quoted_xsim_location_is_removed_without_losing_the_message(self):
        message = (f'ERROR: [XSIM 43-4286] "{self.path}" Line 5. '
                   "Undefined system function '$parity'")
        for bound in (True, False):
            with self.subTest(bound=bound):
                result = self.project([self.record(
                    message, stage="elaborate", bound=bound,
                    diagnostic_codes=["[XSIM 43-4286]"])])[0]
                self.assertEqual(result["message"],
                                 "ERROR: [XSIM 43-4286] Undefined system function '$parity'")
                if not bound:
                    self.assertEqual(result["reported_location"], {"file": "solution.sv", "line": 5})
                    self.assertIsNone(result["required_change"])

    def test_warning_success_and_environment_failure_do_not_get_rtl_instructions(self):
        warning = self.record(severity="warning")
        for outcome, owner in (("passed", "none"), ("unavailable", "environment")):
            observation = self.observation([warning])
            observation.update(outcome=outcome, cause={"owner": owner, "actionable": False})
            before = deepcopy(observation)
            result = model_vivado_diagnostics(observation, self.source)
            self.assertEqual(result[0]["severity"], "warning")
            self.assertIsNone(result[0]["required_change"])
            self.assertEqual(observation, before)

    def test_all_stages_severities_and_standalone_notes_remain_distinct(self):
        records = [self.record(stage="compile", severity="warning"),
                   self.record(stage="elaborate", severity="critical_warning"),
                   self.record(stage="synthesize", severity="error"),
                   self.record(stage="compile", severity="note"),
                   self.record(stage="compile", severity="fatal")]
        result = self.project(records)
        self.assertEqual([item["severity"] for item in result],
                         ["error", "fatal", "critical_warning", "warning", "note"])
        self.assertEqual({item["stage"] for item in result}, {"compile", "elaborate", "synthesize"})

    def test_long_source_line_is_not_cut_into_a_misleading_fragment(self):
        self.source = "module TopModule;\n" + "a" * 601 + "\nendmodule\n"
        result = self.project([self.record(line=2)])[0]
        self.assertEqual(result["excerpts"], [])
        self.assertIn("synthesis-time bounds", result["required_change"])

    def test_excerpts_follow_compiler_physical_lines(self):
        for newline in ("\n", "\r\n", "\r"):
            self.source = newline.join(("module TopModule;", "// \v \f \u2028", "wire q;", "endmodule", ""))
            result = self.project([self.record(line=3)])[0]
            self.assertIn("wire q;", result["excerpts"][0]["text"])
            self.assertEqual(result["excerpts"][0]["end_line"], 4)

    def test_specific_instructions_require_native_code_and_message(self):
        cases = [
            ("[XSIM 43-4286]", "Undefined system function '$parity'", "reduction XOR"),
            ("[VRFC 10-1219]", "part-select direction is opposite from prefix index direction", "bit mapping"),
            ("[VRFC 10-9336]", "redeclaration of ANSI port 'q' is not allowed", "one ANSI port declaration"),
            ("[Synth 8-524]", "part-select out of range", "declared bounds"),
        ]
        for code, message, expected in cases:
            with self.subTest(code=code):
                result = self.project([self.record(message, diagnostic_codes=[code])])[0]
                self.assertIn(expected, result["required_change"])
                wrong_code = self.project([self.record(message, diagnostic_codes=["[Other 1-1]"])])[0]
                self.assertIsNone(wrong_code["required_change"])

    def test_primary_critical_warning_precedes_generic_failure_wrapper(self):
        warning = self.record("CRITICAL WARNING: [Synth 8-1] meaningful diagnosis", bound=False,
                              severity="critical_warning", diagnostic_codes=["[Synth 8-1]"])
        wrapper = self.record("ERROR: [Common 17-69] Command failed", line=None,
                              diagnostic_codes=["[Common 17-69]"])
        observation = self.observation([warning, wrapper])
        observation["diagnostic"] = dict(warning, summary=warning["message"])
        observation["stages"][0]["diagnostic_codes"] = warning["diagnostic_codes"]
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual(result[0]["message"], warning["message"])
        self.assertEqual(result[0]["excerpts"], [])

    def test_primary_header_identity_survives_wrapping_and_explicit_fields(self):
        wrapper = self.record("ERROR: [Common 17-69] Command failed", log_lines=[1],
                              diagnostic_codes=["[Common 17-69]"])
        fault = self.record(log_lines=[2, 8])
        observation = self.observation([wrapper, fault])
        observation["diagnostic"] = dict(fault, log_lines=[8, 9], summary=fault["message"] + "\nExpected: 8")
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual(result[0]["message"], fault["message"])

    def test_header_number_from_another_stage_does_not_select_primary(self):
        first = self.record(stage="compile", log_lines=[2], message="ERROR: other stage")
        fault = self.record(log_lines=[2])
        observation = self.observation([first, fault])
        observation["stages"] = [{"name": "synthesize", "outcome": "failed"}]
        observation["diagnostic"] = dict(fault, summary=fault["message"] + "\nExpected: 8")
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual(result[0]["stage"], "synthesize")

    def test_actionable_critical_warning_gets_specific_guidance_without_reclassification(self):
        record = self.record("CRITICAL WARNING: [Synth 8-3380] loop condition does not converge",
                             severity="critical_warning")
        observation = self.observation([record])
        before = deepcopy(observation)
        result = model_vivado_diagnostics(observation, self.source)[0]
        self.assertEqual(result["severity"], "critical_warning")
        self.assertIn("synthesis-time bounds", result["required_change"])
        self.assertEqual(observation, before)

    def test_legacy_severity_retains_explicit_warning_prefix(self):
        record = self.record("CRITICAL WARNING: [Synth 8-1] invalid source", severity="critical_warning")
        observation = self.observation([record])
        observation.pop("vivado_diagnostics")
        self.assertEqual(model_vivado_diagnostics(observation, self.source)[0]["severity"], "critical_warning")

    def test_unbound_location_retains_reported_filename_without_claiming_current_source(self):
        for path in ("/tmp/other/library.sv", r"C:\temp\other\library.sv"):
            record = self.record("ERROR: unknown", bound=False, location={"file": path, "line": 52})
            result = self.project([record])[0]
            self.assertEqual(result["reported_location"], {"file": "library.sv", "line": 52})
            self.assertEqual(result["excerpts"], [])
            self.assertIsNone(result["required_change"])

    def test_known_wrappers_are_stage_results_only_with_another_blocking_diagnostic(self):
        cases = [
            ("[Synth 8-6156]", "failed synthesizing module 'TopModule'"),
            ("[VRFC 10-8530]", "module 'TopModule' is ignored due to previous errors"),
            ("[XSIM 43-3322]", "Static elaboration of top level Verilog design unit(s) in library work failed."),
            ("[Common 17-69]", "Command failed: Synthesis failed"),
        ]
        for code, message in cases:
            with self.subTest(code=code):
                wrapper = self.record(message, diagnostic_codes=[code], line=1)
                alone = self.project([wrapper])[0]
                self.assertNotIn("stage_summary", alone)
                result = self.project([wrapper, self.record()])
                self.assertNotIn("stage_summary", result[0])
                self.assertEqual(result[1]["message"], message)
                self.assertTrue(result[1]["stage_summary"])
                self.assertEqual(result[1]["excerpts"], [])
                self.assertIsNone(result[1]["required_change"])

    def test_wrapper_does_not_borrow_another_stage_or_warning_as_failure_cause(self):
        wrapper = self.record("failed synthesizing module 'TopModule'", diagnostic_codes=["[Synth 8-6156]"])
        for other in (self.record(stage="compile"), self.record(severity="warning")):
            result = self.project([wrapper, other])
            self.assertFalse(any(item.get("stage_summary") for item in result))

    def test_legacy_issue_archive_retains_each_source_location(self):
        first, second = self.record(), self.record(line=3)
        observation = self.observation([first])
        observation.pop("vivado_diagnostics")
        observation["issues"] = [dict(record, owner="candidate", kind="rtl_diagnostic",
                                      summary=record["message"]) for record in (first, second)]
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual(len(result), 2)
        self.assertEqual([item["location"]["line"] for item in result], [5, 3])

    def test_duplicate_unbound_primary_and_bound_issue_use_one_verified_excerpt(self):
        record = self.record()
        observation = self.observation([record])
        observation.pop("vivado_diagnostics")
        observation["diagnostic"].pop("source_sha256")
        observation["issues"] = [dict(record, owner="candidate", kind="rtl_diagnostic",
                                      summary=record["message"])]
        result = model_vivado_diagnostics(observation, self.source)
        self.assertEqual(len(result), 1)
        self.assertTrue(result[0]["excerpts"])
        self.assertNotIn("reported_location", result[0])

    def test_existing_module_scope_assignment_evidence_is_preserved(self):
        source = (FIXTURES / "set5_on_prob091_after_edit.sv").read_text(encoding="utf-8")
        observation = compiler(source, 43)
        observation["diagnostic"]["repair_detail"] = assignment_scope_feedback(source, 43)
        result = model_vivado_diagnostics(observation, source)
        self.assertTrue(result)
        self.assertIn("q <=", "".join(item["text"] for item in result[0]["excerpts"]))
        self.assertIn("standalone statement at module scope", result[0]["notes"][-1]["message"])
        self.assertIsNotNone(result[0]["required_change"])


if __name__ == "__main__":
    unittest.main()
