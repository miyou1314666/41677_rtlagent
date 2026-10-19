"""Diagnostic identity from tool log through retrieval and model projection."""

import unittest
import json
from pathlib import Path

from agent.context.observation import model_observation_view
from agent.context.prompts import build_messages
from agent.solver.stages import error_guidance, verification_observation
from agent.tools.types import ToolResult
from agent.tools.vivado.candidate import diagnostic_record


class DiagnosticBindingTests(unittest.TestCase):
    def test_projection_does_not_union_codes_from_other_failed_stages(self):
        observation = {"attempt_id": "attempt_002", "cause": {"owner": "candidate"},
                       "stages": [
                           {"name": "compile", "outcome": "failed",
                            "diagnostic_codes": ["COMPILE"], "evidence_refs": ["compile.log"]},
                           {"name": "synthesize", "outcome": "failed",
                            "diagnostic_codes": ["SYNTH", "SECONDARY"],
                            "evidence_refs": ["synth.log"]}],
                       "diagnostic": {"summary": "primary synthesis error",
                                      "source_ref": "synth.log", "diagnostic_codes": ["SYNTH"],
                                      "location": {"file": "solution.sv", "line": 9}}}
        original = json.dumps(observation, sort_keys=True)
        view = model_observation_view(observation)
        self.assertEqual(view["failed_stage"], "synthesize")
        self.assertEqual(view["diagnostic_codes"], ["SYNTH"])
        self.assertEqual(view["location"], {"file": "solution.sv", "line": 9})
        self.assertEqual(json.dumps(observation, sort_keys=True), original)
        # An explicit empty code list must not borrow stage aggregate codes.
        view = model_observation_view({**observation, "diagnostic": {
            **observation["diagnostic"], "diagnostic_codes": []}})
        self.assertEqual(view["diagnostic_codes"], [])
        # A legacy observation without a stage binding cannot justify a union.
        view = model_observation_view({**observation, "diagnostic": {
            "summary": "unbound error", "location": None}})
        self.assertEqual(view["failed_stage"], "unknown")
        self.assertEqual(view["diagnostic_codes"], [])
        self.assertEqual(view["causal_message"], "unbound error")

    def test_current_candidate_issues_reach_repair_without_changing_primary_retrieval(self):
        log = ("ERROR: [VRFC 10-1] invalid assignment near 'net_A' [solution.sv:7]\n"
               "ERROR: [VRFC 10-1] invalid assignment near 'net_a' [solution.sv:19]\n"
               "ERROR: [VRFC 10-2] Expected: 4 Actual: 9 [solution.sv:23]\n"
               "ERROR: [VRFC 10-3] unrelated failure [other.sv:88]\n")
        diagnostic = diagnostic_record(log, stage="compile")
        diagnostic["classification"] = {
            "category": "rtl", "execution_state": "completed",
            "issues": [
                {"owner": "candidate", "kind": "rtl_diagnostic",
                 **diagnostic_record(line, stage="compile")["primary"]}
                for line in log.splitlines()[:3]
            ] + [{"owner": "tool", "kind": "unknown", "summary": log.splitlines()[3]}],
        }
        result = ToolResult("failed", diagnostic["summary"], True, evidence={
            "report": {"diagnostic": diagnostic, "vivado_version": "2026.1",
                       "stages": [{"name": "compile", "success": False}]}})
        observation = verification_observation("attempt_001", "a" * 64, result)
        main = model_observation_view(observation)
        self.assertEqual(main["diagnostic_codes"], ["[VRFC 10-1]"])
        self.assertEqual(main["location"], {"file": "solution.sv", "line": 7})
        self.assertIsNone(main["expected"])
        bundle = build_messages("Implement TopModule.", "", "module TopModule; endmodule\n",
                                result.summary, 10000, observation=observation,
                                repair_response=True)
        content = bundle.messages[-1]["content"]
        self.assertEqual(content.count("invalid assignment near 'net_A'"), 1)
        self.assertIn("invalid assignment near 'net_a'", content)
        self.assertNotIn("other.sv", content)
        payload = json.JSONDecoder().raw_decode(content.split(
            "(data; may include consequences of the primary error):\n", 1)[1])[0]
        self.assertTrue(all("location" not in item for item in payload["diagnostics"]))
        self.assertNotIn("solution.sv:19", content)
        self.assertNotIn("solution.sv:23", content)
        self.assertEqual(payload["diagnostics"][1]["expected"], "4")
        self.assertEqual(payload["diagnostics"][1]["actual"], "9")
        lessons = [{"id": f"lesson-{number}", "kind": "error_lesson", "trust_state": "promoted",
                    "diagnostic_codes": [f"[VRFC 10-{number}]"], "stable_phrases": [],
                    "match_conditions": {"stages": ["compile"], "tools": ["vivado"],
                                         "languages": ["systemverilog"]},
                    "cause": "invalid assignment", "actions": ["correct the assignment"]}
                   for number in (1, 2)]
        guidance = error_guidance(observation, {}, {"lessons": lessons}, {})
        self.assertEqual([item["memory_ids"] for item in guidance["guidance"]], [["lesson-1"]])
        self.assertEqual(guidance, error_guidance({**observation, "issues": []}, {},
                                                {"lessons": lessons}, {}))

    def test_license_and_progress_notices_do_not_become_causal_diagnostics(self):
        log = ("INFO: [Common 17-3922] A valid Vivado Design Suite license has been detected.\n"
               "INFO: [Synth 8-7079] Multithreading enabled for synth_design.\n"
               "INFO: [Synth 8-6155] done synthesizing module 'TopModule'\n")
        result = diagnostic_record(log, stage="synthesize")
        self.assertIsNone(result.get("primary"))
        self.assertEqual(result["diagnostic_codes"], [])
        self.assertIsNone(result["location"])
        self.assertIn("done synthesizing", result["summary"])

    def test_license_notice_cannot_displace_a_real_error_or_critical_warning(self):
        notice = "INFO: [Common 17-3922] A valid Vivado license has been detected.\n"
        for diagnostic, code in (
                ("ERROR: [VRFC 10-9336] redeclaration of ANSI port 'q' "
                 "is not allowed [solution.sv:13]", "[VRFC 10-9336]"),
                ("ERROR: [Synth 8-2715] width mismatch [solution.sv:17]", "[Synth 8-2715]"),
                ("CRITICAL WARNING: [Synth 8-9873] overwriting previous definition "
                 "[solution.sv:70]", "[Synth 8-9873]")):
            with self.subTest(code=code):
                result = diagnostic_record(notice + diagnostic)
                self.assertEqual(result["primary"]["summary"], diagnostic)
                self.assertEqual(result["primary"]["log_lines"], [2])
                self.assertEqual(result["diagnostic_codes"], [code])

    def test_tcl_echo_does_not_displace_real_synthesis_error(self):
        result = diagnostic_record(
            '# } message]} {puts stderr "ERROR: $message"; exit 1}\n'
            'INFO: [Synth 8-1] starting synthesis\n'
            'ERROR: [Common 17-69] Command failed: Synthesis failed\n',
            stage="synthesize")
        self.assertEqual(result["primary"]["log_lines"], [3])
        self.assertEqual(result["diagnostic_codes"], ["[Common 17-69]"])
        self.assertTrue(result["primary"]["summary"].startswith("ERROR: [Common 17-69]"))

    def test_critical_warning_that_blocks_tool_is_a_primary_diagnostic(self):
        result = diagnostic_record(
            'INFO: [Synth 8-1] starting synthesis\n'
            'CRITICAL WARNING: [Synth 8-2] unresolved reference [solution.sv:9]')
        self.assertEqual(result["primary"]["log_lines"], [2])
        self.assertEqual(result["diagnostic_codes"], ["[Synth 8-2]"])

    def test_set02_ansi_redeclaration_keeps_first_port_and_not_cascade(self):
        log = (Path(__file__).resolve().parents[1] / "fixtures" / "diagnostics"
               / "set02_ansi_redeclaration.txt").read_text(encoding="utf-8")
        result = diagnostic_record(log, stage="compile")
        self.assertEqual(result["location"], {"file": "solution.sv", "line": 11})
        self.assertEqual(result["diagnostic_codes"], ["[VRFC 10-9336]"])
        self.assertIn("'q'", result["primary"]["summary"])
        self.assertNotIn("streak", result["primary"]["summary"])
        self.assertNotIn("10-8530", result["primary"]["summary"])
        self.assertIn("streak", result["summary"])
        self.assertIn("10-8530", result["summary"])

    def test_secondary_error_cannot_supply_primary_metadata(self):
        for separator in ("", "INFO: progress\n" * 8):
            with self.subTest(separator=bool(separator)):
                log = ("ERROR: [VRFC 10-1] missing declaration\n" + separator
                       + "ERROR: [VRFC 10-2] Expected: 4 actual: 9 [other.sv:88]")
                result = diagnostic_record(log, stage="compile")
                self.assertEqual(result["diagnostic_codes"], ["[VRFC 10-1]"])
                self.assertIsNone(result["location"])
                self.assertIsNone(result["expected"])
                self.assertIsNone(result["actual"])
                self.assertEqual(result["primary"]["log_lines"], [1])
                self.assertNotIn("other.sv", result["primary"]["summary"])
                self.assertIn("other.sv", result["summary"])

    def test_adjacent_explicit_continuations_remain_bound(self):
        result = diagnostic_record(
            "FATAL: checker mismatch\n  Expected: 4\n  Actual: 9\n"
            "  File: tb.sv:42\nERROR: another message [other.sv:88]")
        self.assertEqual(result["expected"], "4")
        self.assertEqual(result["actual"], "9")
        self.assertEqual(result["location"], {"file": "tb.sv", "line": 42})
        self.assertEqual(result["primary"]["log_lines"], [1, 2, 3, 4])

    def test_header_or_unrecognized_text_ends_continuation(self):
        for boundary in ("INFO: progress", "WARNING: other check", "", "unrelated text"):
            with self.subTest(boundary=boundary):
                result = diagnostic_record(
                    "FATAL: mismatch\nExpected: 4\n" + boundary
                    + "\nActual: 9\nFile: other.sv:88")
                self.assertEqual(result["expected"], "4")
                self.assertIsNone(result["actual"])
                self.assertIsNone(result["location"])

    def test_preceding_warning_cannot_supply_location(self):
        result = diagnostic_record(
            "WARNING: Expected: 4 actual: 9 [other.sv:88]\n"
            "ERROR: missing declaration")
        self.assertIsNone(result["location"])
        self.assertIsNone(result["expected"])
        self.assertEqual(result["primary"]["log_lines"], [2])

    def test_primary_metadata_survives_small_summary_budget(self):
        result = diagnostic_record(
            "ERROR: [VRFC 10-1] " + "detail " * 100
            + " Expected: 4 actual: 9 [solution.sv:42]", limit=80)
        self.assertLessEqual(len(result["primary"]["summary"]), 80)
        self.assertEqual(result["location"], {"file": "solution.sv", "line": 42})
        self.assertEqual(result["expected"], "4")
        self.assertEqual(result["actual"], "9")

    def test_secondary_code_and_phrase_cannot_trigger_repair_experience(self):
        diagnostic = diagnostic_record(
            "ERROR: [VRFC 10-1] missing declaration\n"
            "ERROR: [VRFC 10-2] unrelated arithmetic mismatch [other.sv:88]",
            stage="compile")
        diagnostic["source_ref"] = "compile.console.log"
        result = ToolResult("failed", diagnostic["summary"], True, evidence={
            "report": {"vivado_version": "2026.1", "diagnostic": diagnostic,
                       "stages": [{"name": "compile", "success": False}]}})
        observation = verification_observation("attempt_001", "a" * 64, result)
        self.assertEqual(observation["diagnostic"]["log_lines"], [1])
        self.assertEqual(observation["diagnostic"]["source_ref"], "compile.console.log")
        view = model_observation_view(observation)
        self.assertEqual(view["diagnostic_codes"], ["[VRFC 10-1]"])
        self.assertNotIn("arithmetic", view["causal_message"])
        self.assertIsNone(view["location"])

        def lesson(identifier, codes, phrases):
            return {"id": identifier, "kind": "error_lesson", "trust_state": "promoted",
                    "diagnostic_codes": codes, "stable_phrases": phrases,
                    "match_conditions": {"stages": ["compile"], "tools": ["vivado"],
                                         "languages": ["systemverilog"]},
                    "cause": identifier, "actions": [identifier]}

        guidance = error_guidance(observation, {}, {"lessons": [
            lesson("primary", ["[VRFC 10-1]"], []),
            lesson("secondary-code", ["[VRFC 10-2]"], []),
            lesson("secondary-phrase", [], ["unrelated arithmetic mismatch"]),
        ]}, {})
        self.assertEqual([item["memory_ids"] for item in guidance["guidance"]], [["primary"]])
        self.assertEqual(guidance["rejection_summary"]["diagnostic_mismatch"], 2)
        bundle = build_messages(
            "Implement TopModule.", "", "module TopModule; endmodule\n",
            result.summary, 10000, observation=observation, guidance=guidance,
            repair_response=True)
        sent = "\n".join(message["content"] for message in bundle.messages)
        self.assertIn("missing declaration", sent)
        self.assertNotIn("unrelated arithmetic mismatch", sent)
        self.assertNotIn("other.sv", sent)
        self.assertNotIn("secondary-code", sent)

    def test_unstructured_legacy_report_still_reaches_model(self):
        result = ToolResult("failed", "ERROR: [VRFC 10-1] missing declaration", True,
                            evidence={"report": {"stages": [
                                {"name": "compile", "success": False}]}})
        view = model_observation_view(verification_observation("attempt_001", "a" * 64, result))
        self.assertEqual(view["causal_message"], result.summary)
        self.assertEqual(view["diagnostic_codes"], ["[VRFC 10-1]"])


if __name__ == "__main__":
    unittest.main()
