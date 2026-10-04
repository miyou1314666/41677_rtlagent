"""Meaningful provenance checks for task archives, without running Vivado."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from agent.run.artifacts import RunArtifacts


class RunArtifactsTests(unittest.TestCase):
    def test_verified_candidate_and_testbench_origin_reach_final(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            tb = root / "tb_design.sv"
            model_tb = root / "tb_extra.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            tb.write_text("module tb_design; endmodule\n", encoding="utf-8")
            model_tb.write_text("module tb_extra; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "task_1", {"problem": "Example requirement"})
            attempt = archive.add_attempt(rtl=[rtl], testbench=[tb, model_tb],
                                          testbench_origin=["provided", "model"],
                                          generation={"model_name": "example", "model_version": "1",
                                                      "parameters": {"temperature": 0}, "prompt": "Generate RTL"})
            evidence = root / "evidence"
            evidence.mkdir()
            log = evidence / "compile.log"
            log.write_text("pass\n", encoding="utf-8")
            wave = evidence / "simulation.wdb"
            wave.write_bytes(b"waveform")
            vcd = evidence / "simulation.vcd"
            vcd.write_text("$timescale 1 ns $end\n", encoding="utf-8")
            inputs = [{"role": role, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                      for role, path in (("rtl", rtl), ("tb", tb), ("tb", model_tb))]
            archive.add_vivado_result(attempt, {"success": True, "inputs": inputs,
                                               "stages": [{"name": "compile", "log": str(log)}],
                                               "artifacts": {"simulation.wdb": str(wave),
                                                             "simulation.vcd": str(vcd)},
                                               "workdir": str(evidence)})
            archive.select_final(attempt, acceptance_note="Requirement reviewed against the supplied testbench")
            selected = json.loads((archive.path / "final" / "selection.json").read_text(encoding="utf-8"))
            self.assertEqual(selected["attempt"], 1)
            self.assertEqual([item["origin"] for item in selected["files"] if item["role"] == "tb"],
                             ["provided", "model"])
            self.assertTrue((archive.path / "attempts" / "attempt_001" / "verification" / "sim" / "simulation.wdb").is_file())
            self.assertEqual((archive.path / "attempts" / "attempt_001" / "verification" / "sim" / "simulation.vcd").read_bytes(),
                             vcd.read_bytes())
            self.assertEqual((archive.path / "final" / "rtl" / "0_design.sv").read_bytes(), rtl.read_bytes())

    def test_wrong_source_hash_cannot_be_linked_to_candidate(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "task_2", {"problem": "Another requirement"})
            attempt = archive.add_attempt(rtl=[rtl])
            with self.assertRaisesRegex(ValueError, "do not match"):
                archive.add_vivado_result(attempt, {"success": True, "inputs": [{"role": "rtl", "sha256": "wrong"}]})
            self.assertFalse((archive.path / "final").exists())

    def test_source_order_is_part_of_candidate_identity(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first.sv"
            second = root / "second.sv"
            first.write_text("package first_pkg; endpackage\n", encoding="utf-8")
            second.write_text("module second; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "ordered", {"problem": "Ordered sources"})
            attempt = archive.add_attempt(rtl=[first, second])
            reversed_inputs = [
                {"role": "rtl", "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
                for path in (second, first)
            ]
            with self.assertRaisesRegex(ValueError, "do not match"):
                archive.add_vivado_result(attempt, {"success": True, "inputs": reversed_inputs})

    def test_changed_archive_snapshot_cannot_be_selected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.v"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "tampered", {"problem": "Preserve checked source"})
            attempt = archive.add_attempt(rtl=[rtl])
            archive.add_vivado_result(attempt, {"success": True,
                                               "inputs": [{"role": "rtl", "sha256": hashlib.sha256(rtl.read_bytes()).hexdigest()}]})
            snapshot = archive.path / "attempts/attempt_001/inputs/rtl/0_design.v"
            snapshot.write_text("module changed; endmodule\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changed after its hash"):
                archive.select_final(attempt, acceptance_note="Requirements reviewed")
            self.assertFalse((archive.path / "final").exists())

    def test_failed_attempt_cannot_be_selected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "task_3", {"problem": "A requirement"})
            attempt = archive.add_attempt(rtl=[rtl])
            archive.add_vivado_result(attempt, {"success": False, "inputs": [{"role": "rtl", "sha256": hashlib.sha256(rtl.read_bytes()).hexdigest()}]})
            with self.assertRaisesRegex(ValueError, "successful matching"):
                archive.select_final(attempt, acceptance_note="Not actually verified")
            self.assertFalse((archive.path / "final").exists())

    def test_unverified_selection_requires_policy_and_intact_static_observation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "unverified", {"problem": "A requirement"})
            attempt = archive.add_attempt(rtl=[rtl])
            candidate_hash = archive.summary["attempts"][0]["candidate_hash"]
            observation = {"attempt_id": "attempt_001",
                           "candidate_hash": "sha256:" + candidate_hash,
                           "status": "passed"}
            archive.add_static_observation(attempt, observation)
            with self.assertRaisesRegex(ValueError, "explicit policy"):
                archive.select_unverified(attempt, acceptance_note="scope recorded")
            archive.validate_stage_evidence(attempt)
            archive.select_unverified(attempt, acceptance_note="scope recorded",
                                      allow_unverified=True)
            selected = json.loads((archive.path / "final/selection.json").read_text())
            self.assertEqual(selected["verification_status"], "unverified")

    def test_changed_structured_observation_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "observation", {"problem": "A requirement"})
            attempt = archive.add_attempt(rtl=[rtl])
            candidate_hash = archive.summary["attempts"][0]["candidate_hash"]
            archive.add_static_observation(attempt, {
                "attempt_id": "attempt_001", "candidate_hash": "sha256:" + candidate_hash,
                "status": "passed",
            })
            path = archive.path / "attempts/attempt_001/observations/static.json"
            path.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "changed after its hash"):
                archive.validate_stage_evidence(attempt)

    def test_testbench_can_be_frozen_once_after_static_and_before_verification(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            tb = root / "tb_design.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            tb.write_text("module tb_design; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "late_testbench", {"problem": "A requirement"})
            attempt = archive.add_attempt(rtl=[rtl])
            candidate_hash = archive.summary["attempts"][0]["candidate_hash"]
            archive.add_static_observation(attempt, {
                "attempt_id": "attempt_001", "candidate_hash": "sha256:" + candidate_hash,
                "status": "passed",
            })

            archive.add_testbench_inputs(attempt, [tb], testbench_origin="model")

            record = archive.summary["attempts"][0]
            self.assertEqual(record["candidate_hash"], candidate_hash)
            self.assertEqual([item["role"] for item in record["inputs"]], ["rtl", "tb"])
            self.assertEqual(record["inputs"][1]["origin"], "model")
            archive.validate_stage_evidence(attempt)
            handoff = json.loads((archive.path /
                                  "attempts/attempt_001/candidate-attempt.json").read_text())
            self.assertEqual(handoff["sources"], record["inputs"])
            with self.assertRaisesRegex(ValueError, "already has frozen"):
                archive.add_testbench_inputs(attempt, [tb], testbench_origin="model")

    def test_testbench_cannot_be_frozen_without_passing_static_observation(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            tb = root / "tb_design.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            tb.write_text("module tb_design; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "early_testbench", {"problem": "A requirement"})
            attempt = archive.add_attempt(rtl=[rtl])

            with self.assertRaisesRegex(ValueError, "static_observation"):
                archive.add_testbench_inputs(attempt, [tb], testbench_origin="model")

    def test_changed_verification_evidence_cannot_be_selected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            log = root / "compile.log"
            log.write_text("original pass evidence\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "evidence", {"problem": "Preserve evidence"})
            attempt = archive.add_attempt(rtl=[rtl])
            archive.add_vivado_result(attempt, {
                "success": True,
                "inputs": [{"role": "rtl", "sha256": hashlib.sha256(rtl.read_bytes()).hexdigest()}],
                "stages": [{"name": "compile", "log": str(log)}],
            })
            archived_log = (archive.path /
                            "attempts/attempt_001/verification/logs/compile.console.log")
            archived_log.write_text("changed evidence\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "evidence changed"):
                archive.select_final(attempt, acceptance_note="Requirements reviewed")
            self.assertFalse((archive.path / "final").exists())

    def test_repair_attempt_preserves_failure_after_reopening_archive(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.v"
            rtl.write_text("module design; invalid endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "repair_task", {"problem": "Original requirement"})
            first = archive.add_attempt(rtl=[rtl], generation={
                "model_name": "local-model", "model_version": "v1", "parameters": {"temperature": 0},
                "prompt_ref": "prompts/design.txt"})
            failed_log = root / "compile.log"
            failed_log.write_text("ERROR: syntax\n", encoding="utf-8")
            archive.add_vivado_result(first, {"success": False,
                                              "inputs": [{"role": "rtl", "sha256": hashlib.sha256(rtl.read_bytes()).hexdigest()}],
                                              "stages": [{"name": "compile", "log": str(failed_log)}]})

            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            reopened = RunArtifacts.open(root / "runs", "repair_task")
            second = reopened.add_attempt(rtl=[rtl], generation={
                "model_name": "local-model", "model_version": "v1", "parameters": {"temperature": 0},
                "prompt_ref": "prompts/repair.txt"})
            reopened.add_vivado_result(second, {"success": True,
                                               "inputs": [{"role": "rtl", "sha256": hashlib.sha256(rtl.read_bytes()).hexdigest()}]})
            reopened.select_final(second, acceptance_note="Reviewed against the original requirement")

            self.assertEqual(reopened.summary["selected_attempt"], 2)
            self.assertEqual((reopened.path / "attempts/attempt_001/inputs/rtl/0_design.v").read_text(encoding="utf-8"),
                             "module design; invalid endmodule\n")
            self.assertIn("ERROR: syntax", (reopened.path / "attempts/attempt_001/verification/logs/compile.console.log")
                          .read_text(encoding="utf-8"))
            generation = json.loads((reopened.path / "attempts/attempt_002/generation.json")
                                    .read_text(encoding="utf-8"))
            self.assertEqual(generation["candidate_number"], 2)
            self.assertEqual(generation["prompt_ref"], "prompts/repair.txt")


if __name__ == "__main__":
    unittest.main()
