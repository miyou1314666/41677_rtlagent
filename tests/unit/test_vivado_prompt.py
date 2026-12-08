"""Vivado presentation and budgets; no model or EDA process is started."""

from copy import deepcopy
import hashlib
import unittest

from agent.context.prompts import build_messages
from tests.prompt_assertions import assert_numbered_source


class VivadoPromptTests(unittest.TestCase):
    source = "module TopModule(input a, output y);\nwire t;\nassign t=a;\nassign y=t;\nendmodule\n"
    digest = hashlib.sha256(source.encode()).hexdigest()

    def record(self, message, line=3, **changes):
        return {"stage": "compile", "severity": "error", "message": message,
                "diagnostic_codes": ["[VRFC 99-1]"], "notes": [],
                "source_sha256": self.digest, "location": {"file": "solution.sv", "line": line},
                **changes}

    def observation(self, records, outcome="failed"):
        primary = records[0]
        return {"candidate_hash": "sha256:" + self.digest, "attempt_id": "attempt_001",
                "producer": {"tool": "vivado"}, "outcome": outcome,
                "cause": {"owner": "candidate" if outcome == "failed" else "none",
                          "actionable": outcome == "failed"},
                "stages": [{"name": primary["stage"], "outcome": outcome,
                            "diagnostic_codes": primary["diagnostic_codes"]}],
                "diagnostic": {**primary, "summary": primary["message"]},
                "vivado_diagnostics": records}

    def bundle(self, records, max_chars=20000, observation=None, **options):
        return build_messages("Implement y=a.", "", self.source, "", max_chars,
                              repair_response=True,
                              observation=observation or self.observation(records), **options)

    def test_each_executed_stage_has_its_own_heading(self):
        names = {"compile": "compilation", "elaborate": "elaboration", "synthesize": "synthesis"}
        for stage, title in names.items():
            records = [self.record("unknown diagnostic", stage=stage)]
            text = self.bundle(records).messages[-1]["content"]
            self.assertIn("### Vivado " + title, text)
            for other in set(names.values()) - {title}:
                self.assertNotIn("### Vivado " + other, text)
            self.assertNotIn("attempt_001", text)
            self.assertNotIn("Owner:", text)
            self.assertNotIn("source_sha256", text)
            self.assertNotIn("Required edit:", text)

    def test_identical_diagnostic_once_but_other_severity_and_locations_survive(self):
        records = [self.record("first"), self.record("first"),
                   self.record("second"), self.record("first", severity="warning"),
                   self.record("first", line=4)]
        bundle = self.bundle(records)
        text = bundle.messages[-1]["content"]
        self.assertEqual(bundle.manifest["packing"]["vivado_diagnostics_included"], 4)
        self.assertEqual(text.count(": first"), 2)
        self.assertIn("Error 1: Current source line 3", text)
        self.assertIn(": second", text)
        self.assertIn("Warning", text)

    def test_related_notes_and_shared_excerpts_are_attached_once(self):
        note = {"message": "first driver", "location": {"file": "solution.sv", "line": 2},
                "source_sha256": self.digest}
        records = [self.record("conflicting driver", notes=[note]), self.record("different fault")]
        text = self.bundle(records).messages[-1]["content"]
        self.assertEqual(text.count("Note: first driver"), 1)
        self.assertIn("assign t=a;", text)
        self.assertIn("Note: first driver [Current source line 2]", text)
        self.assertLess(text.index("Note: first driver"), text.index("different fault"))

    def test_prior_stage_warning_retained_after_main_error(self):
        records = [self.record("synth error", stage="synthesize"),
                   self.record("elaboration warning", stage="elaborate", severity="warning")]
        text = self.bundle(records).messages[-1]["content"]
        self.assertLess(text.index("synth error"), text.index("elaboration warning"))
        self.assertIn("### Vivado elaboration", text)

    def test_overlapping_error_and_warning_excerpts_share_code_without_losing_messages(self):
        self.source = "\n".join(["module TopModule(input a, output y);"]
                                + [f"wire t{i};" for i in range(20)]
                                + ["assign y=a;", "endmodule", ""])
        self.digest = hashlib.sha256(self.source.encode()).hexdigest()
        records = [self.record("second declaration ignored", line=10),
                   self.record("object already declared", line=10, severity="warning"),
                   self.record("another nearby error", line=11)]
        text = self.bundle(records).messages[-1]["content"].split("## Current check (data)\n")[1]
        self.assertIn("second declaration ignored", text)
        self.assertIn("object already declared", text)
        self.assertIn("another nearby error", text)
        self.assertNotIn("wire t8;", text)
        self.assertNotIn("```verilog", text)
        self.assertIn("Error 1: Current source line 10", text)
        self.assertIn("Error 2: Current source line 11", text)
        self.assertIn("Warning 3: Current source line 10", text)

    def test_stage_heading_is_not_repeated_when_severities_are_interleaved(self):
        records = [self.record("synth error", stage="synthesize"),
                   self.record("compile warning", severity="warning"),
                   self.record("synth warning", stage="synthesize", severity="warning")]
        text = self.bundle(records).messages[-1]["content"]
        self.assertEqual(text.count("### Vivado synthesis"), 1)
        self.assertEqual(text.count("### Vivado compilation"), 1)

    def test_warning_only_pass_has_no_mandatory_rtl_repair_instruction(self):
        for severity in ("warning", "critical_warning"):
            with self.subTest(severity=severity):
                records = [self.record("reported warning", stage="synthesize", severity=severity)]
                observation = self.observation(records, "passed")
                text = self.bundle(records, observation=observation).messages[-1]["content"]
                self.assertIn("reported warning", text)
                self.assertIn(severity.replace("_", " ").capitalize(), text)
                self.assertNotIn("Required edit", text)
                self.assertNotIn("Resolve the errors", text)

    def test_slang_warning_and_vivado_error_retain_both_sources_and_one_repair_task(self):
        record = self.record("Vivado synthesis error", stage="synthesize")
        observation = self.observation([record])
        observation["source_diagnostics"] = [{"evidence": {
            "tool": "pyslang", "source_sha256": self.digest,
            "diagnostics": [{"code": "DiagCode(UndrivenPort)", "severity": "warning",
                             "message": "undriven port y"}]}}]
        text = self.bundle([], observation=observation).messages[-1]["content"]
        self.assertIn("### Vivado synthesis", text)
        self.assertIn("Vivado synthesis error", text)
        self.assertIn("undriven port y", text)
        self.assertEqual(text.count("## Task"), 1)
        self.assertEqual(text.count("Resolve the errors in Current check"), 1)

    def test_environment_failure_preserves_status_without_rtl_guidance(self):
        records = [self.record("license checkout failed", stage="synthesize")]
        observation = self.observation(records, "unavailable")
        observation["cause"] = {"owner": "environment", "actionable": False}
        text = self.bundle(records, observation=observation).messages[-1]["content"]
        self.assertIn("license checkout failed", text)
        self.assertNotIn("Required edit", text)
        self.assertNotIn("Resolve the errors", text)

    def test_missing_primary_survives_warning_trimming_and_output_reserve(self):
        primary = self.record("Could not resolve the candidate module. " * 20,
                              line=None, severity="unknown")
        warning = self.record("auxiliary warning " * 200, severity="warning")
        observation = self.observation([primary])
        observation["vivado_diagnostics"] = [warning]
        minimal = self.bundle([primary])
        for kind in ("characters", "tokens"):
            with self.subTest(limit=kind):
                options = ({"max_chars": minimal.manifest["total_chars"] + 80}
                           if kind == "characters" else {
                               "model_context_tokens": minimal.manifest["estimated_input_tokens"] + 1200,
                               "reserved_output_tokens": 8192})
                result = self.bundle([], observation=observation, **options)
                text = result.messages[-1]["content"]
                self.assertIn(primary["message"], text)
                self.assertNotIn("auxiliary warning", text)
                self.assertIn("1 Vivado diagnostics omitted", text)
                self.assertEqual(result.manifest["packing"]["vivado_diagnostics_included"], 1)
                self.assertFalse(result.manifest["over_budget"])

    def test_whole_record_budget_drops_note_and_reference_with_omitted_diagnostic(self):
        main = self.record("main failure")
        extra = self.record("supplement " * 100, line=4,
                            notes=[{"message": "unique omitted note"}])
        base = self.bundle([main])
        budget = base.manifest["total_chars"] + 120
        bundle = self.bundle([main, extra], max_chars=budget,
                             model_context_tokens=32768, reserved_output_tokens=8192)
        text = bundle.messages[-1]["content"]
        self.assertIn("1 Vivado diagnostics omitted", text)
        self.assertIn("main failure", text)
        self.assertNotIn("unique omitted note", text)
        self.assertNotIn("Error 2", text)
        assert_numbered_source(self, text, self.source)
        self.assertLessEqual(bundle.manifest["total_chars"], budget)
        self.assertEqual(bundle.manifest["reserved_output_tokens"], 8192)

    def test_display_does_not_mutate_archived_records(self):
        observation = self.observation([self.record("issue")])
        before = deepcopy(observation)
        self.bundle([], observation=observation)
        self.assertEqual(observation, before)

    def test_duplicate_excerpts_do_not_block_repair_at_char_or_token_limit(self):
        self.source = "\n".join(["module TopModule(input a, output y);"]
                                + [f"wire [31:0] stage_{i:03d};" for i in range(100)]
                                + ["assign y=a;", "endmodule", ""])
        self.digest = hashlib.sha256(self.source.encode()).hexdigest()
        record = self.record("diagnosed statement", line=50)
        unbound = {key: value for key, value in record.items() if key != "source_sha256"}
        minimal = self.bundle([unbound])
        for kind in ("characters", "tokens"):
            with self.subTest(limit=kind):
                options = ({"max_chars": minimal.manifest["total_chars"] + 60}
                           if kind == "characters" else {
                               "model_context_tokens": minimal.manifest["estimated_input_tokens"] + 60 + 8192,
                               "reserved_output_tokens": 8192})
                result = self.bundle([record], **options)
                text = result.messages[-1]["content"]
                assert_numbered_source(self, text, self.source)
                self.assertIn("diagnosed statement", text)
                self.assertIn("Error 1: Current source line 50", text)
                self.assertEqual(text.count("wire [31:0] stage_048;"), 1)
                self.assertEqual(result.manifest["packing"]["vivado_diagnostics_included"], 1)
                self.assertFalse(result.manifest["over_budget"])
                if kind == "tokens":
                    self.assertEqual(result.manifest["reserved_output_tokens"], 8192)

    def test_shared_excerpt_keeps_each_diagnostic_and_note_line(self):
        self.source = "\n".join(["module TopModule(input a, output y);"]
                                + [f"wire t{i};" for i in range(14)]
                                + ["assign y=a;", "endmodule", ""])
        self.digest = hashlib.sha256(self.source.encode()).hexdigest()
        note = {"message": "previous declaration", "source_sha256": self.digest,
                "location": {"file": "solution.sv", "line": 5}}
        records = [self.record("same diagnostic", line=8, notes=[note]),
                   self.record("same diagnostic", line=10)]
        text = self.bundle(records).messages[-1]["content"].split("## Current check (data)\n")[1]
        first, second = text.split("Error 2:", 1)
        self.assertIn("Error 1: Current source line 8", first)
        self.assertIn("Note: previous declaration [Current source line 5]", first)
        self.assertIn("Error 2: Current source line 10", second)
        self.assertNotIn("wire t7;", text)

    def test_shared_instruction_keeps_all_port_names_and_one_edit(self):
        names = ["dout", "tag_out", "issued", "retired", "error", "used", "head_done"]
        records = [self.record(f"ERROR: [VRFC 10-9336] redeclaration of ANSI port '{name}' is not allowed",
                               diagnostic_codes=["[VRFC 10-9336]"]) for name in names]
        text = self.bundle(records).messages[-1]["content"]
        self.assertEqual(text.count("Keep one ANSI port declaration"), 1)
        self.assertEqual(text.count("Required edit:"), 1)
        for index, name in enumerate(names, 1):
            self.assertIn(f"#### Error {index}:", text)
            self.assertIn(f"port '{name}'", text)
        self.assertIn("Required edit: (Error 1, Error 2, Error 3, Error 4, Error 5, Error 6, Error 7)", text)
        self.assertNotIn(": ERROR:", text)

    def test_warning_review_is_specific_shared_and_not_mandatory(self):
        records = [self.record("ERROR: independent fault"), *[
            self.record("WARNING: [VRFC 10-8497] literal value 'd16 truncated to fit in 4 bits",
                        line=line, severity="warning", diagnostic_codes=["[VRFC 10-8497]"])
            for line in (3, 4)]]
        text = self.bundle(records).messages[-1]["content"]
        self.assertEqual(text.count("literal value 'd16 truncated"), 1)
        self.assertEqual(text.count("Review guidance:"), 1)
        self.assertIn("Keep truncation when the specification requires those low bits", text)
        self.assertNotIn("Required edit:", text)
        self.assertIn("Warning 2: Current source line 3", text)
        self.assertNotIn("Warning 2, Warning 3: WARNING:", text)

    def test_note_prefix_is_not_duplicated(self):
        record = self.record("ERROR: ERROR: unknown fault", notes=[{"message": "NOTE: detail"}])
        text = self.bundle([record]).messages[-1]["content"]
        self.assertIn("#### Error 1: unknown fault", text)
        self.assertIn("Note: detail", text)
        self.assertNotIn("Note: NOTE:", text)

    def test_duplicate_code_is_removed_before_a_warning_is_omitted(self):
        self.source = "\n".join(["module TopModule(input a, output y);"]
                                + [f"wire [31:0] stage_{i:03d};" for i in range(100)]
                                + ["assign y=a;", "endmodule", ""])
        self.digest = hashlib.sha256(self.source.encode()).hexdigest()
        records = [self.record("blocking failure", line=50),
                   self.record("distinct warning", line=51, severity="warning")]
        unbound = [{key: value for key, value in record.items() if key != "source_sha256"}
                   for record in records]
        budget = self.bundle(unbound).manifest["total_chars"] + 60
        result = self.bundle(records, max_chars=budget)
        text = result.messages[-1]["content"]
        self.assertIn("distinct warning", text)
        self.assertEqual(text.count("wire [31:0] stage_048;"), 1)
        self.assertEqual(result.manifest["packing"]["vivado_diagnostics_included"], 2)
        self.assertLessEqual(result.manifest["total_chars"], budget)

    def test_omitted_warning_loses_its_guidance_and_general_review_task(self):
        error = self.record("blocking failure")
        warning = self.record("WARNING: [VRFC 10-8497] literal value 'd16 truncated to fit in 4 bits",
                              severity="warning", diagnostic_codes=["[VRFC 10-8497]"])
        budget = self.bundle([error]).manifest["total_chars"] + 80
        result = self.bundle([error, warning], max_chars=budget)
        text = result.messages[-1]["content"]
        self.assertIn("blocking failure", text)
        self.assertIn("1 Vivado diagnostics omitted", text)
        self.assertNotIn("Review guidance", text)
        self.assertNotIn("For warnings", text)
        self.assertNotIn("Warning 2", text)

    def test_grouped_distant_messages_keep_their_own_excerpt_labels(self):
        self.source = "\n".join(["module TopModule;"] + [f"wire q{i};" for i in range(35)]
                                + ["endmodule"])
        self.digest = hashlib.sha256(self.source.encode()).hexdigest()
        records = [self.record("same warning", line=line, severity="warning") for line in (5, 30)]
        text = self.bundle(records).messages[-1]["content"]
        self.assertIn("#### Warning 1, Warning 2: same warning", text)
        self.assertIn("Warning 1: Current source line 5", text)
        self.assertIn("Warning 2: Current source line 30", text)
        self.assertEqual(text.count("wire q3;"), 1)
        self.assertEqual(text.count("wire q28;"), 1)

    def test_same_line_columns_survive_grouping_and_note_display(self):
        records = [self.record("same fault", location={"file": "solution.sv", "line": 3, "column": column})
                   for column in (6, 9)]
        result = self.bundle(records)
        text = result.messages[-1]["content"]
        self.assertEqual(result.manifest["packing"]["vivado_diagnostics_included"], 2)
        self.assertIn("Error 2: Current source line 3, column 9", text)
        self.assertIn("#### Error 1, Error 2: same fault", text)
        self.assertIn("assign t=a;", text)
        for bound in (True, False):
            with self.subTest(bound=bound):
                record = deepcopy(records[0])
                note = {"message": "previous declaration", "source_sha256": self.digest,
                        "location": {"file": "solution.sv", "line": 2, "column": 4}}
                record["notes"] = [note]
                if not bound:
                    record.pop("source_sha256")
                    note.pop("source_sha256")
                text = self.bundle([record]).messages[-1]["content"]
                if bound:
                    self.assertIn("Error 1: Current source line 3", text)
                    self.assertIn("Note: previous declaration [Current source line 2, column 4]", text)
                else:
                    self.assertIn("Reported location: solution.sv:3:6", text)
                    self.assertIn("Note: previous declaration [solution.sv:2:4]", text)
                    self.assertNotIn("Current source line ", text)

    def test_mixed_feedback_keeps_both_warnings_before_duplicate_code(self):
        self.source = "\n".join(["module TopModule(input a, output y);"]
                                + [f"wire [31:0] stage_{i:03d};" for i in range(100)]
                                + ["assign y=a;", "endmodule", ""])
        self.digest = hashlib.sha256(self.source.encode()).hexdigest()
        records = [self.record("blocking failure", line=50),
                   self.record("distinct Vivado warning", line=51, severity="warning")]
        observation = self.observation(records)
        observation["source_diagnostics"] = [{"evidence": {
            "tool": "pyslang", "source_sha256": self.digest,
            "diagnostics": [{"code": "DiagCode(UndrivenPort)", "severity": "warning",
                             "message": "undriven port y"}]}}]
        # Same evidence without optional bound excerpts supplies the size oracle.
        unbound = deepcopy(observation)
        for record in unbound["vivado_diagnostics"]:
            record.pop("source_sha256")
        unbound["diagnostic"].pop("source_sha256")
        minimal = self.bundle([], observation=unbound)
        budget = minimal.manifest["total_chars"] + 60
        for options in ({"max_chars": budget}, {
                "model_context_tokens": minimal.manifest["estimated_input_tokens"] + 60 + 8192,
                "reserved_output_tokens": 8192}):
            with self.subTest(options=options):
                result = self.bundle([], observation=observation, **options)
                text = result.messages[-1]["content"]
                assert_numbered_source(self, text, self.source)
                self.assertIn("undriven port y", text)
                self.assertIn("distinct Vivado warning", text)
                self.assertEqual(text.count("wire [31:0] stage_048;"), 1)
                self.assertEqual(result.manifest["packing"]["slang_warnings_included"], 1)
                self.assertEqual(result.manifest["packing"]["vivado_diagnostics_included"], 2)
                self.assertFalse(result.manifest["over_budget"])
                if "reserved_output_tokens" in options:
                    self.assertEqual(result.manifest["reserved_output_tokens"], 8192)

    def test_vivado_warning_can_be_fully_omitted_during_existing_slang_review(self):
        record = self.record("long advisory " * 200, severity="warning")
        observation = self.observation([record], "passed")
        code = "DiagCode(UndrivenPort)"
        observation["warning_review_codes"] = [code]
        observation["source_diagnostics"] = [{"evidence": {
            "tool": "pyslang", "source_sha256": self.digest,
            "diagnostics": [{"code": code, "severity": "warning", "message": "undriven port y"}]}}]
        base = deepcopy(observation)
        base["vivado_diagnostics"] = []
        base["diagnostic"] = {"summary": "verification passed"}
        full = self.bundle([], observation=base)
        result = self.bundle([], observation=observation, max_chars=full.manifest["total_chars"] + 130)
        text = result.messages[-1]["content"]
        self.assertIn("undriven port y", text)
        self.assertNotIn("long advisory", text)
        self.assertNotIn("### Vivado", text)
        self.assertEqual(result.manifest["packing"]["vivado_diagnostics_included"], 0)


if __name__ == "__main__":
    unittest.main()
