"""Integration checks for the reusable PowerShell Skill-ablation entry point."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


class SkillAblationScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repository = Path(__file__).resolve().parents[2]
        cls.script = cls.repository / "scripts" / "run_qwen3_skill_ablation.ps1"
        cls.powershell = shutil.which("pwsh") or shutil.which("powershell")
        if cls.powershell is None:
            raise unittest.SkipTest("PowerShell is not installed")

    def run_script(self, *arguments: str, expect_success: bool = True):
        command = [
            self.powershell,
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(self.script),
            *arguments,
        ]
        result = subprocess.run(
            command,
            cwd=self.repository,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if expect_success and result.returncode != 0:
            self.fail(
                f"command failed ({result.returncode}): {' '.join(command)}\n"
                f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
            )
        return result

    @staticmethod
    def official_scoring(suite: str, task_id: str | list[str]) -> dict:
        task_ids = [task_id] if isinstance(task_id, str) else task_id
        return {
            "schema_version": 1,
            "suite": suite,
            "frozen_before_generation": True,
            "score_kind": "official_level_coefficient",
            "level_coefficients": {"L0": 0.0, "L1": 0.2, "L2": 0.7, "L3": 1.0},
            "task_set_score_formula": "sum(scored task coefficients) / scored task count",
            "capability_weight": 30.0,
            "capability_formula": "30 * task_set_score",
            "counted_sample": "pass@1",
            "diagnostic_sample": "pass@5_not_counted",
            "environment_exclusions": [
                "LICENSE_ERROR",
                "PART_NOT_LICENSED",
                "FIXTURE_ERROR",
            ],
            "gain_baseline": "unchanged competition baseline.py; skill-off is not the official baseline",
            "tasks": [{"task_id": item} for item in task_ids],
        }

    @staticmethod
    def write_vivado_evidence(arm: Path, task_id: str, mode: str) -> dict[str, Path]:
        run = arm / task_id / "out" / "runs" / f"run-{mode}"
        attempt = run / "attempts" / "attempt_001"
        verification = attempt / "verification"
        logs = verification / "logs"
        observations = attempt / "observations"
        logs.mkdir(parents=True)
        observations.mkdir()

        stage_specs = (
            ("preflight", "D:/Vivado/2026.1/bin/vivado.bat"),
            ("compile", "D:/Vivado/2026.1/bin/xvlog.bat"),
            ("elaborate", "D:/Vivado/2026.1/bin/xelab.bat"),
            ("synthesize", "D:/Vivado/2026.1/bin/vivado.bat"),
        )
        stages = []
        files = []
        for name, executable in stage_specs:
            log = logs / f"{name}.console.log"
            log.write_text(f"{name} executed by fixture\n", encoding="utf-8")
            files.append(
                {
                    "path": log.relative_to(run).as_posix(),
                    "sha256": hashlib.sha256(log.read_bytes()).hexdigest(),
                }
            )
            stages.append(
                {
                    "name": name,
                    "success": True,
                    "returncode": 0,
                    "timed_out": False,
                    "command": [executable],
                    "log": str(log),
                }
            )
        (verification / "vivado-result.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "success": True,
                    "status": "passed",
                    "vivado_version": "2026.1",
                    "stages": stages,
                    "artifacts": {},
                }
            ),
            encoding="utf-8",
        )
        (verification / "files.json").write_text(json.dumps(files), encoding="utf-8")
        (observations / "vivado.json").write_text(
            json.dumps({"cause": {"owner": "none"}}), encoding="utf-8"
        )
        (run / "result.json").write_text(
            json.dumps(
                {
                    "attempts": [
                        {
                            "number": 1,
                            "directory": "attempts/attempt_001",
                            "candidate_hash": mode * 64,
                            "origin": "initial_generation",
                            "parent_attempt_id": None,
                        }
                    ],
                    "selected_attempt": 1,
                }
            ),
            encoding="utf-8",
        )
        return {"run": run, "verification": verification, "logs": logs}

    def test_lists_and_selects_arbitrary_builtin_task_without_script_edit(self):
        default_listed = self.run_script('-ListTasks')
        default_ids = [
            line.strip() for line in default_listed.stdout.splitlines()
            if line.strip()
        ]
        self.assertEqual(len(default_ids), 30)
        self.assertEqual(default_ids[0], 't01_comb_transform_raw_checksum')
        self.assertEqual(default_ids[-1], 't30_sync_handshake_timeout')

        listed = self.run_script("-ListTasks", "-Suite", "broad-12")
        task_ids = [line.strip() for line in listed.stdout.splitlines() if line.strip()]
        self.assertEqual(len(task_ids), 12)
        self.assertIn("t10_sync_overlapping_1011_detector", task_ids)

        with tempfile.TemporaryDirectory(prefix="fodex-ablation-script-") as temp:
            prepared = Path(temp) / "prepared"
            self.run_script(
                "-PrepareOnly",
                "-Suite",
                "broad-12",
                "-TaskId",
                "t10_sync_overlapping_1011_detector",
                "-MaxOutputTokens",
                "1024",
                "-OutputRoot",
                str(prepared),
            )

            completion = json.loads((prepared / "completion.json").read_text("utf-8"))
            manifest = json.loads((prepared / "frozen-inputs.json").read_text("utf-8"))
            self.assertEqual(completion["status"], "prepared")
            self.assertEqual(
                completion["task_ids"], ["t10_sync_overlapping_1011_detector"]
            )
            self.assertEqual(manifest["file_count"], 3)
            self.assertEqual(
                {entry["path"] for entry in manifest["files"]},
                {
                    "frozen-scoring.json",
                    "tasks/t10_sync_overlapping_1011_detector/interface.txt",
                    "tasks/t10_sync_overlapping_1011_detector/prompt.txt",
                },
            )

            reused = Path(temp) / "reused"
            self.run_script(
                "-PrepareOnly",
                "-InputRoot",
                str(prepared),
                "-OutputRoot",
                str(reused),
            )
            source_prompt = (
                prepared
                / "tasks"
                / "t10_sync_overlapping_1011_detector"
                / "prompt.txt"
            ).read_bytes()
            reused_prompt = (
                reused
                / "tasks"
                / "t10_sync_overlapping_1011_detector"
                / "prompt.txt"
            ).read_bytes()
            reused_scoring = json.loads(
                (reused / "frozen-scoring.json").read_text("utf-8")
            )
            self.assertEqual(reused_prompt, source_prompt)
            self.assertEqual(
                reused_scoring["input_provenance"]["scoring_sha256"],
                hashlib.sha256(
                    (prepared / "frozen-scoring.json").read_bytes()
                ).hexdigest(),
            )

            source_prompt_path = (
                prepared
                / "tasks"
                / "t10_sync_overlapping_1011_detector"
                / "prompt.txt"
            )
            source_prompt_path.write_text("mutated after preparation", encoding="utf-8")
            rejected = self.run_script(
                "-PrepareOnly",
                "-InputRoot",
                str(prepared),
                "-OutputRoot",
                str(Path(temp) / "must-not-exist"),
                expect_success=False,
            )
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("changed after preparation", rejected.stderr)

    def test_execution_modes_are_mutually_exclusive(self):
        result = self.run_script(
            "-PrepareOnly", "-RecoverVivadoOnly", expect_success=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(
            "PrepareOnly, CollectOnly, and RecoverVivadoOnly are mutually exclusive",
            result.stderr,
        )

    def test_external_input_copies_auxiliary_oracle_and_allows_no_interface(self):
        with tempfile.TemporaryDirectory(prefix="fodex-ablation-external-") as temp:
            root = Path(temp)
            input_root = root / "input"
            task_root = input_root / "tasks" / "custom_task"
            task_root.mkdir(parents=True)
            (task_root / "prompt.txt").write_text(
                "Implement a complete synthesizable TopModule.", encoding="utf-8"
            )
            (task_root / "oracle.json").write_text(
                json.dumps({"expected": "independent"}), encoding="utf-8"
            )
            scoring = self.official_scoring("custom-suite", "custom_task")
            (input_root / "frozen-scoring.json").write_text(
                json.dumps(scoring), encoding="utf-8"
            )

            output_root = root / "output"
            self.run_script(
                "-PrepareOnly",
                "-InputRoot",
                str(input_root),
                "-OutputRoot",
                str(output_root),
            )

            self.assertEqual(
                (output_root / "tasks" / "custom_task" / "oracle.json").read_text(
                    "utf-8"
                ),
                json.dumps({"expected": "independent"}),
            )
            manifest = json.loads((output_root / "frozen-inputs.json").read_text("utf-8"))
            paths = {entry["path"] for entry in manifest["files"]}
            self.assertIn("tasks/custom_task/oracle.json", paths)
            self.assertNotIn("tasks/custom_task/interface.txt", paths)

    def test_legacy_local_rubric_input_is_rejected(self):
        with tempfile.TemporaryDirectory(prefix="fodex-ablation-legacy-rubric-") as temp:
            root = Path(temp)
            task = root / "input" / "tasks" / "custom_task"
            task.mkdir(parents=True)
            (task / "prompt.txt").write_text("Implement TopModule.", encoding="utf-8")
            (root / "input" / "frozen-rubric.json").write_text(
                json.dumps({"schema_version": 2, "tasks": [{"task_id": "custom_task"}]}),
                encoding="utf-8",
            )

            result = self.run_script(
                "-PrepareOnly",
                "-InputRoot",
                str(root / "input"),
                "-OutputRoot",
                str(root / "output"),
                expect_success=False,
            )

            self.assertIn("legacy local-rubric packs are not supported", result.stderr)

    def test_execution_requires_a_real_vivado_root_before_model_configuration(self):
        script_text = self.script.read_text(encoding="utf-8")
        self.assertNotIn("unavailable-vivado", script_text)

        with tempfile.TemporaryDirectory(prefix="fodex-ablation-vivado-root-") as temp:
            root = Path(temp)
            result = self.run_script(
                "-Suite",
                "official-30",
                "-UseCurrentModelEnvironment",
                "-VivadoRoot",
                str(root / "missing-vivado"),
                "-OutputRoot",
                str(root / "experiment"),
                expect_success=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn("VivadoRoot directory not found", result.stderr)

    def test_scored_execution_rejects_any_suite_other_than_thirty_tasks(self):
        with tempfile.TemporaryDirectory(prefix='fodex-ablation-count-') as temp:
            result = self.run_script(
                '-Suite', 'broad-12',
                '-UseCurrentModelEnvironment',
                '-OutputRoot', str(Path(temp) / 'experiment'),
                expect_success=False,
            )

            self.assertNotEqual(result.returncode, 0)
            self.assertIn('requires exactly 30 frozen tasks', result.stderr)

    def test_collect_only_rejects_explicitly_invalidated_judge_evidence(self):
        with tempfile.TemporaryDirectory(prefix="fodex-invalidated-judge-") as temp:
            root = Path(temp)
            (root / "judge-invalidated.json").write_text(
                json.dumps({"status": "invalidated", "reason": "fixture coverage defect"}),
                encoding="utf-8")
            result = self.run_script("-CollectOnly", "-OutputRoot", str(root),
                                     expect_success=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Judge evidence has been invalidated.", result.stderr)

    def test_collect_only_refreshes_both_arms_and_comparison(self):
        with tempfile.TemporaryDirectory(prefix="fodex-ablation-collect-") as temp:
            root = Path(temp)
            input_root = root / "input"
            task_ids = [f"custom_task_{index:02d}" for index in range(1, 31)]
            for task_id in task_ids:
                task_root = input_root / "tasks" / task_id
                task_root.mkdir(parents=True)
                (task_root / "prompt.txt").write_text(
                    f"Implement a complete synthesizable TopModule for {task_id}.",
                    encoding="utf-8",
                )
            (input_root / "frozen-scoring.json").write_text(
                json.dumps(self.official_scoring("collect-suite", task_ids)),
                encoding="utf-8",
            )
            experiment = root / "experiment"
            self.run_script(
                "-PrepareOnly",
                "-InputRoot",
                str(input_root),
                "-OutputRoot",
                str(experiment),
            )

            common_contract = {
                "schema_version": 1,
                "tasks": {"set_sha256": "frozen-tasks"},
                "model": {"name": "fixture"},
                "budgets": {},
                "selftest": "off",
                "vivado": {},
                "runtime": {},
            }
            evidence_by_arm = {}
            for arm_name, mode in (("skill-off", "off"), ("skill-on", "on")):
                arm = experiment / arm_name
                summary_tasks = []
                evidence_by_arm[arm_name] = {}
                for task_id in task_ids:
                    work = arm / task_id
                    out = work / "out"
                    out.mkdir(parents=True)
                    (out / "solution.v").write_text(
                        "module TopModule; endmodule\n", "utf-8"
                    )
                    (out / "solve-result.json").write_text(
                        json.dumps({"stop_reason": "completed"}), "utf-8"
                    )
                    (work / "execution.json").write_text(
                        json.dumps(
                            {
                                "runner_exit_code": 0,
                                "timed_out": False,
                                "wall_s": 0.1,
                            }
                        ),
                        "utf-8",
                    )
                    summary_tasks.append(
                        {
                            "task_id": task_id,
                            "task_dir": str(experiment / "tasks" / task_id),
                        }
                    )
                    evidence_by_arm[arm_name][task_id] = self.write_vivado_evidence(
                        arm, task_id, mode
                    )
                contract = {
                    **common_contract,
                    "skill": {"mode": mode, "content_sha256": "same-skill"},
                    "contract_sha256": f"contract-{mode}",
                }
                (arm / "summary.json").write_text(
                    json.dumps(
                        {
                            "output_dir": str(arm),
                            "experiment_contract": contract,
                            "tasks": summary_tasks,
                        }
                    ),
                    "utf-8",
                )
            judge_paths = {}
            for arm_name, mode, initial_level, final_level in (
                ("skill-off", "off", "L1", "L2"),
                ("skill-on", "on", "L2", "L3"),
            ):
                judge_path = root / f"{arm_name}-judge.json"
                judge_path.write_text(
                    json.dumps(
                        {
                            "schema_version": 2,
                            "tasks": [
                                {
                                    "task_id": task_id,
                                    "prompt_sha256": hashlib.sha256(
                                        (
                                            experiment
                                            / "tasks"
                                            / task_id
                                            / "prompt.txt"
                                        ).read_bytes()
                                    ).hexdigest(),
                                    "initial_candidate_sha256": mode * 64,
                                    "final_solution_sha256": hashlib.sha256(
                                        (
                                            experiment
                                            / arm_name
                                            / task_id
                                            / "out"
                                            / "solution.v"
                                        ).read_bytes()
                                    ).hexdigest(),
                                    "initial_level": initial_level,
                                    "final_level": final_level,
                                }
                                for task_id in task_ids
                            ],
                        }
                    ),
                    encoding="utf-8",
                )
                judge_paths[arm_name] = judge_path

            self.run_script(
                "-CollectOnly",
                "-OutputRoot",
                str(experiment),
                "-SkillOffJudgeResults",
                str(judge_paths["skill-off"]),
                "-SkillOnJudgeResults",
                str(judge_paths["skill-on"]),
            )
            comparison = json.loads(
                (experiment / "skill-on" / "skill-comparison.json").read_text("utf-8")
            )
            self.assertEqual(comparison["status"], "comparable")
            self.assertEqual(comparison["change"], "skill_toggle")
            self.assertEqual(
                comparison["metrics"]["final_capability_points"]["delta"], 9.0
            )
            off_summary = json.loads(
                (experiment / "skill-off" / "summary.json").read_text("utf-8")
            )
            on_summary = json.loads(
                (experiment / "skill-on" / "summary.json").read_text("utf-8")
            )
            self.assertEqual(off_summary["totals"]["final_capability_points"], 21.0)
            self.assertEqual(on_summary["totals"]["final_capability_points"], 30.0)
            self.assertNotIn("score_hint", on_summary)
            self.assertEqual(len(off_summary['tasks']), 30)
            self.assertEqual(off_summary['tasks'][0]['final_official_score'], 0.7)
            self.assertEqual(on_summary['tasks'][0]['final_official_score'], 1.0)
            comparison_report = (
                experiment / 'skill-on' / 'skill-comparison.md'
            ).read_text('utf-8')
            self.assertIn('Final capability score (out of 30)', comparison_report)
            self.assertIn('| custom_task_01 | 0.2 (L1) | 0.7 (L2)', comparison_report)
            completion = json.loads(
                (experiment / "completion.json").read_text("utf-8")
            )
            self.assertEqual(completion["status"], "complete")
            self.assertTrue(completion["scoring_complete"])
            for arm_name in ("skill-off", "skill-on"):
                vivado_manifest = json.loads(
                    (experiment / arm_name / "vivado-toolchain-evidence.json").read_text(
                        "utf-8"
                    )
                )
                self.assertTrue(vivado_manifest["all_tasks_executed_vivado"])
                self.assertEqual(len(vivado_manifest["tasks"]), 30)
                self.assertEqual(vivado_manifest["tasks"][0]["task_id"], "custom_task_01")

            (
                evidence_by_arm["skill-on"]["custom_task_01"]["logs"]
                / "compile.console.log"
            ).unlink()
            rejected = self.run_script(
                "-CollectOnly",
                "-OutputRoot",
                str(experiment),
                expect_success=False,
            )
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn("has no archived real Vivado execution", rejected.stderr)


if __name__ == "__main__":
    unittest.main()
