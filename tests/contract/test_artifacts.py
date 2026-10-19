"""Meaningful provenance checks for task archives, without running Vivado."""

import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from agent.run.artifacts import RunArtifacts


class RunArtifactsTests(unittest.TestCase):
    def _publication_archive(self, root):
        first, design = root / "first.sv", root / "design.sv"
        first.write_text("package first_pkg; endpackage\n", encoding="utf-8")
        archive = RunArtifacts(root / "runs", "publication", {"problem": "Preserve candidates"})
        numbers = []
        for version in range(2):
            design.write_text(f"module design; wire candidate_{version}; endmodule\n", encoding="utf-8")
            number = archive.add_attempt(rtl=[first, design])
            attempt = archive.summary["attempts"][number - 1]
            archive.add_static_observation(number, {
                "attempt_id": attempt["attempt_id"],
                "candidate_hash": "sha256:" + attempt["candidate_hash"], "status": "passed"})
            archive.add_vivado_result(number, {
                "success": True,
                "inputs": [{"role": item["role"], "sha256": item["sha256"]}
                           for item in attempt["inputs"]],
                "stages": [], "artifacts": {}})
            numbers.append(number)
        return archive, numbers

    def _select_publication(self, archive, number, *, verified, resume=False):
        if verified:
            archive.select_final(number, acceptance_note="Recorded verified scope", resume=resume)
        else:
            archive.select_unverified(number, acceptance_note="Recorded unverified scope",
                                      allow_unverified=True, best_effort=True, resume=resume)

    def test_publication_without_resume_still_rejects_repeated_selection(self):
        for verified in (False, True):
            with self.subTest(verified=verified), tempfile.TemporaryDirectory() as directory:
                archive, (number, _) = self._publication_archive(Path(directory))
                self._select_publication(archive, number, verified=verified)
                record = (archive.path / "final/selection.json").read_bytes()
                with self.assertRaisesRegex(ValueError, "already been selected"):
                    self._select_publication(archive, number, verified=verified)
                self.assertEqual((archive.path / "final/selection.json").read_bytes(), record)

    def test_interrupted_export_resumes_same_candidate_from_intact_snapshot(self):
        copy = shutil.copy2
        for verified in (False, True):
            with self.subTest(verified=verified), tempfile.TemporaryDirectory() as directory:
                archive, (number, _) = self._publication_archive(Path(directory))
                copies = 0

                def interrupt_second_copy(source, destination):
                    nonlocal copies
                    copies += 1
                    if copies == 2:
                        Path(destination).write_bytes(b"incomplete copy")
                        raise KeyboardInterrupt("interrupted export")
                    return copy(source, destination)

                with patch("agent.run.artifacts.shutil.copy2", side_effect=interrupt_second_copy):
                    with self.assertRaisesRegex(KeyboardInterrupt, "interrupted export"):
                        self._select_publication(archive, number, verified=verified)
                self.assertEqual(archive.summary["selected_attempt"], number)
                self.assertFalse((archive.path / "final/selection.json").exists())
                self.assertEqual((archive.path / "final/rtl/1_design.sv").read_bytes(), b"incomplete copy")

                self._select_publication(archive, number, verified=verified, resume=True)

                record = archive.validate_final_selection(number, verified=verified)
                self.assertEqual(record["attempt"], number)
                for item in archive.summary["attempts"][number - 1]["inputs"]:
                    exported = archive.path / "final/rtl" / Path(item["path"]).name
                    self.assertEqual(exported.read_bytes(), (archive.path / item["path"]).read_bytes())
                persisted = json.loads((archive.path / "result.json").read_text(encoding="utf-8"))
                self.assertEqual(persisted["selected_attempt"], number)

    def test_resume_cannot_switch_candidate_or_verification_mode(self):
        for verified in (False, True):
            for completed in (False, True):
                with self.subTest(verified=verified, completed=completed), \
                        tempfile.TemporaryDirectory() as directory:
                    archive, (number, other) = self._publication_archive(Path(directory))
                    if completed:
                        self._select_publication(archive, number, verified=verified)
                    else:
                        with patch("agent.run.artifacts.shutil.copy2", side_effect=KeyboardInterrupt()):
                            with self.assertRaises(KeyboardInterrupt):
                                self._select_publication(archive, number, verified=verified)
                    with self.assertRaisesRegex(ValueError, "already been selected"):
                        self._select_publication(archive, other, verified=verified, resume=True)
                    with self.assertRaisesRegex(ValueError, "different verification mode"):
                        self._select_publication(archive, number, verified=not verified, resume=True)
                    self.assertEqual(archive.summary["selected_attempt"], number)

    def test_completed_export_resume_preserves_record_without_recopied_files(self):
        for verified in (False, True):
            with self.subTest(verified=verified), tempfile.TemporaryDirectory() as directory:
                archive, (number, _) = self._publication_archive(Path(directory))
                self._select_publication(archive, number, verified=verified)
                original = (archive.path / "final/selection.json").read_bytes()
                with patch("agent.run.artifacts.shutil.copy2") as copy:
                    self._select_publication(archive, number, verified=verified, resume=True)
                copy.assert_not_called()
                self.assertEqual((archive.path / "final/selection.json").read_bytes(), original)
                archive.record_selection({"schema_version": 1, "status": "published"})
                with self.assertRaisesRegex(ValueError, "publication record already exists"):
                    self._select_publication(archive, number, verified=verified, resume=True)

    def test_tampered_final_files_or_selection_record_cannot_be_resumed(self):
        for verified in (False, True):
            for target in ("rtl", "manifest", "attempt", "verification_mode", "evidence"):
                with self.subTest(verified=verified, target=target), \
                        tempfile.TemporaryDirectory() as directory:
                    archive, (number, other) = self._publication_archive(Path(directory))
                    self._select_publication(archive, number, verified=verified)
                    path = archive.path / "final/selection.json"
                    record = json.loads(path.read_text(encoding="utf-8"))
                    if target == "rtl":
                        (archive.path / record["files"][0]["path"]).write_bytes(b"changed final source")
                    else:
                        if target == "manifest":
                            record["files"][0]["sha256"] = "0" * 64
                        elif target == "attempt":
                            record["attempt"] = other
                        elif target == "verification_mode":
                            if verified:
                                record["verification_status"] = "unverified"
                            else:
                                del record["verification_status"]
                        elif verified:
                            record["vivado_result_sha256"] = "0" * 64
                        else:
                            record["verification_outcome"] = "passed"
                        path.write_text(json.dumps(record), encoding="utf-8")
                    with self.assertRaises(ValueError):
                        self._select_publication(archive, number, verified=verified, resume=True)

    def test_compile_diagnostics_bind_rtl_without_claiming_to_check_frozen_testbench(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl, tb = root / "dut.sv", root / "tb.sv"
            rtl.write_text("module dut(input bit a); endmodule", encoding="utf-8")
            tb.write_text("module tb; endmodule", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "diagnostic", {"problem": "Check interface"})
            attempt = archive.add_attempt(rtl=[rtl], testbench=[tb])
            report = {"status": "unknown", "success": False,
                      "verification_scope": "compile_elaborate",
                      "inputs": [{"role": "rtl", "sha256": hashlib.sha256(rtl.read_bytes()).hexdigest()}],
                      "stages": [], "artifacts": {}}
            with self.assertRaisesRegex(ValueError, "do not match"):
                archive.add_vivado_result(attempt, report)
            with self.assertRaisesRegex(ValueError, "do not match"):
                archive.add_vivado_result(attempt, {**report, "inputs": [
                    {"role": "rtl", "sha256": "0" * 64}]}, diagnostic_only=True)
            with self.assertRaisesRegex(ValueError, "compile/elaborate-only"):
                archive.add_vivado_result(attempt, {**report, "success": True}, diagnostic_only=True)
            archive.add_vivado_result(attempt, report, diagnostic_only=True)
            with self.assertRaisesRegex(ValueError, "successful matching"):
                archive.select_final(attempt, acceptance_note="Compilation alone is insufficient")
            self.assertFalse((archive.path / "final").exists())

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

    def test_best_effort_requires_explicit_policy_and_preserves_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "fallback", {"problem": "requirement"})
            number = archive.add_attempt(rtl=[rtl])
            identity = {"attempt_id": "attempt_001", "candidate_hash": "sha256:" +
                        archive.summary["attempts"][0]["candidate_hash"]}
            archive.add_static_observation(number, {**identity, "status": "failed"})
            with self.assertRaisesRegex(ValueError, "explicit policy"):
                archive.select_unverified(number, acceptance_note="fallback", best_effort=True)
            with self.assertRaisesRegex(ValueError, "passing static"):
                archive.select_unverified(number, acceptance_note="fallback", allow_unverified=True)
            archive.select_unverified(number, acceptance_note="fallback", allow_unverified=True,
                                      best_effort=True)
            record = json.loads((archive.path / "final/selection.json").read_text())
            self.assertEqual(record["static_status"], "failed")
            self.assertEqual(record["verification_status"], "unverified")

    def test_best_effort_cannot_bypass_snapshot_or_observation_integrity(self):
        for target in ("source", "observation"):
            with self.subTest(target=target), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                rtl = root / "design.sv"
                rtl.write_text("module design; endmodule\n", encoding="utf-8")
                archive = RunArtifacts(root / "runs", "tamper", {"problem": "requirement"})
                number = archive.add_attempt(rtl=[rtl])
                record = archive.summary["attempts"][0]
                archive.add_static_observation(number, {
                    "attempt_id": record["attempt_id"], "candidate_hash": "sha256:" + record["candidate_hash"],
                    "status": "failed"})
                path = (archive.attempt_path(number) if target == "source" else
                        archive.path / record["static_observation"]["path"])
                path.write_text("changed", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "changed after its hash"):
                    archive.select_unverified(number, acceptance_note="fallback", allow_unverified=True,
                                              best_effort=True)
                self.assertFalse((archive.path / "final").exists())

    def test_unbound_report_is_excluded_from_selection_progress(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rtl = root / "design.sv"
            rtl.write_text("module design; endmodule\n", encoding="utf-8")
            archive = RunArtifacts(root / "runs", "unbound", {"problem": "requirement"})
            number = archive.add_attempt(rtl=[rtl])
            archive.add_vivado_result(number, {"success": False, "inputs": [], "stages": []})
            evidence = archive.validate_stage_evidence(
                number, require_static=False, include_verification=True)
            self.assertNotIn("verification_report", evidence)
            archive.select_unverified(number, acceptance_note="unchecked fallback",
                                      allow_unverified=True, best_effort=True)
            record = json.loads((archive.path / "final/selection.json").read_text())
            self.assertEqual(record["verification_status"], "unverified")
            self.assertEqual(record["static_status"], "not_run")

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
