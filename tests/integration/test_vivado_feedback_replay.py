"""Archived native diagnostics through the tool-result and repair-prompt boundary.

Offline replay only: the standalone source is deliberately synthetic and no
archived diagnostic is hash-bound to it. No model or Vivado process is started.
"""

from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import unittest

from agent.context.observation import model_vivado_diagnostics
from agent.context.prompts import build_messages
from agent.solver.stages import verification_observation
from agent.tools.types import ToolResult
from agent.tools.vivado.candidate import diagnostic_messages, diagnostic_record


FIXTURE = Path(__file__).parents[1] / "fixtures/vivado_feedback/archived_logs.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
SOURCE = "module ReplayFixture(output wire y); assign y = 1'b0; endmodule\n"


def native_text(line):
    """Expected message prose; model formatting may omit severity/code/path labels."""
    line = re.sub(r"\s*\[solution\.sv:\d+\]$", "", line)
    line = re.sub(r'^.*?\[[A-Za-z][A-Za-z0-9_ ]*\d+-\d+\]\s*', "", line)
    return re.sub(r'^"solution\.sv" Line \d+\.\s*', "", line)


def replay(stages):
    """Use native parsing; retain stage attribution from the archived invocation."""
    records, outcomes = [], []
    for stage in stages:
        log = "\n".join(stage["lines"])
        records.extend(diagnostic_messages(log, stage["stage"]))
        outcomes.append({"name": stage["stage"], "success": stage["passed"]})
        if not stage["passed"]:
            failure = diagnostic_record(log, stage=stage["stage"])
    report = {"diagnostics": records, "stages": outcomes,
              "diagnostic": failure, "vivado_version": "2026.1"}
    result = ToolResult("failed", failure["summary"], True, {"report": report})
    observation = verification_observation(
        "attempt_001", hashlib.sha256(SOURCE.encode()).hexdigest(), result, source=SOURCE)
    bundle = build_messages("Preserve the required output behavior.", "", SOURCE, "",
                            60000, repair_response=True, observation=observation)
    return records, observation, bundle


class ArchivedVivadoFeedbackTests(unittest.TestCase):
    def test_all_native_diagnostics_survive_parser_observation_and_prompt(self):
        for case in CASES:
            with self.subTest(case=case["id"]):
                records, observation, bundle = replay(case["stages"])
                lines = [line for stage in case["stages"] for line in stage["lines"]]
                self.assertEqual([item["message"] for item in records], lines)
                self.assertEqual(observation["vivado_diagnostics"], records)
                for stage in case["stages"]:
                    self.assertEqual(
                        Counter(item["severity"] for item in records
                                if item["stage"] == stage["stage"]),
                        stage["expected_severities"])
                text = "\n".join(message["content"] for message in bundle.messages)
                for message, count in Counter(map(native_text, lines)).items():
                    self.assertEqual(text.count(message), count, message)
                for record in records:
                    for code in record["diagnostic_codes"]:
                        self.assertIn(code, text)
                packing = bundle.manifest["packing"]
                self.assertEqual(packing["vivado_diagnostics_available"], len(lines))
                self.assertEqual(packing["vivado_diagnostics_included"], len(lines))
                self.assertEqual(packing["vivado_diagnostics_omitted"], 0)
                # Archived locations must not bind to unrelated replay RTL.
                projected = model_vivado_diagnostics(observation, SOURCE)
                self.assertTrue(all(not item["excerpts"] for item in projected))
                self.assertTrue(all(item["required_change"] is None for item in projected))
                self.assertNotIn("Required edit:", text)
                self.assertNotIn("Candidate:", text)
                self.assertNotIn("Owner:", text)

    def test_passed_elaboration_warning_survives_later_synthesis_failure(self):
        case = next(case for case in CASES if case["id"] == "s1p083_out_of_range")
        records, observation, bundle = replay(case["stages"])
        self.assertEqual(records[0]["severity"], "warning")
        self.assertEqual(records[0]["diagnostic_codes"], ["[VRFC 10-3705]"])
        self.assertEqual(records[0]["location"], {"file": "solution.sv", "line": 33})
        self.assertEqual(observation["stages"][0]["outcome"], "passed")
        self.assertEqual(observation["stages"][1]["outcome"], "failed")
        text = "\n".join(message["content"] for message in bundle.messages)
        self.assertIn("### Vivado elaboration", text)
        self.assertIn("### Vivado synthesis", text)
        self.assertLess(text.index("[Synth 8-524]"), text.index("[VRFC 10-3705]"))

    def test_same_location_messages_and_repeated_codes_remain_distinct(self):
        case = next(case for case in CASES if case["id"] == "prob013_declarations_and_literals")
        records, observation, _ = replay(case["stages"])
        for line in (74, 84, 94, 105, 110, 118, 122):
            at_line = [record for record in records if record["location"]["line"] == line]
            self.assertEqual([record["severity"] for record in at_line], ["warning", "error"])
            self.assertEqual([record["diagnostic_codes"] for record in at_line],
                             [["[VRFC 10-3248]"], ["[VRFC 10-9364]"]])
        truncations = [record for record in records
                       if record["diagnostic_codes"] == ["[VRFC 10-8497]"]]
        self.assertEqual([record["location"]["line"] for record in truncations], [97, 98, 302])
        before = deepcopy(observation)
        observation["vivado_diagnostics"] += deepcopy(records)
        self.assertEqual(len(model_vivado_diagnostics(observation, SOURCE)), 18)
        self.assertEqual(len(before["vivado_diagnostics"]), 18)

    def test_native_quoted_path_line_format_retains_parity_warning_and_error(self):
        case = next(case for case in CASES if case["id"] == "prob086_undefined_parity")
        records, _, _ = replay(case["stages"])
        self.assertEqual([record["location"] for record in records],
                         [{"file": "solution.sv", "line": 20}] * 2)
        self.assertEqual([record["diagnostic_codes"] for record in records],
                         [["[VRFC 10-10098]"], ["[XSIM 43-4286]"]])

    def test_unrecognized_message_uses_original_evidence_without_invented_repair(self):
        # Synthetic future-tool diagnostic, intentionally separate from archived cases.
        line = "ERROR: [Future 99-7] unfamiliar expression 'a[7:0]' [solution.sv:42]"
        records, observation, bundle = replay([
            {"stage": "compile", "passed": False, "lines": [line]}])
        self.assertEqual(records[0]["diagnostic_codes"], ["[Future 99-7]"])
        self.assertEqual(records[0]["message"], line)
        text = "\n".join(message["content"] for message in bundle.messages)
        self.assertIn(native_text(line), text)
        self.assertIn("[Future 99-7]", text)
        self.assertNotIn("Required edit:", text)
        self.assertIsNone(model_vivado_diagnostics(observation, SOURCE)[0]["required_change"])


if __name__ == "__main__":
    unittest.main()
