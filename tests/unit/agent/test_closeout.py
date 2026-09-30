"""Check that closeout catches missing lessons and otherwise unlogged test failures."""

import json
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import tempfile
import unittest

from agent.closeout import audit, default_tests, run_suite


class CloseoutTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.incidents = self.root / "incidents"
        self.incidents.mkdir()
        self.catalog = self.root / "catalog.json"
        self.catalog.write_text(json.dumps({"lessons": [{
            "id": "verified-fix", "keywords": ["specific error"],
            "cause": "identified cause", "actions": ["correct the cause"],
            "verification": "failing operation reran successfully",
        }]}), encoding="utf-8")
        self.runs = self.root / "runs"

    def check(self):
        return audit(self.incidents, self.catalog, self.runs)[0]

    def write_incident(self, name, data):
        path = self.incidents / f"incident-{name}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_default_tests_discovers_every_test_tier(self):
        discovered = set(default_tests())
        expected_by_tier = {
            "contract": {"tests.contract.test_vivado_agent"},
            "integration": {"tests.integration.test_vivado_real"},
            "unit": {
                "tests.unit.adapter.test_schematic_export",
                "tests.unit.adapter.test_visualize",
                "tests.unit.agent.test_artifacts",
                "tests.unit.agent.test_closeout",
            },
        }
        for tier, expected in expected_by_tier.items():
            missing = expected - discovered
            self.assertFalse(
                missing,
                f"default_tests() missed maintained {tier} test modules: "
                f"{', '.join(sorted(missing))}",
            )

    def test_resolved_incident_requires_explicit_verified_lesson(self):
        path = self.write_incident("fixed", {
            "resolution_status": "resolved", "matched_lessons": ["verified-fix"],
            "validation": "reran the failing operation successfully",
        })
        self.assertIn("resolution_lesson", " ".join(self.check()))
        incident = json.loads(path.read_text(encoding="utf-8"))
        incident["resolution_lesson"] = "verified-fix"
        path.write_text(json.dumps(incident), encoding="utf-8")
        self.assertEqual(self.check(), [])

    def test_expected_fault_injection_needs_post_assertion_evidence(self):
        path = self.write_incident("negative", {
            "resolution_status": "unreviewed", "result_file": "result.json",
            "test_context": {"test_id": "test_bad_part", "intentional_fault_injection": True},
        })
        self.assertIn("pending incident", " ".join(self.check()))
        incident = json.loads(path.read_text(encoding="utf-8"))
        incident["resolution_status"] = "expected_fault_injection"
        self.assertIn("assertion evidence", " ".join(self._check_data(path, incident)))
        incident["classification_evidence"] = "test_bad_part assertions passed"
        self.assertEqual(self._check_data(path, incident), [])

    def _check_data(self, path, incident):
        path.write_text(json.dumps(incident), encoding="utf-8")
        return self.check()

    def test_archived_failed_vivado_result_requires_incident(self):
        verification = self.runs / "case" / "attempts" / "attempt_001" / "verification"
        verification.mkdir(parents=True)
        result = verification / "vivado-result.json"
        original_result = str(self.root / "original-result.json")
        result.write_text(json.dumps({"success": False, "result_file": original_result}),
                          encoding="utf-8")
        self.assertIn("has no local incident", " ".join(self.check()))
        incident = self.write_incident("linked", {
            "resolution_status": "resolved", "resolution_lesson": "verified-fix",
            "validation": "fresh pass", "result_file": "another-result.json",
        })
        result.write_text(json.dumps({"success": False,
                                      "result_file": original_result,
                                      "error_memory": {"incident": str(incident)}}), encoding="utf-8")
        self.assertIn("does not match", " ".join(self.check()))
        data = json.loads(incident.read_text(encoding="utf-8"))
        data["result_file"] = original_result
        incident.write_text(json.dumps(data), encoding="utf-8")
        self.assertEqual(self.check(), [])

    def test_failed_unittest_is_logged_and_blocks_closeout(self):
        console = StringIO()
        with redirect_stdout(console):
            code = run_suite(["nonexistent_closeout_test_module"], self.incidents)
        self.assertNotEqual(code, 0)
        self.assertIn("Test suite: FAILED", console.getvalue())
        self.assertNotIn("No module named", console.getvalue())
        incident_files = list(self.incidents.glob("incident-*.json"))
        self.assertEqual(len(incident_files), 1)
        incident = json.loads(incident_files[0].read_text(encoding="utf-8"))
        self.assertEqual(incident["resolution_status"], "unreviewed")
        self.assertIn("No module named", incident["diagnostic_window"])
        self.assertNotIn("diagnostic_tail", incident)
        self.assertIn("No module named", Path(incident["evidence"]).read_text(encoding="utf-8"))
        self.assertIn("pending incident", " ".join(self.check()))

    def test_verbose_unittest_streams_full_output(self):
        console = StringIO()
        with redirect_stdout(console):
            code = run_suite(["nonexistent_closeout_test_module"], self.incidents,
                             verbose=True)
        self.assertNotEqual(code, 0)
        self.assertIn("No module named", console.getvalue())

    def test_real_test_marks_expected_result_after_assertions(self):
        from tests.integration.test_vivado_real import RealVivadoTests

        case = RealVivadoTests("test_bad_part_stops_before_compilation")
        path = self.write_incident("real-negative", {
            "resolution_status": "unreviewed", "result_file": "result.json",
            "test_context": {"test_id": case.id(), "intentional_fault_injection": True},
        })
        case.confirm_expected_failure({"error_memory": {"incident": str(path)},
                                       "result_file": "result.json"})
        self.assertEqual(self.check(), [])


if __name__ == "__main__":
    unittest.main()
