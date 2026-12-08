"""Offline checks for compiler-location binding to the exact candidate source."""

import hashlib
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.context.prompts import build_messages
from agent.solver.stages import verification_observation
from agent.tools.execution.base import ProcessResult
from agent.tools.types import ToolResult
from agent.tools.vivado.candidate import verify_candidate


class RepairSourceBindingTests(unittest.TestCase):
    source = "module TopModule(output reg q);\nq <= 1'b1;\nendmodule\n"

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.digest = hashlib.sha256(self.source.encode("utf-8")).hexdigest()

    def run_verification(self, location, *, source=None, returncode=1,
                         message="syntax error near '<='"):
        original = self.root / "original.sv"
        original.write_text(self.source if source is None else source,
                            encoding="utf-8", newline="")

        def execute(argv, *, cwd, log, timeout):
            preflight = log.name == "preflight.console.log"
            actual_location = location(cwd / "solution.sv") if callable(location) else location
            diagnostic = "ERROR: [VRFC 10-4982] " + message + actual_location
            log.write_text("FODEX_PREFLIGHT_PASS\n" if preflight else diagnostic,
                           encoding="utf-8")
            return ProcessResult(0 if preflight else returncode, False,
                                 0.001, str(log), None)

        capability = ToolResult("passed", "fake tools", evidence={"tools": {
            name: name for name in ("vivado", "xvlog", "xelab")}})
        with patch("agent.tools.vivado.candidate.availability", return_value=capability), \
                patch("agent.tools.vivado.candidate.native.execute", side_effect=execute):
            return verify_candidate(original, top="TopModule", timeout=10,
                                    use_environment=False, scratch=self.root)

    def issue(self, location, *, source=None):
        result = self.run_verification(location, source=source)
        issues = result.evidence["report"]["diagnostic"]["classification"]["issues"]
        return [issue for issue in issues if issue["kind"] == "rtl_diagnostic"]

    def test_matching_absolute_and_relative_paths_bind_exact_source(self):
        for path in ("absolute", "solution.sv", "./solution.sv"):
            with self.subTest(path=path):
                location = ((lambda staged: f" [{staged}:2]") if path == "absolute"
                            else f" [{path}:2]")
                issues = self.issue(location, source=self.source)
                self.assertEqual(len(issues), 1)
                self.assertEqual(issues[0]["source_sha256"], self.digest)
                self.assertEqual(issues[0]["location"]["line"], 2)
                if path == "absolute":
                    self.assertTrue(Path(issues[0]["location"]["file"]).is_absolute())
                else:
                    self.assertEqual(issues[0]["location"]["file"], path)

    def test_same_basename_in_other_directory_is_not_bound(self):
        for path in (str(self.root / "other" / "solution.sv"), "../other/solution.sv",
                     "other.sv"):
            with self.subTest(path=path):
                self.assertEqual(self.issue(f" [{path}:2]", source=self.source), [])

    def test_out_of_range_line_keeps_diagnostic_without_source_binding(self):
        for number in (4, 999):
            with self.subTest(number=number):
                issues = self.issue(f" [solution.sv:{number}]", source=self.source)
                self.assertEqual(len(issues), 1)
                self.assertNotIn("source_sha256", issues[0])
                self.assertEqual(issues[0]["location"]["line"], number)
        self.assertEqual(self.issue(" [solution.sv:0]", source=self.source), [])

    def test_unlocated_diagnostic_has_no_source_binding(self):
        for location in ("", " [solution.sv]", " [solution.sv:unknown]"):
            with self.subTest(location=location):
                issues = self.issue(location, source=self.source)
                self.assertEqual(len(issues), 1)
                self.assertIsNone(issues[0]["location"])
                self.assertNotIn("source_sha256", issues[0])

    def test_empty_source_has_no_source_binding(self):
        issues = self.issue(" [solution.sv:1]", source="")
        self.assertEqual(len(issues), 1)
        self.assertNotIn("source_sha256", issues[0])

    def test_real_line_directive_disables_binding_without_changing_diagnostic(self):
        source = '`line 2 "solution.sv" 0\n' + self.source
        expected = self.issue(" [solution.sv:2]")
        del expected[0]["source_sha256"]
        expected[0].pop("repair_detail", None)
        self.assertEqual(self.issue(" [solution.sv:2]", source=source),
                         expected)

    def test_line_directive_in_comments_and_strings_does_not_disable_binding(self):
        for note in ('// `line 2 "solution.sv" 0\n',
                     '/* `line 2 "solution.sv" 0 */\n',
                     'localparam NOTE = "`line";\n'):
            with self.subTest(note=note):
                source = note + self.source
                issues = self.issue(" [solution.sv:2]", source=source)
                self.assertEqual(issues[0]["source_sha256"],
                                 hashlib.sha256(source.encode("utf-8")).hexdigest())

    def test_only_cr_and_lf_count_as_source_line_breaks(self):
        for newline in ("\r", "\n", "\r\n"):
            for terminator in ("", newline):
                with self.subTest(newline=newline, terminator=terminator):
                    source = newline.join(("module TopModule; // \v\f\u2028",
                                           "endmodule")) + terminator
                    issues = self.issue(" [solution.sv:2]", source=source)
                    # verify_candidate hashes its read_text input, whose CR/LF
                    # line endings have already been normalized to LF.
                    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
                    self.assertEqual(issues[0]["source_sha256"],
                                     hashlib.sha256(normalized.encode("utf-8")).hexdigest())
                    self.assertNotIn("source_sha256",
                                     self.issue(" [solution.sv:3]", source=source)[0])

    def result(self, diagnostic):
        return ToolResult("failed", "failed", True, evidence={
            "report": {"stages": [{"name": "compile", "success": False}],
                       "diagnostic": diagnostic}})

    def test_observation_keeps_selected_primary_binding_and_issues(self):
        issue = self.issue(" [solution.sv:2]", source=self.source)[0]
        diagnostic = {"primary": issue, "summary": "full log", "source_sha256": "other",
                      "classification": {"category": "rtl", "issues": [issue]}}
        observation = verification_observation("attempt_001", self.digest,
                                               self.result(diagnostic))
        self.assertEqual(observation["diagnostic"]["source_sha256"], self.digest)
        self.assertEqual(observation["diagnostic"]["summary"], issue["summary"])
        self.assertEqual(observation["issues"], [issue])
        self.assertIs(observation["issues"][0], issue)
        self.assertEqual(observation["cause"]["owner"], "candidate")
        self.assertTrue(observation["cause"]["actionable"])

    def test_observation_keeps_structured_binding_when_no_primary(self):
        diagnostic = {"summary": "syntax error", "source_sha256": self.digest,
                      "location": {"file": "solution.sv", "line": 2}}
        observation = verification_observation("attempt_001", self.digest,
                                               self.result(diagnostic))
        self.assertEqual(observation["diagnostic"]["source_sha256"], self.digest)

    def test_primary_without_binding_does_not_borrow_from_other_diagnostic(self):
        diagnostic = {"primary": {"summary": "unlocated primary"},
                      "source_sha256": self.digest,
                      "repair_detail": {"required_change": "unrelated action"}}
        observation = verification_observation("attempt_001", self.digest,
                                               self.result(diagnostic))
        self.assertNotIn("source_sha256", observation["diagnostic"])
        self.assertNotIn("repair_detail", observation["diagnostic"])

    def test_prob091_scope_fact_reaches_model_without_changing_compiler_error(self):
        source = (Path(__file__).parents[1] / "fixtures/rtl_structure/set5_on_prob091_after_edit.sv").read_text(encoding="utf-8")
        result = self.run_verification(" [solution.sv:43]", source=source)
        primary = result.evidence["report"]["diagnostic"]["primary"]
        self.assertEqual(primary["summary"], "ERROR: [VRFC 10-4982] syntax error near '<=' [solution.sv:43]")
        detail = primary["repair_detail"]
        self.assertEqual(detail["kind"], "module_scope_assignment")
        self.assertIn("q", detail["error_message"])
        self.assertIn("always @(posedge clk)", detail["error_message"])
        self.assertIn("module", detail["error_message"])
        self.assertIn("q", detail["required_change"])
        self.assertIn("procedural", detail["required_change"])
        statement = detail["statement_span"]
        self.assertTrue(source[statement["start"]:statement["end"]].startswith("q <="))
        self.assertTrue(source[statement["start"]:statement["end"]].endswith(";"))
        observation = verification_observation("attempt_002", hashlib.sha256(source.encode()).hexdigest(), result)
        self.assertEqual(observation["diagnostic"]["repair_detail"], detail)
        user = build_messages("Implement TopModule.", "", source, "", 30000,
                              repair_response=True, observation=observation).messages[-1]["content"]
        current = user.split("## Current check", 1)[1]
        self.assertIn(detail["required_change"], current)
        self.assertIn(detail["error_message"], current)
        self.assertIn("syntax error near '<='", current)
        self.assertNotIn("Use Message in Current check", current)
        self.assertEqual(result.status, "failed")

    def test_scope_feedback_does_not_replace_a_different_primary_error(self):
        result = self.run_verification(" [solution.sv:2]", message="width mismatch for q")
        primary = result.evidence["report"]["diagnostic"]["primary"]
        self.assertNotIn("repair_detail", primary)
        self.assertIn("width mismatch", primary["summary"])
        result = self.run_verification(" [solution.sv:1]\nERROR: [VRFC 10-4982] syntax error near '<=' [solution.sv:2]")
        diagnostics = result.evidence["report"]["diagnostic"]
        self.assertNotIn("repair_detail", diagnostics["primary"])
        self.assertEqual(len(diagnostics["classification"]["issues"]), 2)
        self.assertTrue(all("repair_detail" not in item for item in diagnostics["classification"]["issues"]))

    def test_shared_error_line_does_not_attach_action_to_the_wrong_assignment(self):
        source = ("module TopModule(output reg q, output reg r);\n"
                  "q <= 1'b1; r <= 1'b1;\nendmodule\n")
        result = self.run_verification(" [solution.sv:2]", source=source,
                                       message="syntax error near 'r'")
        primary = result.evidence["report"]["diagnostic"]["primary"]
        self.assertNotIn("repair_detail", primary)
        observation = verification_observation("attempt_001", hashlib.sha256(source.encode()).hexdigest(), result)
        user = build_messages("Implement TopModule.", "", source, "", 30000,
                              repair_response=True, observation=observation).messages[-1]["content"]
        self.assertIn("syntax error near 'r'", user)
        self.assertIn("q <= 1'b1; r <= 1'b1;", user)
        self.assertNotIn("Move the complete nonblocking assignment", user)

    def test_verify_candidate_uses_source_even_when_process_terminates(self):
        for returncode in (1, -11):
            with self.subTest(returncode=returncode):
                result = self.run_verification(" [solution.sv:2]", returncode=returncode)
                diagnostic = result.evidence["report"]["diagnostic"]
                issues = diagnostic["classification"]["issues"]
                self.assertEqual(issues[0]["source_sha256"], self.digest)
                self.assertEqual(result.status, "failed" if returncode == 1 else "unavailable")
                self.assertEqual((self.root / "original.sv").read_text(encoding="utf-8"),
                                 self.source)
                if returncode == 1:
                    self.assertEqual(diagnostic["primary"]["source_sha256"], self.digest)
                else:
                    self.assertEqual(issues[-1]["kind"], "process_termination")


if __name__ == "__main__":
    unittest.main()
