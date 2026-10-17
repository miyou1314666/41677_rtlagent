"""Unit checks for official-formula local ablation judging."""

import hashlib
import json
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts.ablation_judge import (
    gold_source,
    find_candidate_report,
    find_validated_fixture,
    level_from_report,
    load_grading_manifest,
    judge_experiment,
    merge_grading_manifest,
    parse_ports,
    render_testbench,
)


class AblationJudgeTests(unittest.TestCase):
    def _prepared_pack(self, root, count=3):
        task_ids = [f"t{index:02d}" for index in range(count)]
        files = []
        for task_id in task_ids:
            task = root / "tasks" / task_id
            task.mkdir(parents=True)
            prompt = task / "prompt.txt"
            prompt.write_text(f"Requirements for {task_id}", encoding="utf-8")
            (task / "interface.txt").write_text(
                "module TopModule(input logic a, output logic y);", encoding="utf-8")
            files.append({"path": f"tasks/{task_id}/prompt.txt",
                          "sha256": hashlib.sha256(prompt.read_bytes()).hexdigest()})
        (root / "frozen-inputs.json").write_text(json.dumps({
            "task_ids": task_ids, "files": files}), encoding="utf-8")
        (root / "frozen-scoring.json").write_text(json.dumps({
            "tasks": [{"task_id": task_id} for task_id in task_ids]}), encoding="utf-8")
        rows = [{"task_id": task_id, "prompt_sha256": file["sha256"],
                 "initial_candidate_sha256": None, "initial_candidate_ref": None,
                 "final_solution_sha256": None, "final_solution_ref": None}
                for task_id, file in zip(task_ids, files)]
        return task_ids, rows

    def _diagnostic_overlay(self, root, rows):
        path = root / "diagnostic-manifest.json"
        path.write_text(json.dumps({"tasks": rows}), encoding="utf-8")
        return path

    def test_prepared_diagnostic_uses_frozen_hashes_without_writing_a_fake_full_arm(self):
        with tempfile.TemporaryDirectory(prefix="fodex-prepared-judge-") as temp:
            root = Path(temp)
            task_ids, rows = self._prepared_pack(root)
            overlay = self._diagnostic_overlay(root, [rows[1]])
            manifest = load_grading_manifest(
                experiment_root=root, arm_name="skill-on", frozen_task_ids=task_ids,
                overlay_paths=(overlay,), selected=re.compile("^t01$"))
            self.assertEqual([row["task_id"] for row in manifest["tasks"]], task_ids)
            self.assertEqual(manifest["tasks"][1], rows[1])
            self.assertNotIn("final_solution_sha256", manifest["tasks"][0])
            self.assertFalse((root / "skill-on" / "grading-manifest.json").exists())

    def test_complete_arm_manifest_still_supports_unfiltered_overlay_judging(self):
        with tempfile.TemporaryDirectory(prefix="fodex-complete-judge-") as temp:
            root = Path(temp)
            task_ids, rows = self._prepared_pack(root)
            arm = root / "skill-on"
            arm.mkdir()
            base = {"schema_version": 2, "task_set_sha256": "retained", "tasks": rows}
            (arm / "grading-manifest.json").write_text(json.dumps(base), encoding="utf-8")
            replacement = {**rows[1], "diagnostic_origin": "later retained batch"}
            overlay = self._diagnostic_overlay(root, [replacement])
            (root / "frozen-inputs.json").unlink()  # Existing full-arm contract is unchanged.
            manifest = load_grading_manifest(
                experiment_root=root, arm_name="skill-on", frozen_task_ids=task_ids,
                overlay_paths=(overlay,), selected=None)
            self.assertEqual(manifest["task_set_sha256"], "retained")
            self.assertEqual(manifest["tasks"], [rows[0], replacement, rows[2]])

    def test_prepared_diagnostic_rejects_missing_selected_rows_and_incomplete_evidence(self):
        cases = (
            ("uncovered_task", "^t0[12]$", "candidate record"),
            ("missing_field", "^t01$", "candidate record"),
            ("missing_hash", "^t01$", "incomplete final_solution"),
            ("missing_source", "^t01$", "missing final_solution source"),
            ("changed_prompt", "^t01$", "prompt hash mismatch"),
        )
        for case, selector, message in cases:
            with self.subTest(case=case), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                task_ids, rows = self._prepared_pack(root)
                row = rows[1]
                if case == "missing_field":
                    del row["final_solution_sha256"]
                elif case == "missing_hash":
                    row["final_solution_ref"] = str(root / "candidate.sv")
                elif case == "missing_source":
                    row.update(final_solution_sha256="a" * 64,
                               final_solution_ref=str(root / "missing.sv"))
                elif case == "changed_prompt":
                    row["prompt_sha256"] = "b" * 64
                overlay = self._diagnostic_overlay(root, [row])
                with self.assertRaisesRegex(ValueError, message):
                    load_grading_manifest(
                        experiment_root=root, arm_name="skill-on", frozen_task_ids=task_ids,
                        overlay_paths=(overlay,), selected=re.compile(selector))

    def test_prepared_pack_cannot_supply_full_comparison_or_unbound_diagnostics(self):
        with tempfile.TemporaryDirectory(prefix="fodex-prepared-judge-") as temp:
            root = Path(temp)
            task_ids, rows = self._prepared_pack(root)
            overlay = self._diagnostic_overlay(root, rows)
            for selected, overlays in ((None, (overlay,)), (re.compile("t"), ())):
                with self.subTest(selected=selected, overlays=overlays):
                    with self.assertRaisesRegex(ValueError, "no complete grading manifest"):
                        load_grading_manifest(
                            experiment_root=root, arm_name="skill-on", frozen_task_ids=task_ids,
                            overlay_paths=overlays, selected=selected)
            snapshot = json.loads((root / "frozen-inputs.json").read_text("utf-8"))
            snapshot["task_ids"].reverse()
            (root / "frozen-inputs.json").write_text(json.dumps(snapshot), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "frozen task order"):
                load_grading_manifest(
                    experiment_root=root, arm_name="skill-on", frozen_task_ids=task_ids,
                    overlay_paths=(overlay,), selected=re.compile("t"))

    def test_prepared_diagnostic_requires_unique_frozen_prompt_hashes(self):
        for corrupt in ("missing", "duplicate", "invalid"):
            with self.subTest(corrupt=corrupt), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                task_ids, rows = self._prepared_pack(root)
                overlay = self._diagnostic_overlay(root, [rows[1]])
                snapshot_path = root / "frozen-inputs.json"
                snapshot = json.loads(snapshot_path.read_text("utf-8"))
                if corrupt == "missing":
                    snapshot["files"].pop()
                elif corrupt == "duplicate":
                    snapshot["files"].append(snapshot["files"][0])
                else:
                    snapshot["files"][0]["sha256"] = "not-a-hash"
                snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "frozen prompt hash"):
                    load_grading_manifest(
                        experiment_root=root, arm_name="skill-on", frozen_task_ids=task_ids,
                        overlay_paths=(overlay,), selected=re.compile("^t01$"))

    def test_prepared_diagnostic_judges_only_explicit_subset_and_never_a_total(self):
        with tempfile.TemporaryDirectory(prefix="fodex-prepared-judge-") as temp:
            root = Path(temp)
            task_ids, rows = self._prepared_pack(root, count=30)
            overlay = self._diagnostic_overlay(root, [rows[1]])
            cache = {task_id: (root / "judge_tb.sv", "reference-hash", "tb-hash")
                     for task_id in task_ids}
            with patch("scripts.ablation_judge.load_validated_fixtures", return_value=cache), \
                    patch("scripts.ablation_judge.run_flow") as flow:
                results = judge_experiment(
                    experiment_root=root, fixtures_root=root, vivado_root=root,
                    part="part", required_version="2026.1", timeout=1,
                    output_root=root / "judge", arms=("skill-on",),
                    manifest_overlays={"skill-on": (overlay,)}, task_filter="^t01$")
            flow.assert_not_called()  # Explicitly empty candidate; never start a live dependency.
            result = json.loads(results["skill-on"].read_text("utf-8"))
            self.assertEqual(result["status"], "partial")
            self.assertTrue(result["diagnostic_subset"])
            self.assertEqual(result["selected_task_count"], 1)
            self.assertEqual([row["task_id"] for row in result["tasks"]], ["t01"])
            self.assertEqual(result["tasks"][0]["final_level"], "L0")
            self.assertNotIn("task_set_score", result)

    def test_random_stream_is_seeded_once_not_for_every_input_assignment(self):
        # Use explicit directions, as required by the maintained fixture parser.
        interface = ("module TopModule(input logic [7:0] a, "
                     "input logic [7:0] b, output logic [7:0] y);")
        rendered = render_testbench("xor", interface, "", cycles=32)
        self.assertEqual(rendered.count("$urandom(seed)"), 1)
        loop = rendered.split("for (i = 0; i < 32;", 1)[1]
        self.assertIn("a = $urandom(); b = $urandom();", loop)
        self.assertNotIn("$urandom(seed)", loop)
        self.assertIn("FODEX_LOCAL_JUDGE_STIMULUS_V2", rendered)

    def test_bcd_exhausts_all_512_values_and_both_enable_states(self):
        interface = ("module TopModule(input logic [7:0] bcd, input logic enable, "
                     "output logic [7:0] next_bcd, output logic carry);")
        rendered = render_testbench("bcd", interface, "", cycles=32)
        self.assertIn("for (i = 0; i < 512; i = i + 1)", rendered)
        self.assertIn("{bcd, enable} = i;", rendered)
        self.assertIn("for (i = 0; i < 32; i = i + 1)", rendered)
        self.assertIn("Checks: %0d", rendered)
        vectors = {(i >> 1, i & 1) for i in range(512)}
        self.assertEqual(vectors, {(bcd, enable) for bcd in range(256) for enable in (0, 1)})

    def test_exhaustive_budget_does_not_explode_for_wide_or_symbolic_inputs(self):
        for width in ("[31:0]", "[W-1:0]"):
            with self.subTest(width=width):
                rendered = render_testbench(
                    "wide", f"module TopModule(input logic {width} data, output logic y);", "")
                self.assertNotIn("Exhaust every small input vector", rendered)
                self.assertIn("data = $urandom();", rendered)

    def test_partial_manifest_overlay_preserves_frozen_order_and_prompt_hash(self):
        base = {"tasks": [
            {"task_id": "t01", "prompt_sha256": "p1", "final_solution_ref": "old1"},
            {"task_id": "t02", "prompt_sha256": "p2", "final_solution_ref": "old2"},
        ]}
        with tempfile.TemporaryDirectory(prefix="fodex-judge-overlay-") as temp:
            overlay = Path(temp) / "overlay.json"
            overlay.write_text(json.dumps({"tasks": [
                {"task_id": "t02", "prompt_sha256": "p2",
                 "final_solution_ref": "new2"},
            ]}), encoding="utf-8")

            merged = merge_grading_manifest(base, (overlay,))

            self.assertEqual([row["task_id"] for row in merged["tasks"]],
                             ["t01", "t02"])
            self.assertEqual(merged["tasks"][0]["final_solution_ref"], "old1")
            self.assertEqual(merged["tasks"][1]["final_solution_ref"], "new2")

            overlay.write_text(json.dumps({"tasks": [
                {"task_id": "t02", "prompt_sha256": "changed"},
            ]}), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "prompt hash mismatch"):
                merge_grading_manifest(base, (overlay,))

    def test_level_progression_uses_sequential_official_stages(self):
        def report(*passed):
            names = ("preflight", "compile", "elaborate", "simulate", "synthesize")
            return {"stages": [
                {"name": name, "success": name in passed,
                 "returncode": 0 if name in passed else 1,
                 "marker_found": name != "simulate" or name in passed}
                for name in names if name in passed or name == next(
                    (item for item in names if item not in passed), "")
            ]}

        self.assertEqual(level_from_report(report("preflight")), ("L0", None))
        self.assertEqual(level_from_report(report(
            "preflight", "compile", "elaborate")), ("L1", None))
        self.assertEqual(level_from_report(report(
            "preflight", "compile", "elaborate", "simulate")), ("L2", None))
        self.assertEqual(level_from_report(report(
            "preflight", "compile", "elaborate", "simulate", "synthesize")),
            ("L3", None))
        interrupted = report("preflight", "compile", "elaborate", "simulate")
        interrupted["status"] = "running"
        self.assertEqual(level_from_report(interrupted), (None, None))

    def test_environment_failures_are_excluded_instead_of_scored(self):
        with tempfile.TemporaryDirectory(prefix="fodex-judge-env-") as temp:
            log = Path(temp) / "stage.log"
            base = {"name": "preflight", "success": True, "returncode": 0}
            log.write_text("ERROR: license checkout failed\n", encoding="utf-8")
            report = {"stages": [base, {
                "name": "compile", "success": False, "returncode": 1,
                "log": str(log)}]}
            self.assertEqual(level_from_report(report), (None, "LICENSE_ERROR"))

            log.write_text(
                "ERROR: device part is not installed\n", encoding="utf-8")
            self.assertEqual(
                level_from_report(report), (None, "PART_NOT_LICENSED"))

            self.assertEqual(level_from_report({"stages": [
                base,
                {"name": "compile", "success": True, "returncode": 0},
                {"name": "elaborate", "success": True, "returncode": 0},
                {"name": "simulate", "success": False, "returncode": 0,
                 "marker_found": False},
            ]}), (None, "FIXTURE_ERROR"))

            log.write_text(
                "FODEX_CHECK cycle=2 dut=1 ref=0\nMismatches: 1\n"
                "Fatal: differential mismatch\n", encoding="utf-8")
            self.assertEqual(level_from_report({"stages": [
                base,
                {"name": "compile", "success": True, "returncode": 0},
                {"name": "elaborate", "success": True, "returncode": 0},
                {"name": "simulate", "success": False, "returncode": 0,
                 "marker_found": False, "log": str(log)},
            ]}), ("L1", None))

    def test_rendered_bench_compares_every_output_and_never_reads_candidate(self):
        interface = """module TopModule(
            input logic clk,
            input logic rst,
            input logic signed [7:0] data,
            output logic [7:0] q,
            output logic valid
        );"""
        ports = parse_ports(interface)
        self.assertEqual([item["name"] for item in ports],
                         ["clk", "rst", "data", "q", "valid"])
        source = "module ReferenceModule(input logic clk, input logic rst, input logic signed [7:0] data, output logic [7:0] q, output logic valid); always_ff @(posedge clk) if (rst) begin q <= 0; valid <= 0; end else begin q <= data; valid <= 1; end endmodule"

        rendered = render_testbench("custom", interface, source, cycles=4)

        self.assertIn("TopModule dut", rendered)
        self.assertIn("ReferenceModule reference_model", rendered)
        self.assertIn("{dut_q, dut_valid} !== {ref_q, ref_valid}", rendered)
        self.assertIn("FODEX_TB_PASS", rendered)

    def test_async_reset_is_checked_between_clock_edges(self):
        interface = (
            "module TopModule(input logic clk, input logic rst_n, "
            "input logic load, input logic en, input logic [7:0] load_value, "
            "output logic [7:0] count, output logic done_pulse);")
        reference = (
            "module ReferenceModule(input logic clk, input logic rst_n, "
            "input logic load, input logic en, input logic [7:0] load_value, "
            "output logic [7:0] count, output logic done_pulse); "
            "always_ff @(posedge clk or negedge rst_n) "
            "if (!rst_n) begin count <= 0; done_pulse <= 0; end "
            "else if (load) count <= load_value; endmodule")

        rendered = render_testbench(
            "t05_async_low_reloadable_downcounter", interface, reference, cycles=2)

        self.assertIn(
            "@(negedge clk); rst_n = 1'b1; #1; check_outputs();", rendered)
        self.assertIn(
            "else rst_n = 1'b1;\n        #1; check_outputs();", rendered)

    def test_retained_fixture_evidence_is_matched_to_actual_file_bytes(self):
        with tempfile.TemporaryDirectory(prefix="fodex-judge-cache-") as temp:
            root = Path(temp)
            task_id = "t01_crlf_fixture"
            task = root / "tasks" / task_id
            fixture = root / "references" / task_id
            generated = root / "output" / "fixtures" / task_id
            evidence = root / "output" / "fixture-validation" / task_id / "run"
            for directory in (task, fixture, generated, evidence):
                directory.mkdir(parents=True)
            interface = "module TopModule(input logic a, output logic y);"
            reference = (
                "module ReferenceModule(input logic a, output logic y);\n"
                "always_comb y = a;\nendmodule\n")
            (task / "interface.txt").write_text(interface, encoding="utf-8")
            (fixture / "reference.sv").write_text(reference, encoding="utf-8")
            bench = render_testbench(task_id, interface, reference)
            gold = gold_source(reference)
            bench_path = generated / "judge_tb.sv"
            gold_path = generated / "gold.sv"
            bench_path.write_bytes(bench.replace("\n", "\r\n").encode("utf-8"))
            gold_path.write_bytes(gold.replace("\n", "\r\n").encode("utf-8"))
            stages = [
                {"name": name, "success": True, "returncode": 0,
                 "marker_found": True}
                for name in ("preflight", "compile", "elaborate", "simulate",
                             "synthesize")
            ]
            report = {
                "vivado_version": "2026.1",
                "part": "part",
                "inputs": [
                    {"role": "rtl", "sha256": hashlib.sha256(
                        gold_path.read_bytes()).hexdigest()},
                    {"role": "tb", "sha256": hashlib.sha256(
                        bench_path.read_bytes()).hexdigest()},
                ],
                "stages": stages,
            }
            (evidence / "result.json").write_text(
                json.dumps(report), encoding="utf-8")

            self.assertEqual(bench_path.read_text(encoding="utf-8"), bench)
            self.assertEqual(gold_path.read_text(encoding="utf-8"), gold)
            self.assertEqual(level_from_report(report), ("L3", None))
            loaded = json.loads((evidence / "result.json").read_text("utf-8"))
            input_hashes = {item["role"]: item["sha256"]
                            for item in loaded["inputs"]}
            self.assertEqual(input_hashes["rtl"], hashlib.sha256(
                gold_path.read_bytes()).hexdigest())
            self.assertEqual(input_hashes["tb"], hashlib.sha256(
                bench_path.read_bytes()).hexdigest())
            self.assertEqual(loaded["vivado_version"], "2026.1")
            self.assertEqual(loaded["part"], "part")
            self.assertEqual(level_from_report(loaded), ("L3", None))
            self.assertEqual(len(list((root / "output" / "fixture-validation"
                                       / task_id).rglob("result.json"))), 1)

            retained = find_validated_fixture(
                task_root=root / "tasks", fixtures_root=root / "references",
                output_root=root / "output", task_id=task_id,
                required_version="2026.1", part="part")

            self.assertIsNotNone(retained)
            self.assertEqual(retained[0], bench_path)
            self.assertEqual(retained[2], hashlib.sha256(
                bench_path.read_bytes()).hexdigest())

    def test_candidate_result_resume_requires_exact_candidate_and_bench_hashes(self):
        with tempfile.TemporaryDirectory(prefix="fodex-judge-result-") as temp:
            root = Path(temp)
            candidate = root / "candidate.sv"
            bench = root / "judge_tb.sv"
            scratch = root / "scratch" / "run"
            scratch.mkdir(parents=True)
            candidate.write_text("module TopModule; endmodule\n", encoding="utf-8")
            bench.write_text("module FodexJudgeTb; endmodule\n", encoding="utf-8")
            stages = [
                {"name": name, "success": True, "returncode": 0,
                 "marker_found": True}
                for name in ("preflight", "compile", "elaborate", "simulate",
                             "synthesize")
            ]
            report = {
                "vivado_version": "2026.1", "part": "part", "stages": stages,
                "inputs": [
                    {"role": "rtl", "sha256": hashlib.sha256(
                        candidate.read_bytes()).hexdigest()},
                    {"role": "tb", "sha256": hashlib.sha256(
                        bench.read_bytes()).hexdigest()},
                ],
            }
            (scratch / "result.json").write_text(
                json.dumps(report), encoding="utf-8")

            retained = find_candidate_report(
                scratch=root / "scratch", candidate=candidate, testbench=bench,
                required_version="2026.1", part="part")
            self.assertIsNotNone(retained)
            self.assertEqual(retained["result_file"], str(scratch / "result.json"))

            report["status"] = "failed"
            report["stages"] = stages[:3]
            (scratch / "result.json").write_text(
                json.dumps(report), encoding="utf-8")
            self.assertIsNotNone(find_candidate_report(
                scratch=root / "scratch", candidate=candidate, testbench=bench,
                required_version="2026.1", part="part"))
            self.assertIsNone(find_candidate_report(
                scratch=root / "scratch", candidate=candidate, testbench=bench,
                required_version="2026.1", part="part", reuse_non_l3=False))

            report["stages"] = stages
            report["status"] = "running"
            (scratch / "result.json").write_text(
                json.dumps(report), encoding="utf-8")
            self.assertIsNone(find_candidate_report(
                scratch=root / "scratch", candidate=candidate, testbench=bench,
                required_version="2026.1", part="part"))
            report["status"] = "failed"
            (scratch / "result.json").write_text(
                json.dumps(report), encoding="utf-8")
            candidate.write_text("module TopModule; wire changed; endmodule\n",
                                 encoding="utf-8")
            self.assertIsNone(find_candidate_report(
                scratch=root / "scratch", candidate=candidate, testbench=bench,
                required_version="2026.1", part="part"))


if __name__ == "__main__":
    unittest.main()
