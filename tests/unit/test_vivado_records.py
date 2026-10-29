"""Offline native-message retention; simulated processes do not invoke Vivado."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.tools.execution.base import ProcessResult
from agent.tools.types import ToolResult
from agent.tools.vivado.candidate import diagnostic_messages, diagnostic_record, verify_candidate


class VivadoMessageTests(unittest.TestCase):
    def test_optional_columns_survive_native_message_and_note_parsing(self):
        for location in ("[solution.sv:2:{}]", "C:/run/solution.sv:2:{}"):
            with self.subTest(location=location):
                records = diagnostic_messages("\n".join([
                    "ERROR: [VRFC 10-1] conflict " + location.format(6),
                    "NOTE: previous declaration [solution.sv:1:3]",
                    "ERROR: [VRFC 10-1] conflict " + location.format(9),
                ]), "compile")
                self.assertEqual([item["location"]["column"] for item in records], [6, 9])
                self.assertEqual(records[0]["notes"][0]["location"],
                                 {"file": "solution.sv", "line": 1, "column": 3})
        for suffix in ("2", "2:0"):
            record = diagnostic_messages("ERROR: fault [solution.sv:" + suffix + "]", "compile")[0]
            self.assertEqual(record["location"], {"file": "solution.sv", "line": 2})

    def test_repeated_note_continuation_stays_with_its_own_location(self):
        records = diagnostic_messages("\n".join([
            "ERROR: [VRFC 10-1] conflict [solution.sv:2]",
            "NOTE: first declaration [solution.sv:1]",
            "NOTE: second declaration [solution.sv:3]",
            "NOTE: first declaration [solution.sv:1]",
            "  expanded explanation of first declaration",
            "NOTE: second declaration [solution.sv:3]",
        ]), "compile")
        notes = records[0]["notes"]
        self.assertEqual(len(notes), 3)
        self.assertEqual(notes[1]["message"], "NOTE: second declaration [solution.sv:3]")
        self.assertEqual(notes[2]["location"]["line"], 1)
        self.assertTrue(notes[2]["message"].endswith("expanded explanation of first declaration"))

    def test_all_severities_and_unknown_codes_keep_original_text(self):
        lines = ["ERROR: [Future 123-456] new diagnostic [solution.sv:2]",
                 "CRITICAL WARNING: [Synth 8-1] unsupported structure",
                 "WARNING: unknown future warning",
                 "NOTE: check this related declaration [solution.sv:1]",
                 "INFO: progress",
                 "NOTE: independent note"]
        records = diagnostic_messages("\n".join(lines), "synthesize")
        self.assertEqual([item["severity"] for item in records],
                         ["error", "critical_warning", "warning", "note"])
        self.assertEqual(records[0]["message"], lines[0])
        self.assertEqual(records[1]["location"], None)
        self.assertEqual(records[2]["notes"], [{"message": lines[3],
                                               "location": {"file": "solution.sv", "line": 1}}])

    def test_exact_duplicates_merge_but_locations_messages_and_notes_do_not(self):
        error = "ERROR: [VRFC 10-1] conflict [solution.sv:2]"
        other = error.replace(":2]", ":3]")
        note = "NOTE: previous declaration [solution.sv:1]"
        records = diagnostic_messages("\n".join([
            error, note, error, note, other, error,
            error.replace("conflict", "other cause"),
            error.replace("ERROR", "WARNING")]), "compile")
        self.assertEqual(len(records), 5)
        self.assertEqual(records[0]["notes"][0]["message"], note)
        self.assertEqual(records[0]["log_lines"], [1, 3])
        self.assertEqual(records[1]["location"]["line"], 3)
        self.assertEqual(records[2]["notes"], [])
        self.assertEqual(records[3]["message"], error.replace("conflict", "other cause"))
        self.assertEqual(records[4]["severity"], "warning")

    def test_coded_notes_and_prose_are_not_guessed_to_be_related(self):
        records = diagnostic_messages("\n".join([
            "ERROR: [VRFC 10-1] first",
            "NOTE: [VRFC 10-2] independent coded message",
            "progress without a severity",
            "NOTE: standalone text",
            "ERROR: [VRFC 10-3] second",
            "File: solution.sv:2",
            "Expected: 8 bits", "Actual: 4 bits"]), "compile")
        self.assertEqual(len(records), 4)
        self.assertEqual(records[0]["notes"], [])
        self.assertEqual(len(records[-1]["notes"]), 3)
        self.assertEqual(records[-1]["notes"][0]["location"],
                         {"file": "solution.sv", "line": 2})
        self.assertEqual(records[-1]["location"], {"file": "solution.sv", "line": 2})

    def test_full_records_survive_summary_limit_and_keep_caught_tcl_error(self):
        log = ("ERROR: [Synth 8-3380] loop condition does not converge after 2000 iterations "
               "[solution.sv:94]\nERROR: [Synth 8-6156] failed synthesizing module 'TopModule' "
               "[solution.sv:1]\nWARNING: [Synth 8-100] " + "detail " * 1000)
        details = diagnostic_record(log, limit=100, stage="synthesize")
        records = diagnostic_messages(log, "synthesize")
        self.assertLessEqual(len(details["summary"]), 100)
        self.assertEqual(len(records), 3)
        self.assertTrue(records[-1]["message"].endswith("detail"))
        self.assertGreater(len(records[-1]["message"]), 6000)
        caught = ("FODEX_TCL_STAGE=synthesize\nFODEX_TCL_ERRORINFO_BEGIN\n"
                  "[Synth 8-1] invalid RTL\nFODEX_TCL_ERRORINFO_END")
        self.assertEqual(diagnostic_messages(caught, "synthesize")[0]["severity"], "error")
        self.assertEqual(diagnostic_messages(caught, "compile"), [])

    def test_archived_native_location_formats_keep_distinct_diagnostics(self):
        log = ('ERROR: [XSIM 43-4286] "C:/run/solution.sv" Line 20. '
               "Undefined system function '$parity'\n"
               "ERROR: [VRFC 10-1219] part-select direction is opposite from prefix "
               "index direction [solution.sv:8]\n"
               "ERROR: [XSIM 43-3322] Static elaboration of top level Verilog design "
               "unit(s) in library work failed.")
        records = diagnostic_messages(log, "elaborate")
        self.assertEqual(len(records), 3)
        self.assertEqual(records[0]["location"], {"file": "C:/run/solution.sv", "line": 20})
        self.assertEqual(records[1]["location"], {"file": "solution.sv", "line": 8})
        self.assertIsNone(records[2]["location"])
        self.assertEqual([item["diagnostic_codes"] for item in records],
                         [["[XSIM 43-4286]"], ["[VRFC 10-1219]"], ["[XSIM 43-3322]"]])

    def test_wrapped_native_message_and_note_preserve_code_and_caret(self):
        log = ("ERROR: [VRFC 10-1] invalid expression\n"
               "  near 'a + b' [solution.sv:2]\n"
               "    assign y = a + b;\n"
               "               ^\n"
               "NOTE: declaration\n  at [solution.sv:1]\n"
               " INFO: normal progress\n  not part of the diagnostic\n"
               "WARNING: [Synth 8-1] warning\n\n  unrelated later prose\n"
               "ERROR: [Synth 8-2] cause\n  while executing\n  synth_design")
        records = diagnostic_messages(log, "compile")
        self.assertEqual(records[0]["message"], log.split("\nNOTE:")[0])
        self.assertEqual(records[0]["location"], {"file": "solution.sv", "line": 2})
        self.assertEqual(records[0]["notes"], [{"message": "NOTE: declaration\n  at [solution.sv:1]",
                                               "location": {"file": "solution.sv", "line": 1}}])
        self.assertEqual(records[1]["message"], "WARNING: [Synth 8-1] warning")
        self.assertEqual(records[2]["message"], "ERROR: [Synth 8-2] cause")

    def test_primary_header_identity_survives_wrapping_and_explicit_fields(self):
        for detail in ("  reported expression wraps here", "Expected: 8 bits\nActual: 4 bits"):
            with self.subTest(detail=detail):
                log = ("ERROR: [Common 17-69] Command failed: Synthesis failed.\n"
                       "ERROR: [Synth 8-1] invalid RTL\n" + detail)
                result = diagnostic_record(log, stage="synthesize")
                primary_line = result["primary"]["log_lines"][0]
                selected = [record for record in diagnostic_messages(log, "synthesize")
                            if primary_line in record["log_lines"]]
                self.assertEqual(len(selected), 1)
                self.assertEqual(selected[0]["diagnostic_codes"], ["[Synth 8-1]"])
                self.assertEqual(selected[0]["log_lines"], [2])

    def test_tcl_echo_deduplicates_matching_severity_prefix_without_changing_display(self):
        cause = "[Synth 8-2715] width mismatch [solution.sv:2]"
        for prefix in ("ERROR: ", "ERROR: ERROR: "):
            with self.subTest(prefix=prefix):
                log = (prefix + cause + "\nFODEX_TCL_STAGE=synthesize\n"
                       "FODEX_TCL_ERRORINFO_BEGIN\n" + cause + "\nFODEX_TCL_ERRORINFO_END")
                records = diagnostic_messages(log, "synthesize")
                self.assertEqual(len(records), 1)
                self.assertEqual(records[0]["message"], prefix + cause)
                self.assertEqual(records[0]["log_lines"], [1, 4])

    def test_tcl_echo_keeps_different_notes_locations_and_severities(self):
        cause = "[Synth 8-2715] width mismatch [solution.sv:2]"
        variants = (("ERROR: " + cause, "NOTE: earlier declaration [solution.sv:1]"),
                    ("WARNING: " + cause, ""),
                    ("ERROR: " + cause.replace(":2]", ":3]"), ""))
        for first, note in variants:
            with self.subTest(first=first, note=note):
                log = (first + "\n" + note + "\nFODEX_TCL_STAGE=synthesize\n"
                       "FODEX_TCL_ERRORINFO_BEGIN\n" + cause + "\nFODEX_TCL_ERRORINFO_END")
                self.assertEqual(len(diagnostic_messages(log, "synthesize")), 2)

    def test_quoted_code_in_wrapped_text_or_note_is_not_a_new_header(self):
        log = ('ERROR: [VRFC 10-1] invalid expression\n'
               '  near "[Synth 8-1]" [solution.sv:2]\n'
               '    ^\nNOTE: string "[VRFC 10-2]" declared here [solution.sv:1]\n'
               '  value is "[Synth 8-2]"\n')
        records = diagnostic_messages(log, "compile")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0]["message"], log.split("\nNOTE:")[0])
        self.assertEqual(records[0]["diagnostic_codes"], ["[VRFC 10-1]"])
        self.assertEqual(records[0]["location"], {"file": "solution.sv", "line": 2})
        self.assertEqual(records[0]["notes"][0]["message"], "NOTE:" + log.split("\nNOTE:")[1].rstrip())

    def test_bare_code_header_does_not_join_the_previous_error(self):
        records = diagnostic_messages("ERROR: [VRFC 10-1] first\n"
                                      "  [VRFC 10-2] separate unclassified message\n"
                                      "    subsequent text\n", "compile")
        self.assertEqual(records[0]["message"], "ERROR: [VRFC 10-1] first")


class VivadoReportMessageTests(unittest.TestCase):
    source = "module TopModule(output logic y);\nassign y = 1'b0;\nendmodule\n"

    def run_flow(self, stage_logs, *, failed=None, source=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        source_path = root / "source.sv"
        source_path.write_text(self.source if source is None else source,
                               encoding="utf-8", newline="")

        def execute(argv, *, cwd, log, timeout):
            stage = log.name.split(".")[0]
            text = stage_logs.get(stage, "")
            if stage == "preflight":
                text += "\nFODEX_PREFLIGHT_PASS\n"
            if stage == "synthesize" and failed != stage:
                text += "\nFODEX_SYNTH_PASS\n"
                for name in ("synthesized.dcp", "utilization.rpt"):
                    (cwd / name).write_text("mock artifact", encoding="utf-8")
            log.write_text(text, encoding="utf-8")
            return ProcessResult(int(stage == failed), False, 0.001, str(log), None)

        capability = ToolResult("passed", "mock tools", evidence={"tools": {
            name: name for name in ("vivado", "xvlog", "xelab")}})
        with patch("agent.tools.vivado.candidate.availability", return_value=capability), \
                patch("agent.tools.vivado.candidate.native.execute", side_effect=execute):
            return verify_candidate(source_path, top="TopModule", timeout=10,
                                    use_environment=False, scratch=root)

    def test_success_keeps_each_executed_stages_warning_without_changing_verdict(self):
        logs = {stage: f"WARNING: [VRFC 10-1] {stage} warning [solution.sv:2]"
                for stage in ("compile", "elaborate", "synthesize")}
        result = self.run_flow(logs)
        self.assertEqual(result.status, "passed")
        report = result.evidence["report"]
        self.assertEqual([item["stage"] for item in report["diagnostics"]], list(logs))
        expected_hash = hashlib.sha256(self.source.encode("utf-8")).hexdigest()
        self.assertTrue(all(item["source_sha256"] == expected_hash
                            for item in report["diagnostics"]))
        archived = json.loads(Path(report["result_file"]).read_text(encoding="utf-8"))
        self.assertEqual(archived["diagnostics"], report["diagnostics"])
        self.assertIsNone(report["official_level"])

    def test_failure_retains_earlier_stage_warning_and_preserves_primary_ownership(self):
        error = "ERROR: [Synth 8-3380] loop condition does not converge [solution.sv:2]"
        result = self.run_flow({
            "compile": "WARNING: [VRFC 10-1] first stage warning [solution.sv:1]",
            "synthesize": error + "\nNOTE: related declaration [solution.sv:1]",
        }, failed="synthesize")
        self.assertEqual(result.status, "failed")
        self.assertTrue(result.retryable)
        report = result.evidence["report"]
        self.assertEqual([item["stage"] for item in report["diagnostics"]],
                         ["compile", "synthesize"])
        self.assertEqual(report["diagnostic"]["primary"]["summary"], error)
        self.assertEqual(report["diagnostic"]["classification"]["category"], "rtl")
        note = report["diagnostics"][-1]["notes"][0]
        self.assertEqual(note["source_sha256"], report["diagnostics"][-1]["source_sha256"])

    def test_foreign_missing_and_remapped_locations_do_not_bind_source(self):
        log = ("WARNING: [VRFC 10-1] first [other/solution.sv:2]\n"
               "NOTE: correct location [solution.sv:1]\n"
               "WARNING: [VRFC 10-2] missing\n"
               "NOTE: foreign location [other/solution.sv:1]\n"
               "WARNING: [VRFC 10-3] outside source [solution.sv:99]")
        records = self.run_flow({"compile": log}).evidence["report"]["diagnostics"]
        self.assertTrue(all("source_sha256" not in item for item in records))
        self.assertIn("source_sha256", records[0]["notes"][0])
        self.assertNotIn("source_sha256", records[1]["notes"][0])
        remapped = '`line 1 "solution.sv" 0\n' + self.source
        records = self.run_flow({"compile": log}, source=remapped).evidence["report"]["diagnostics"]
        self.assertNotIn("source_sha256", records[0]["notes"][0])

    def test_explicit_file_field_binds_main_error_but_secondary_note_does_not(self):
        log = ("WARNING: [VRFC 10-1] parent diagnostic\nFile: solution.sv:2\n"
               "WARNING: [VRFC 10-2] unlocated parent\nNOTE: related [solution.sv:1]\n"
               "WARNING: [VRFC 10-3] unlocated parent\nNOTE: previous declaration\nFile: solution.sv:1")
        records = self.run_flow({"compile": log}).evidence["report"]["diagnostics"]
        self.assertIn("source_sha256", records[0])
        self.assertNotIn("source_sha256", records[1])
        self.assertIn("source_sha256", records[1]["notes"][0])
        self.assertNotIn("source_sha256", records[2])
        self.assertIn("source_sha256", records[2]["notes"][1])

    def test_compile_failure_never_lists_unexecuted_stages(self):
        error = "ERROR: [VRFC 10-1] invalid RTL [solution.sv:2]"
        report = self.run_flow({"compile": error}, failed="compile").evidence["report"]
        self.assertEqual([item["name"] for item in report["stages"]], ["preflight", "compile"])
        self.assertEqual([item["stage"] for item in report["diagnostics"]], ["compile"])


if __name__ == "__main__":
    unittest.main()
