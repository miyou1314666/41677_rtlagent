"""Tests for targeted Vivado evidence recovery."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from scripts.ablation_vivado_recovery import (
    last_archived_candidate,
    recover_arm,
    task_has_vivado_evidence,
)


class AblationVivadoRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="fodex-recovery-test-")
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def candidate(self, arm: Path, task: str, attempt: int, source: str) -> Path:
        path = (arm / task / "out" / "runs" / "run-one" / "attempts"
                / f"attempt_{attempt:03d}" / "inputs" / "rtl" / "0_candidate.sv")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source, encoding="utf-8")
        return path

    def fake_verifier(self, candidate: Path, **kwargs):
        work = self.root / f"work-{candidate.parent.parent.parent.name}"
        work.mkdir(parents=True, exist_ok=True)
        stages = []
        for name, command, success, returncode in (
            ("preflight", ["D:/Vivado/bin/vivado.bat"], True, 0),
            ("compile", ["D:/Vivado/bin/xvlog.bat", "solution.sv"], False, 1),
        ):
            log = work / f"{name}.console.log"
            log.write_text(f"{name}\n", encoding="utf-8")
            stages.append({
                "name": name,
                "success": success,
                "returncode": returncode,
                "command": command,
                "log": str(log),
            })
        report = {
            "schema_version": 1,
            "success": False,
            "status": "failed",
            "vivado_version": kwargs["required_version"],
            "workdir": str(work),
            "result_file": str(work / "result.json"),
            "stages": stages,
        }
        (work / "result.json").write_text(json.dumps(report), encoding="utf-8")
        return SimpleNamespace(status="failed", evidence={"report": report})

    def test_recovers_only_missing_tasks_and_preserves_latest_candidate(self):
        arm = self.root / "skill-off"
        first = self.candidate(arm, "missing", 1, "module TopModule; endmodule\n")
        latest = self.candidate(arm, "missing", 2, "module TopModule; wire x; endmodule\n")
        self.assertEqual(last_archived_candidate(arm / "missing"), latest)

        complete_candidate = self.candidate(
            arm, "complete", 1, "module TopModule; endmodule\n")
        first_result = recover_arm(
            arm_root=arm,
            task_ids=["complete"],
            expected_version="2026.1",
            part="part",
            timeout=10,
            verifier=self.fake_verifier,
        )
        self.assertEqual([item["task_id"] for item in first_result["recovered"]],
                         ["complete"])
        self.assertTrue(task_has_vivado_evidence(arm / "complete", "2026.1"))

        calls = []

        def recording_verifier(candidate, **kwargs):
            calls.append(candidate)
            return self.fake_verifier(candidate, **kwargs)

        result = recover_arm(
            arm_root=arm,
            task_ids=["complete", "missing"],
            expected_version="2026.1",
            part="part",
            timeout=10,
            verifier=recording_verifier,
        )

        self.assertEqual(result["already_complete"], ["complete"])
        self.assertEqual([item["task_id"] for item in result["recovered"]], ["missing"])
        self.assertEqual(calls, [latest])
        self.assertEqual(first.read_text(encoding="utf-8"),
                         "module TopModule; endmodule\n")
        self.assertTrue(task_has_vivado_evidence(arm / "missing", "2026.1"))
        archived = next((arm / "missing" / "out" / "vivado-recovery").rglob(
            "vivado-result.json"))
        report = json.loads(archived.read_text(encoding="utf-8"))
        self.assertEqual(report["recovery"]["candidate_sha256"],
                         result["recovered"][0]["candidate_sha256"])


if __name__ == "__main__":
    unittest.main()
