"""Incident recording remains available without contributor configuration."""

import json
from pathlib import Path
import tempfile
import unittest

from scripts.closeout import audit
from scripts.incident_memory import consult_error_memory


class OptionalIncidentCatalogTests(unittest.TestCase):
    def test_fault_without_catalog_is_recorded_and_remains_pending(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            result = {"success": False, "current_stage": "compile", "stages": [],
                      "error": "ERROR: [VRFC 10-4982] syntax error",
                      "result_file": str(root / "result.json")}
            consult_error_memory(result, catalog_path=None, incidents_dir=root)
            memory = result["error_memory"]
            self.assertIsNone(memory["catalog"])
            self.assertEqual(memory["lessons"], [])
            incident_path = Path(memory["incident"])
            incident = json.loads(incident_path.read_text(encoding="utf-8"))
            self.assertEqual(incident["resolution_status"], "unreviewed")
            self.assertIn("[VRFC 10-4982]", incident["keywords"])
            problems, counts = audit(root, None, root / "runs")
            self.assertEqual(counts["pending"], 1)
            self.assertTrue(any("pending incident" in p for p in problems))
            incident.update(resolution_status="resolved", resolution_lesson="absent",
                            validation="claimed validation")
            incident_path.write_text(json.dumps(incident), encoding="utf-8")
            problems, _ = audit(root, None, root / "runs")
            self.assertTrue(any("valid resolution_lesson" in p for p in problems))

    def test_explicit_missing_catalog_is_not_silently_ignored(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            problems, _ = audit(root, root / "missing.json", root / "runs")
            self.assertTrue(any("catalog cannot be read" in p for p in problems))
            with self.assertRaises(FileNotFoundError):
                consult_error_memory({"success": False}, root / "missing.json", root)

    def test_empty_incident_directory_needs_no_catalog(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            problems, counts = audit(root, None, root / "runs")
            self.assertEqual(problems, [])
            self.assertEqual(counts["pending"], 0)
