"""Posting-client protocol checks against the real API with a fake solve worker."""

import json
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import unittest

from scripts.submission_smoke import ProtocolError, run
from serve.job import JobResult
from tests.integration import test_service as fixture


ROOT = Path(__file__).resolve().parents[2]


class SubmissionSmokeTests(unittest.TestCase):
    setUp = fixture.ServiceHTTPTests.setUp
    stop_server = fixture.ServiceHTTPTests.stop_server

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server.server_port}"

    def runner(self, **kwargs):
        self.calls.append(kwargs)
        rows = [{"tool": "llm"}]
        if kwargs["mode"] == "baseline":
            rows.insert(0, {"tool": "baseline_meta"})
        kwargs["out_dir"].joinpath("solution.v").write_text(fixture.SOLUTION)
        kwargs["out_dir"].joinpath("trace.jsonl").write_text(
            "\n".join(json.dumps(row) for row in rows) + "\n")
        return JobResult(0, False, 0.01)

    def test_agent_and_baseline_complete_without_duplicate_solves_or_saved_credentials(self):
        self.service.runner = self.runner
        output = self.root / "smoke"
        report = run(self.url, fixture.TOKEN, output,
                     task=ROOT / "tests/fixtures/submission_smoke", expected_model=fixture.MODEL,
                     deadline_s=10, poll_interval=0.01)
        self.assertTrue(report["passed"])
        self.assertEqual([j["mode"] for j in report["jobs"]], ["agent", "baseline"])
        self.assertEqual([c["mode"] for c in self.calls], ["agent", "baseline"])
        self.assertTrue(all(not (c["task_dir"] / "interface.txt").exists() for c in self.calls))
        self.assertIsNone(report["official_score"])
        self.assertEqual(report["functional_correctness"], "not_evaluated")
        for path in output.rglob("*"):
            if path.is_file():
                self.assertNotIn(fixture.TOKEN, path.read_text())
        for mode in ("agent", "baseline"):
            self.assertEqual((output / mode / "solution.v").read_text(), fixture.SOLUTION)
            job = next(j for j in report["jobs"] if j["mode"] == mode)
            self.assertEqual(hashlib.sha256((output / mode / "solution.v").read_bytes()).hexdigest(),
                             job["solution_sha256"])

    def test_health_only_cli_runs_from_another_directory_and_does_not_solve(self):
        result = subprocess.run(
            [sys.executable, "-B", str(ROOT / "scripts/submission_smoke.py"),
             "--base-url", self.url, "--out", str(self.root / "cli-health"),
             "--expected-model", fixture.MODEL],
            cwd=self.root, env={**os.environ, "FPGACHINA_TOKEN": fixture.TOKEN},
            capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(json.loads(result.stdout)["passed"])
        self.assertEqual(self.calls, [])
        self.assertNotIn(fixture.TOKEN, result.stdout + result.stderr)

    def test_wrong_token_or_model_fails_before_any_model_request(self):
        for label, token, model in (("token", "wrong-fixture-token", fixture.MODEL),
                                    ("model", fixture.TOKEN, "different-model")):
            with self.subTest(label=label), self.assertRaises(ProtocolError):
                run(self.url, token, self.root / label,
                    task=ROOT / "tests/fixtures/submission_smoke", expected_model=model)
            report = json.loads((self.root / label / "report.json").read_text())
            self.assertFalse(report["passed"])
        self.assertEqual(self.calls, [])

    def test_agent_tools_in_baseline_trace_fail_the_smoke_check(self):
        def contaminated(**kwargs):
            result = self.runner(**kwargs)
            with (kwargs["out_dir"] / "trace.jsonl").open("a") as f:
                f.write('{"tool":"verify_candidate"}\n')
            return result
        self.service.runner = contaminated
        output = self.root / "contaminated"
        with self.assertRaisesRegex(ProtocolError, "baseline_isolation"):
            run(self.url, fixture.TOKEN, output, task=ROOT / "tests/fixtures/submission_smoke",
                modes=("baseline",), deadline_s=10, poll_interval=0.01)
        self.assertFalse(json.loads((output / "report.json").read_text())["passed"])
        self.assertIn("verify_candidate", (output / "baseline/trace.jsonl").read_text())
        self.assertEqual(len(self.calls), 1)


if __name__ == "__main__":
    unittest.main()
