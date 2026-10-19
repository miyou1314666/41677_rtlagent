"""Opt-in real Vivado controls for local judge stimulus coverage, with no API use."""

import json
import os
from pathlib import Path
import tempfile
import unittest

from agent.tools.vivado.flow import run_flow
from agent.tools.rtl import (check_arithmetic_right_shift_signedness,
                             check_handshake_timeout_progress,
                             check_same_edge_next_shadow, check_saturating_add_width)
from scripts.ablation_judge import gold_source, level_from_report, render_testbench
from scripts.incident_memory import remember_failure
from scripts.official30_reference_pack import REFERENCES


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/ablation_judge_vivado"
XOR_INTERFACE = ("module TopModule(input logic [7:0] a, input logic [7:0] b, "
                 "output logic [7:0] y);")
BCD_INTERFACE = ("module TopModule(input logic [7:0] bcd, input logic enable, "
                 "output logic [7:0] next_bcd, output logic carry);")
SHIFT_INTERFACE = ("module TopModule(input logic [15:0] data, input logic [3:0] amount, "
                   "input logic right, input logic arithmetic_mode, output logic [15:0] y);")
SHIFT_PROMPT = ("Shift right logically with zero fill in logical mode, or shift right "
                "arithmetically by treating data as signed two's complement in arithmetic mode.")
ACC_INTERFACE = ("module TopModule(input logic clk, input logic rst, input logic en, "
                 "input logic subtract, input logic [7:0] operand, output logic [7:0] acc, "
                 "output logic sat_pulse);")
SAMPLE_INTERFACE = ("module TopModule(input logic clk, input logic rst, input logic clear, "
                    "input logic valid, input logic [7:0] data, output logic have_value, "
                    "output logic [7:0] minimum, output logic [7:0] maximum);")
SAMPLE_PROMPT = ("Use rising-edge updates. The first valid sample initializes both "
                 "minimum and maximum and sets have_value. Invalid edges hold all outputs. "
                 "Reset and clear clear all three outputs; comparisons are unsigned.")
TIMEOUT_INTERFACE = ("module TopModule(input logic clk, input logic rst, input logic start, "
                     "input logic ack, input logic [7:0] timeout_limit, output logic busy, "
                     "output logic done_pulse, output logic success, output logic [7:0] elapsed);")
TIMEOUT_PROMPT = ("Without ack, timeout_limit zero completes on the first busy edge. "
                  "A nonzero next elapsed value is compared to timeout_limit. "
                  "Retain elapsed and success after completion until next start or reset.")


@unittest.skipUnless(os.environ.get("FODEX_TEST_VIVADO_ROOT"),
                     "Set FODEX_TEST_VIVADO_ROOT to run real judge controls")
