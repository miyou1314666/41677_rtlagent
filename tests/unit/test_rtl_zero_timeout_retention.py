"""Public progress retention at a live zero-limit timeout; no real tools."""

from pathlib import Path
import re
import unittest

from agent.tools.rtl import check_handshake_timeout_progress

FIXTURE = (Path(__file__).resolve().parents[2] / "tests/fixtures/ablation_judge_vivado/"
           "timeout_zero_elapsed_clear_mutant.sv")
PROMPT = ("Without ack, timeout_limit zero completes as failure on the first busy edge. "
          "For a nonzero limit, the next elapsed value would equal timeout_limit. "
          "Retain elapsed and success after completion until the next start or reset.")
ZERO_TAIL = "                    elapsed <= 8'b0;\n                end else begin"


class ZeroTimeoutRetentionTests(unittest.TestCase):
    def setUp(self):
        self.bad = FIXTURE.read_text(encoding="utf-8")
        self.assertEqual(self.bad.count(ZERO_TAIL), 1)

    def check(self, source, prompt=PROMPT):
        return check_handshake_timeout_progress(source, prompt, "TopModule")

    def test_zero_limit_completion_does_not_clear_progress(self):
        result = self.check(self.bad)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-ZERO-ELAPSED-HOLD-001")
        self.assertIn("Nonzero busy/completion edges", result.summary)
        self.assertIn("live timeout_limit", result.summary)

    def test_implicit_and_explicit_holds_keep_reset_and_start_clears(self):
        for replacement in ("                end else begin",
                            "                    elapsed <= elapsed;\n                end else begin"):
            with self.subTest(replacement=replacement):
                source = self.bad.replace(ZERO_TAIL, replacement)
                self.assertEqual(source.count("elapsed <= 8'b0;"), 2)
                self.assertEqual(self.check(source).status, "passed")

    def test_zero_spellings_are_recognized(self):
        for zero in ("0", "'0", "8'h00", "8'd0"):
            with self.subTest(zero=zero):
                source = self.bad.replace("timeout_limit == 8'b0", "timeout_limit == " + zero)
                source = source.replace(ZERO_TAIL,
                    "                    elapsed <= " + zero + ";\n                end else begin")
                self.assertEqual(self.check(source).status, "failed")

    def test_direct_state_aliases(self):
        header, body = self.bad.split(");", 1)
        for public, internal in (("busy", "active_state"), ("elapsed", "elapsed_state")):
            body = re.sub(r"\b" + public + r"\b", internal, body)
        source = (header + ");\nlogic active_state; logic [7:0] elapsed_state;\n"
                  "assign busy=active_state; assign elapsed=elapsed_state;" + body)
        self.assertEqual(self.check(source).status, "failed")

    def test_without_retention_or_with_explicit_clear_contract_defers(self):
        for prompt in (PROMPT.replace("Retain elapsed and success after completion", "Observe elapsed"),
                       PROMPT + " On zero-limit failure, clear elapsed."):
            with self.subTest(prompt=prompt):
                self.assertEqual(self.check(self.bad, prompt).status, "passed")

    def test_conditional_write_and_other_module_do_not_prove_hazard(self):
        guarded = self.bad.replace(ZERO_TAIL,
            "                    if (elapsed == 0) elapsed <= 8'b0;\n                end else begin")
        self.assertEqual(self.check(guarded).status, "passed")
        good = self.bad.replace(ZERO_TAIL, "                end else begin")
        self.assertEqual(self.check(good + self.bad.replace("TopModule", "Helper")).status, "passed")

    def test_later_override_preserves_the_existing_independent_rejection(self):
        source = self.bad.replace("    end\n\nendmodule",
                                  "        elapsed <= elapsed;\n    end\n\nendmodule")
        self.assertNotEqual(source, self.bad)
        result = self.check(source)
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-NEXT-ELAPSED-001")
