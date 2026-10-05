"""Offline contract tests for scripts/run_bridge_benchmark.py.

No Windows host, Vivado installation, model or bridge is required: the solve
and verify stages are injected as fakes. Real end-to-end runs stay a separate,
explicitly authorised milestone.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from typing import Any

from scripts.run_bridge_benchmark import (
    BenchmarkError, adapt_testbench, aggregate, decide, discover_problems,
    evaluate_problem, fix_forward_references, load_reference, render_markdown,
    run_command, simulate_stats, solve_metrics)


TB_SOURCE = """`timescale 1 ps/1 ps
module stimulus_gen(input clk);
endmodule

module tb();
	typedef struct packed { int errors; int errortime; int errors_zero; int errortime_zero; int clocks; } stats;
	stats stats1;
	initial begin
		$dumpfile("wave.vcd");
		$dumpvars(1, stim1.clk, tb_mismatch);
	end
	assign tb_match = 1'b1;
	final begin
		$display("Mismatches: %1d in %1d samples", stats1.errors, stats1.clocks);
	end
	initial begin #1000000 $display("TIMEOUT"); $finish; end
endmodule
"""


class TemporaryCase(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)


class AdaptTestbenchTests(TemporaryCase):
    def test_verdict_is_derived_without_touching_checkers(self):
        source = self.root / "test.sv"
        source.write_text(TB_SOURCE)
        dest = self.root / "adapted.sv"
        origin = adapt_testbench(source, dest)
        text = dest.read_text()
        self.assertEqual(origin["origin"], "verdict-wrapped")
        self.assertIn("FODEX_TB_PASS", text)
        self.assertIn("FODEX_TB_FAIL", text)
        # original checking statements are preserved verbatim
        self.assertIn("assign tb_match = 1'b1;", text)
        # xsim owns the single allowed VCD; tb dump calls are disabled, not rewritten
        self.assertNotIn("$dumpvars", text)
        self.assertIn("benchmark: VCD capture handled by xsim log_wave", text)
        self.assertNotEqual(origin["sha256_source"], origin["sha256_output"])
        self.assertNotIn("FODEX_TB_PASS", source.read_text())

    def test_upstream_marker_passes_through_unchanged(self):
        source = self.root / "test.sv"
        source.write_text(TB_SOURCE + "// FODEX_TB_PASS\n")
        dest = self.root / "adapted.sv"
        origin = adapt_testbench(source, dest)
        self.assertEqual(origin["origin"], "upstream-marker")
        self.assertEqual(origin["sha256_source"], origin["sha256_output"])

    def test_rejects_unsafe_shapes(self):
        wrong_tail = self.root / "wrong.sv"
        wrong_tail.write_text("module tb(); endmodule\nmodule extra; endmodule\n")
        with self.assertRaises(BenchmarkError):
            adapt_testbench(wrong_tail, self.root / "out1.sv")
        no_counters = self.root / "plain.sv"
        no_counters.write_text("module tb();\nendmodule\n")
        with self.assertRaises(BenchmarkError):
            adapt_testbench(no_counters, self.root / "out2.sv")

    def test_forward_reference_is_reordered_without_losing_lines(self):
        source = TB_SOURCE.replace(
            "\tassign tb_match = 1'b1;",
            "\tassign tb_match = 1'b1;\n\tinitial begin\n\t\t$dumpvars(1, tb_mismatch);\n"
            "\tend\n\n\twire tb_match;\t// Verification\n"
            "\twire tb_mismatch = ~tb_match;\n")
        fixed, applied = fix_forward_references(source)
        self.assertTrue(applied)
        self.assertLess(fixed.find("wire tb_mismatch = ~tb_match;"),
                        fixed.find("$dumpvars(1, tb_mismatch)"))
        self.assertEqual(sorted(source.splitlines()), sorted(fixed.splitlines()))
        clean, untouched = fix_forward_references(TB_SOURCE)
        self.assertFalse(untouched)
        self.assertEqual(clean, TB_SOURCE)


class DatasetTests(TemporaryCase):
    def test_pairs_triples_and_reference_stays_judge_side(self):
        dataset = self.root / "ds"
        dataset.mkdir()
        (dataset / "Prob1_alpha_prompt.txt").write_text("prompt A")
        (dataset / "Prob1_alpha_test.sv").write_text(TB_SOURCE)
        (dataset / "Prob1_alpha_ref.sv").write_text("module RefModule(); endmodule\n")
        (dataset / "Prob2_broken_prompt.txt").write_text("no testbench exists")
        problems = discover_problems(dataset, None, None)
        self.assertEqual([p["name"] for p in problems], ["Prob1_alpha"])
        self.assertTrue(problems[0]["reference"].name.endswith("_ref.sv"))
        with self.assertRaises(SystemExit):
            discover_problems(dataset, r"^NoMatch$", None)


class ReferenceTests(TemporaryCase):
    def test_loads_only_a_pure_refmodule(self):
        good = self.root / "ref.sv"
        good.write_text("module RefModule (input a, output b);\nendmodule\n")
        meta = load_reference(good, self.root / "staged.sv")
        self.assertEqual(meta["origin"], "dataset-refmodule")
        bad = self.root / "bad.sv"
        bad.write_text("module RefModule; endmodule\nmodule TopModule; endmodule\n")
        with self.assertRaises(BenchmarkError):
            load_reference(bad, self.root / "staged2.sv")


class ProcessTests(TemporaryCase):
    @unittest.skipUnless(os.name == "posix", "Shell/process-group execution is a POSIX contract")
    def test_timeout_escalates_and_reaps_the_child(self):
        outcome = run_command(["sleep", "30"], log_path=self.root / "log.txt", timeout=1.0)
        self.assertTrue(outcome["timed_out"])
        self.assertIsNotNone(outcome["exit_code"])

    def test_normal_exit_is_recorded(self):
        outcome = run_command([sys.executable, "-c", "pass"], log_path=self.root / "log.txt", timeout=5)
        self.assertEqual((outcome["exit_code"], outcome["timed_out"]), (0, False))


class AccountingTests(TemporaryCase):
    def test_solve_metrics_rounds_and_unknown_tokens(self):
        solve_dir = self.root / "solve"
        solve_dir.mkdir()
        events = [
            {"tool": "llm", "event": "result", "round": 1, "tokens_in": 10, "tokens_out": 20},
            {"tool": "llm", "event": "result", "round": 2, "tokens_in": None, "tokens_out": None},
        ]
        (solve_dir / "trace.jsonl").write_text("\n".join(json.dumps(e) for e in events))
        (solve_dir / "solve-result.json").write_text(json.dumps(
            {"stop_reason": "checks_passed", "verification": "dut_checks_passed_function_unverified"}))
        metrics = solve_metrics(solve_dir)
        self.assertEqual(metrics["generation_rounds"], 2)
        self.assertEqual(metrics["repair_rounds"], 1)
        self.assertFalse(metrics["tokens_known"])
        self.assertEqual(metrics["solve_result"]["stop_reason"], "checks_passed")

    def test_simulate_stats_reads_original_counters(self):
        log = self.root / "stage-3.log"
        log.write_text("Mismatches: 0 in 27 samples\nFODEX_TB_PASS\n")
        stats = simulate_stats([str(log)])
        self.assertEqual((stats["mismatches"], stats["samples"], stats["pass_marker"]),
                         (0, 27, True))
        timeout_log = self.root / "stage-4.log"
        timeout_log.write_text("TIMEOUT\nMismatches: 3 in 9 samples\n")
        late = simulate_stats([str(log), str(timeout_log)])
        self.assertTrue(late["pass_marker"])

    def test_decide_matrix_is_conservative(self):
        passed = {"solve_result": {"stop_reason": "checks_passed"}}
        report = {"status": None, "stages": [{"name": "preflight", "success": True}],
                  "success": True, "current_stage": "synthesize"}
        good = {"pass_marker": True, "mismatches": 0, "samples": 5}
        self.assertEqual(decide(passed, {"timed_out": False}, True, report, good)[0], "PASS")
        self.assertEqual(decide(passed, {"timed_out": True}, True, report, good)[0], "SOLVE_TIMEOUT")
        self.assertEqual(decide(passed, {"timed_out": False}, False, report, good)[0], "NO_SOLUTION")
        stop_failed = {"solve_result": {"stop_reason": "round_limit"}}
        self.assertEqual(decide(stop_failed, {"timed_out": False}, True, report, good)[0],
                         "COMPILE_NOT_PASSED")
        broken = {"status": "unavailable", "stages": [], "error": "transport failed"}
        self.assertEqual(decide(passed, {"timed_out": False}, True, broken, {})[0],
                         "FULL_UNAVAILABLE")
        mismatch = {"pass_marker": False, "fail_marker": True, "mismatches": 4}
        report_fail = dict(report, success=False)
        self.assertEqual(decide(passed, {"timed_out": False}, True, report_fail, mismatch)[0],
                         "SIM_MISMATCH")
        watchdog = {"pass_marker": False, "simulation_timeout": True}
        self.assertEqual(decide(passed, {"timed_out": False}, True, report_fail, watchdog)[0],
                         "SIM_TIMEOUT")


class FakePipeline(TemporaryCase):
    def _dataset(self):
        dataset = self.root / "ds"
        dataset.mkdir()
        (dataset / "ProbT_task_prompt.txt").write_text("implement TopModule")
        (dataset / "ProbT_task_test.sv").write_text(TB_SOURCE)
        (dataset / "ProbT_task_ref.sv").write_text("module RefModule; endmodule  # SECRET golden\n")
        return discover_problems(dataset, "ProbT", None)[0]

    def _report(self, *, success=True):
        bundle = self.root / "bundle"
        bundle.mkdir(exist_ok=True)
        log = bundle / "stage-3.log"
        log.write_text("Mismatches: 0 in 27 samples\nFODEX_TB_PASS\n"
                       if success else "Mismatches: 2 in 27 samples\nFODEX_TB_FAIL\n")
        stages = [{"name": name, "success": True, "log": str(log), "timed_out": False}
                  for name in ("preflight", "compile", "elaborate", "simulate")]
        if success:
            stages.append({"name": "synthesize", "success": True, "log": str(log),
                           "timed_out": False})
        else:
            stages.append({"name": "synthesize", "success": False, "log": str(log),
                           "timed_out": False})
        return {"success": success, "status": None, "stages": stages, "workdir": str(bundle),
                "current_stage": "done", "vivado_version": "2026.1", "artifacts": {}}

    def _solve(self, stop="checks_passed", nonempty=True):
        def fake(task_dir, out_dir, log_path, timeout):
            solution = out_dir / "solution.v"
            solution.write_text("module TopModule; endmodule\n" if nonempty else "")
            (out_dir / "solve-result.json").write_text(json.dumps({"stop_reason": stop}))
            events = [{"tool": "llm", "event": "result", "round": 1,
                       "tokens_in": 7, "tokens_out": 11}]
            (out_dir / "trace.jsonl").write_text("\n".join(json.dumps(e) for e in events))
            return {"exit_code": 0, "timed_out": False, "wall_s": 2.5}
        return fake


class EvaluateTests(FakePipeline):
    def test_full_success_flow_archives_evidence(self):
        run_root = self.root / "run"
        run_root.mkdir()
        calls = {}

        def fake_verify(rtl, testbenches, **kwargs):
            calls["rtl"], calls["tbs"] = rtl, testbenches
            self.assertEqual(kwargs["part"], "xczu3eg-sbva484-1-e")
            self.assertEqual(len(testbenches), 2)
            return self._report()

        record = evaluate_problem(self._dataset(), run_root, top="TopModule", tb_top="tb",
                                  part="xczu3eg-sbva484-1-e", solve_timeout=10,
                                  stage_timeout=10, total_timeout=20,
                                  solve=self._solve(), verify=fake_verify)
        self.assertEqual(record["status"], "PASS")
        task_root = run_root / "ProbT_task"
        self.assertEqual([p.name for p in (task_root / "task").iterdir()], ["prompt.txt"])
        self.assertNotIn("SECRET", (task_root / "task/prompt.txt").read_text())
        solver_side = "\n".join(p.read_text(encoding="utf-8", errors="replace")
                                for p in list((task_root / "task").rglob("*"))
                                + list((task_root / "solve").rglob("*")) if p.is_file())
        self.assertNotIn("SECRET golden", solver_side, "reference leaked to the solver")
        self.assertIn("SECRET golden", (task_root / "testbench/refmodule.sv").read_text())
        self.assertTrue((task_root / "testbench/testbench.sv").read_text().find("FODEX_TB_PASS") >= 0)
        self.assertTrue((task_root / "vivado/stage-3.log").is_file())
        self.assertTrue((task_root / "benchmark-result.json").is_file())
        self.assertEqual(record["stages"]["simulate"], "passed")
        self.assertEqual(record["simulation"]["mismatches"], 0)
        self.assertEqual(record["solve"]["tokens_in"], 7)

    def test_simulation_mismatch_is_not_pass(self):
        run_root = self.root / "run2"
        run_root.mkdir()
        record = evaluate_problem(self._dataset(), run_root, top="TopModule", tb_top="tb",
                                  part="xczu3eg-sbva484-1-e", solve_timeout=10,
                                  stage_timeout=10, total_timeout=20,
                                  solve=self._solve(),
                                  verify=lambda *a, **k: self._report(success=False))
        self.assertEqual(record["status"], "SIM_MISMATCH")

    def test_full_flow_skipped_until_candidate_passes(self):
        run_root = self.root / "run3"
        run_root.mkdir()
        called = []
        record = evaluate_problem(self._dataset(), run_root, top="TopModule", tb_top="tb",
                                  part="x", solve_timeout=10, stage_timeout=10, total_timeout=20,
                                  solve=self._solve(stop="round_limit"),
                                  verify=lambda *a, **k: called.append(1) or {})
        self.assertEqual(record["status"], "COMPILE_NOT_PASSED")
        self.assertEqual(called, [])

    def test_verify_exception_becomes_full_unavailable(self):
        run_root = self.root / "run4"
        run_root.mkdir()

        def boom(*args, **kwargs):
            raise RuntimeError("bridge exploded")

        record = evaluate_problem(self._dataset(), run_root, top="TopModule", tb_top="tb",
                                  part="x", solve_timeout=10, stage_timeout=10, total_timeout=20,
                                  solve=self._solve(), verify=boom)
        self.assertEqual(record["status"], "FULL_UNAVAILABLE")
        self.assertEqual(record["full_error"], "RuntimeError")

    def test_existing_task_directory_is_never_reused(self):
        run_root = self.root / "run5"
        run_root.mkdir()
        kwargs: dict[str, Any] = dict(top="t", tb_top="tb", part="p", solve_timeout=5, stage_timeout=5,
                      total_timeout=5, solve=self._solve(),
                      verify=lambda *a, **k: self._report())
        evaluate_problem(self._dataset(), run_root, **kwargs)
        with self.assertRaises(FileExistsError):
            evaluate_problem(self._dataset(), run_root, **kwargs)


class ReportingTests(FakePipeline):
    def test_markdown_and_aggregate_stay_honest(self):
        records = [
            {"task_id": "a", "status": "PASS", "wall_s": 3.0,
             "solve": {"tokens_known": True, "tokens_in": 7, "tokens_out": 11,
                       "repair_rounds": 1, "solve_result": {"stop_reason": "checks_passed"}},
             "stages": {"preflight": "passed", "compile": "passed", "elaborate": "passed",
                        "simulate": "passed", "synthesize": "passed"},
             "simulation": {"mismatches": 0, "samples": 27}, "reason": "ok"},
            {"task_id": "b", "status": "SIM_MISMATCH", "wall_s": 4.0,
             "solve": {"tokens_known": False, "tokens_in": 0, "tokens_out": 0,
                       "repair_rounds": 0, "solve_result": {"stop_reason": "checks_passed"}},
             "reason": "mismatch"},
        ]
        meta = {"generated_at": "x", "dataset_dir": "d", "filter": "f", "run_id": "r",
                "output_dir": str(self.root),
                "part": "xczu3eg-sbva484-1-e", "model": "m", "backend": "windows"}
        summary = aggregate(records, meta)
        self.assertIsNone(summary["totals"]["tokens_in"], "unknown usage must stay null")
        self.assertEqual(summary["totals"]["pass"], 1)
        text = render_markdown(summary)
        self.assertIn("a", text)
        self.assertIn("SIM_MISMATCH", text)
        self.assertIn("不是官方判分", text)


if __name__ == "__main__":
    unittest.main()