class JudgeStimulusVivadoTests(unittest.TestCase):
    def execute(self, interface, reference, candidate, *, expected_failure,
                task_id="stimulus_control"):
        base = Path(os.environ.get("FODEX_TEST_ARTIFACT_ROOT", tempfile.gettempdir())).resolve()
        self.assertFalse(base.is_relative_to(ROOT))
        base.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="judge-stimulus-v2-", dir=base))
        rtl = work / "dut.sv"
        bench = work / "judge_tb.sv"
        rtl.write_text(candidate, encoding="utf-8")
        bench.write_text(render_testbench(task_id, interface, reference,
                                         cycles=32), encoding="utf-8")
        result = run_flow(
            rtl=[rtl], testbench=[bench], top="TopModule", tb_top="FodexJudgeTb",
            part=os.environ.get("FODEX_TEST_VIVADO_PART", "xczu3eg-sbva484-1-e"),
            vivado_root=os.environ["FODEX_TEST_VIVADO_ROOT"],
            timeout=int(os.environ.get("FODEX_TEST_VIVADO_TIMEOUT", "180")),
            required_version="2026.1", pass_marker="FODEX_TB_PASS", scratch=work / "eda")
        result["test_context"] = {"test_id": self.id(),
                                  "intentional_fault_injection": expected_failure}
        remember_failure(result)
        print(f"\n{self.id()}: {result['result_file']}", flush=True)
        return result

    def confirm_rejected_mutant(self, result, expected_checks):
        self.assertEqual(level_from_report(result), ("L1", None))
        self.assertEqual(result["current_stage"], "simulate")
        self.assertNotIn("synthesize", [item["name"] for item in result["stages"]])
        log = (Path(result["workdir"]) / "simulate.console.log").read_text(encoding="utf-8")
        self.assertIn(f"Checks: {expected_checks}", log)
        self.assertIn("FODEX_CHECK", log)
        self.assertNotIn("FODEX_TB_PASS", log)
        incident_path = Path(result["error_memory"]["incident"])
        incident = json.loads(incident_path.read_text(encoding="utf-8"))
        incident["resolution_status"] = "expected_fault_injection"
        incident["classification_evidence"] = (
            f"{self.id()} verified real compile/elaboration followed by required simulation rejection: "
            + result["result_file"])
        incident_path.write_text(json.dumps(incident, indent=2), encoding="utf-8")

    def test_independent_random_ports_reject_constant_xor_mutant(self):
        result = self.execute(
            XOR_INTERFACE, (FIXTURES / "xor_reference.sv").read_text(encoding="utf-8"),
            (FIXTURES / "xor_constant_mutant.sv").read_text(encoding="utf-8"),
            expected_failure=True)
        self.confirm_rejected_mutant(result, 34)

    def test_all_bcd_inputs_reject_binary_increment_mutant(self):
        result = self.execute(
            BCD_INTERFACE, REFERENCES["t15_comb_bcd_increment"].strip() + "\n",
            (FIXTURES / "bcd_binary_mutant.sv").read_text(encoding="utf-8"),
            expected_failure=True)
        self.confirm_rejected_mutant(result, 546)

    def test_correct_xor_completes_real_simulation_and_synthesis(self):
        reference = (FIXTURES / "xor_reference.sv").read_text(encoding="utf-8")
        result = self.execute(XOR_INTERFACE, reference, gold_source(reference),
                              expected_failure=False)
        self.assertTrue(result["success"], result.get("error"))
        self.assertEqual(level_from_report(result), ("L3", None))
        self.assertEqual([item["name"] for item in result["stages"]],
                         ["preflight", "compile", "elaborate", "simulate", "synthesize"])

    def test_copy_cast_shift_passes_static_gate_and_real_frozen_reference(self):
        candidate = (FIXTURES / "dual_mode_shift_alias.sv").read_text(encoding="utf-8")
        self.assertEqual(check_arithmetic_right_shift_signedness(
            candidate, SHIFT_PROMPT, "TopModule", ["arithmetic_signedness"]).status, "passed")
        result = self.execute(
            SHIFT_INTERFACE, REFERENCES["t27_comb_barrel_shifter"].strip() + "\n",
            candidate, expected_failure=False)
        self.assertTrue(result["success"], result.get("error"))
        self.assertEqual(level_from_report(result), ("L3", None))
        self.assertEqual([item["name"] for item in result["stages"]],
                         ["preflight", "compile", "elaborate", "simulate", "synthesize"])

    def test_copy_cast_does_not_allow_logical_operator_in_arithmetic_mode(self):
        candidate = (FIXTURES / "dual_mode_shift_alias.sv").read_text(encoding="utf-8")
        self.assertEqual(candidate.count("$signed(signed_data) >>> amount"), 1)
        candidate = candidate.replace("$signed(signed_data) >>> amount",
                                      "$signed(signed_data) >> amount", 1)
        self.assertEqual(check_arithmetic_right_shift_signedness(
            candidate, SHIFT_PROMPT, "TopModule", ["arithmetic_signedness"]).status, "failed")
        result = self.execute(
            SHIFT_INTERFACE, REFERENCES["t27_comb_barrel_shifter"].strip() + "\n",
            candidate, expected_failure=True)
        self.confirm_rejected_mutant(result, 34)

    def test_parenthesized_signed_cast_keeps_real_arithmetic_shift_behavior(self):
        candidate = (FIXTURES / "dual_mode_shift_alias.sv").read_text(encoding="utf-8")
        candidate = candidate.replace("$signed(signed_data)", "($signed(data))")
        self.assertEqual(check_arithmetic_right_shift_signedness(
            candidate, SHIFT_PROMPT, "TopModule", ["arithmetic_signedness"]).status, "passed")
        result = self.execute(
            SHIFT_INTERFACE, REFERENCES["t27_comb_barrel_shifter"].strip() + "\n",
            candidate, expected_failure=False)
        self.assertTrue(result["success"], result.get("error"))
        self.assertEqual(level_from_report(result), ("L3", None))

    def test_unsigned_recast_is_not_just_grouping_of_a_signed_operand(self):
        candidate = (FIXTURES / "dual_mode_shift_alias.sv").read_text(encoding="utf-8")
        candidate = candidate.replace("$signed(signed_data)", "($unsigned($signed(data)))")
        self.assertEqual(check_arithmetic_right_shift_signedness(
            candidate, SHIFT_PROMPT, "TopModule", ["arithmetic_signedness"]).status, "failed")
        result = self.execute(
            SHIFT_INTERFACE, REFERENCES["t27_comb_barrel_shifter"].strip() + "\n",
            candidate, expected_failure=True)
        self.confirm_rejected_mutant(result, 34)

    def test_widened_accumulator_keeps_original_numeric_saturation_limit(self):
        candidate = (FIXTURES / "accumulator_widened_limit_mutant.sv").read_text(encoding="utf-8")
        self.assertEqual(candidate.count("9'h1FF"), 1)
        candidate = candidate.replace("9'h1FF", "9'h0FF", 1)
        self.assertEqual(check_saturating_add_width(
            candidate, "TopModule", ["saturating_arithmetic"]).status, "passed")
        result = self.execute(
            ACC_INTERFACE, REFERENCES["t04_sync_high_saturating_accumulator"].strip() + "\n",
            candidate, expected_failure=False, task_id="t04_sync_high_saturating_accumulator")
        self.assertTrue(result["success"], result.get("error"))
        self.assertEqual(level_from_report(result), ("L3", None))

    def test_widened_temporary_maximum_mutant_is_rejected_by_static_and_simulation(self):
        candidate = (FIXTURES / "accumulator_widened_limit_mutant.sv").read_text(encoding="utf-8")
        result = check_saturating_add_width(candidate, "TopModule", ["saturating_arithmetic"])
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.evidence["diagnostic_code"], "FODEX-STATIC-ARITH-LIMIT-001")
        result = self.execute(
            ACC_INTERFACE, REFERENCES["t04_sync_high_saturating_accumulator"].strip() + "\n",
            candidate, expected_failure=True, task_id="t04_sync_high_saturating_accumulator")
        self.confirm_rejected_mutant(result, 34)

    def test_sampled_publication_shadow_mutant_fails_static_and_real_simulation(self):
        candidate = (FIXTURES / "sampled_extrema_shadow_mutant.sv").read_text(encoding="utf-8")
        check = check_same_edge_next_shadow(candidate, SAMPLE_PROMPT, "TopModule", ["sequential"])
        self.assertIsNotNone(check)
        self.assertEqual(check.status, "failed")
        self.assertEqual(check.evidence["diagnostic_code"], "FODEX-STATIC-NBA-NEXT-SHADOW-001")
        result = self.execute(
            SAMPLE_INTERFACE, REFERENCES["t24_sync_minmax_tracker"].strip() + "\n",
            candidate, expected_failure=True)
        self.confirm_rejected_mutant(result, 34)

    def test_correct_first_sample_owner_completes_real_simulation_and_synthesis(self):
        reference = REFERENCES["t24_sync_minmax_tracker"].strip() + "\n"
        candidate = gold_source(reference)
        self.assertEqual(check_same_edge_next_shadow(
            candidate, SAMPLE_PROMPT, "TopModule", ["sequential"]).status, "passed")
        result = self.execute(SAMPLE_INTERFACE, reference, candidate, expected_failure=False)
        self.assertTrue(result["success"], result.get("error"))
        self.assertEqual(level_from_report(result), ("L3", None))

    def test_live_zero_limit_clear_mutant_is_rejected_by_static_and_simulation(self):
        candidate = (FIXTURES / "timeout_zero_elapsed_clear_mutant.sv").read_text(encoding="utf-8")
        check = check_handshake_timeout_progress(candidate, TIMEOUT_PROMPT, "TopModule")
        self.assertEqual(check.status, "failed")
        self.assertEqual(check.evidence["diagnostic_code"],
                         "FODEX-STATIC-TIMEOUT-ZERO-ELAPSED-HOLD-001")
        result = self.execute(
            TIMEOUT_INTERFACE, REFERENCES["t30_sync_handshake_timeout"].strip() + "\n",
            candidate, expected_failure=True, task_id="t30_sync_handshake_timeout")
        self.confirm_rejected_mutant(result, 34)

    def test_zero_limit_hold_keeps_progress_and_completes_real_full_flow(self):
        reference = REFERENCES["t30_sync_handshake_timeout"].strip() + "\n"
        candidate = gold_source(reference)
        self.assertEqual(check_handshake_timeout_progress(
            candidate, TIMEOUT_PROMPT, "TopModule").status, "passed")
        result = self.execute(TIMEOUT_INTERFACE, reference, candidate,
                              expected_failure=False, task_id="t30_sync_handshake_timeout")
        self.assertTrue(result["success"], result.get("error"))
        self.assertEqual(level_from_report(result), ("L3", None))
