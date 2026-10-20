"""Professional frontend contracts; ordinary tests never launch an EDA tool."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.tools.execution.base import ProcessResult
from agent.tools.slang import check_source
from agent.tools.types import ToolResult
from agent.verification.rtl import review_semantics


class SlangTests(unittest.TestCase):
    def test_warning_group_shares_heading_and_keeps_each_native_excerpt(self):
        from agent.context.observation import model_slang_warnings, slang_feedback_text
        source = "wire a = p == 2'd4;\nwire b = q == 2'd4;\n"
        digest = hashlib.sha256(source.encode()).hexdigest()
        message = "vector literal too large for the given number of bits (3 bits needed)"
        records = [
            {"severity": "warning", "code": "DiagCode(VectorLiteralOverflow)",
             "message": message, "arguments": ["3"], "offset": offset,
             "compiler_diagnostic": f"warning: {message}\n{line}\n              ^~~~\n"}
            for offset, line in zip((14, 34), source.splitlines())
        ]
        observation = {"candidate_hash": "sha256:" + digest, "gates": [
            {"evidence": {"tool": "pyslang", "source_sha256": digest,
                          "diagnostics": [*records, dict(records[0])]}}]}
        projected = model_slang_warnings(observation, source)
        self.assertEqual(len(projected), 2)
        text = slang_feedback_text(projected)
        self.assertEqual(text.count(message), 1)
        for record in records:
            self.assertIn(record["compiler_diagnostic"].split("\n", 1)[1], text)
        self.assertNotIn("source_sha256", records[0])
        self.assertNotIn("same declared net", text)
        self.assertLess(len(text), sum(len(r["compiler_diagnostic"]) for r in records))

    def test_warning_group_preserves_different_arguments_notes_and_unknown_locations(self):
        from agent.context.observation import slang_feedback_groups, slang_feedback_text
        base = {"severity": "warning", "code": "Width", "message": "width mismatch",
                "arguments": ["9", "8"], "offset": 10, "source_sha256": "source",
                "compiler_diagnostic": "warning: width mismatch\nassign x = y;\n       ^\n"}
        variants = [
            {"arguments": ["17", "16"]},
            {"message": "signedness mismatch"},
            {"offset": None},
            {"source_sha256": "other"},
            {"required_change": "Retain the declared interface."},
            {"compiler_diagnostic": base["compiler_diagnostic"] + "note: declared here\nlogic y;\n"},
        ]
        for change in variants:
            with self.subTest(change=change):
                records = [base, {**base, **change}]
                self.assertEqual(slang_feedback_groups(records), [[0], [1]])
                self.assertIn(records[1]["compiler_diagnostic"], slang_feedback_text(records))

    def test_warning_feedback_is_bound_deduplicated_and_keeps_severity(self):
        from agent.context.observation import model_slang_warnings, slang_feedback_text
        source = "module TopModule; endmodule"
        digest = hashlib.sha256(source.encode()).hexdigest()
        warning = {"severity": "warning", "code": "WidthTruncate", "offset": 7,
                   "message": "truncates from 9 to 8 bits"}
        evidence = {"tool": "pyslang", "source_sha256": digest,
                    "diagnostics": [warning, dict(warning), {**warning, "offset": 8}]}
        for key in ("gates", "source_diagnostics"):
            observation = {"candidate_hash": "sha256:" + digest, key: [{"evidence": evidence}]}
            projected = model_slang_warnings(observation, source)
            self.assertEqual(len(projected), 2)
            self.assertIn("Warning 1", slang_feedback_text(projected))
            self.assertNotIn("Error", slang_feedback_text(projected))
            self.assertEqual(model_slang_warnings(observation, source + "\n"), [])

    def run_report(self, records, *, identity=None, returncode=0, timed_out=False):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "solution.sv"
            code = "module TopModule(output y); assign y = 0; endmodule"
            source.write_bytes(code.encode())

            def execute(argv, *, cwd, log, stderr_log, timeout):
                self.assertIn("-I", argv)
                log.write_text(json.dumps({"schema_version": 1, "tool": "pyslang", "version": "12.0.0",
                    "top": "TopModule", "source_sha256": identity or hashlib.sha256(code.encode()).hexdigest(),
                    "diagnostics": records}), encoding="utf-8")
                return ProcessResult(returncode, timed_out, .1, str(log))

            with patch("agent.tools.slang.execute", execute):
                return check_source(source, top="TopModule", timeout=3, python="test-python")

    def test_warning_does_not_reject_candidate(self):
        result = self.run_report([{"severity": "warning", "code": "WidthTruncate",
                                   "message": "truncates from 9 to 8 bits", "offset": 34}])
        self.assertEqual(result.status, "passed")
        self.assertEqual(len(result.evidence["diagnostics"]), 1)

    def test_error_preserves_actual_message_and_source(self):
        result = self.run_report([{"severity": "error", "code": "ExpectedToken",
                                   "message": "expected ';'", "offset": 34}])
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        self.assertIn("expected ';'", result.summary)
        self.assertIn("assign y = 0", result.summary)
        self.assertNotIn("line", result.summary)

    def test_wrong_identity_is_not_rtl_failure(self):
        result = self.run_report([], identity="wrong")
        self.assertEqual(result.status, "unknown")
        self.assertFalse(result.retryable)

    def test_display_dedup_keeps_distinct_locations_and_raw_records(self):
        error = {"severity": "error", "code": "ExpectedToken",
                 "message": "expected ';'", "offset": 34}
        result = self.run_report([error, dict(error), {**error, "offset": 35}])
        self.assertEqual(len(result.evidence["diagnostics"]), 3)
        self.assertEqual(len(result.evidence["repair_errors"]), 2)

    def test_identical_messages_without_locations_are_not_merged(self):
        error = {"severity": "error", "code": "ExpectedToken", "message": "expected ';'"}
        result = self.run_report([error, dict(error)])
        self.assertEqual(len(result.evidence["repair_errors"]), 2)

    def test_different_compiler_notes_are_not_deduplicated(self):
        error = {"severity": "error", "code": "ExpectedToken",
                 "message": "expected end", "offset": 34}
        result = self.run_report([
            {**error, "compiler_diagnostic": "error: expected end\nnote: first context"},
            {**error, "compiler_diagnostic": "error: expected end\nnote: second context"}])
        self.assertEqual(len(result.evidence["repair_errors"]), 2)

    def test_compiler_resolved_object_identity_reaches_feedback(self):
        record = {"severity": "error", "code": "DiagCode(AssignToNet)",
                  "message": "cannot assign to a net", "offset": 34,
                  "declaration_offset": 24, "identifier": "y"}
        result = self.run_report([record])
        error = result.evidence["repair_errors"][0]
        for key in ("identifier", "declaration_offset", "offset"):
            self.assertEqual(error[key], record[key])
        self.assertEqual(result.evidence["diagnostics"], [record])

    def test_unknown_diagnostic_keeps_native_evidence_without_inventing_edits(self):
        native = "error: new compiler diagnostic\nnote: related information"
        result = self.run_report([{"severity": "error", "code": "FutureDiagnostic",
                                   "message": "new compiler diagnostic", "offset": None,
                                   "compiler_diagnostic": native}])
        error = result.evidence["repair_errors"][0]
        self.assertEqual(error["compiler_diagnostic"], native)
        self.assertIsNone(error["required_change"])
        self.assertEqual(error["source_spans"], [])

    def test_invalid_native_diagnostic_is_not_forwarded(self):
        for native in (None, [], ""):
            result = self.run_report([{"severity": "error", "code": "ExpectedToken",
                                       "message": "expected end", "offset": 34,
                                       "compiler_diagnostic": native}])
            self.assertEqual(result.status, "unknown")

    def test_invalid_related_declaration_is_not_model_feedback(self):
        result = self.run_report([{"severity": "error", "code": "DiagCode(AssignToNet)",
                                   "message": "cannot assign to a net", "offset": 34,
                                   "declaration_offset": -1}])
        self.assertEqual(result.status, "unknown")

    def test_worker_failure_and_timeout_are_not_rtl_failures(self):
        for options in ({"returncode": 1}, {"timed_out": True}):
            with self.subTest(options=options):
                result = self.run_report([], **options)
                self.assertEqual(result.status, "unavailable")
                self.assertFalse(result.retryable)

    def test_professional_check_replaces_text_structure_checks(self):
        professional = ToolResult("passed", "checked")
        checks = review_semantics("module TopModule; endmodule", "", "TopModule",
                                  source_result=professional)
        self.assertIn(("slang", professional), checks)
        self.assertFalse(any(name in ("source_structure", "source_delimiters") for name, _ in checks))

    def test_professional_error_stops_requirement_pattern_checks(self):
        professional = ToolResult("failed", "expected end", True)
        with patch("agent.verification.rtl.rtl.check_reset_event_control") as reset:
            checks = review_semantics("broken", "", "TopModule", source_result=professional)
        reset.assert_not_called()
        self.assertEqual(checks, (("slang", professional),))

    def test_unavailable_frontend_does_not_fall_back_or_run_requirement_checks(self):
        for status in ("unavailable", "unknown"):
            with self.subTest(status=status), \
                 patch("agent.verification.rtl.rtl.check_reset_event_control") as reset:
                result = ToolResult(status, "tool did not complete")
                checks = review_semantics("broken", "", "TopModule", source_result=result)
                self.assertEqual(checks, (("slang", result),))
                reset.assert_not_called()

    def test_malformed_diagnostic_is_not_a_candidate_error(self):
        for record in ({"severity": "error", "message": "expected end"},
                       {"severity": "error", "code": "ExpectedToken", "message": ""},
                       {"severity": "error", "code": "ExpectedToken", "message": "expected end", "offset": -1}):
            with self.subTest(record=record):
                self.assertEqual(self.run_report([record]).status, "unknown")


if __name__ == "__main__":
    unittest.main()
