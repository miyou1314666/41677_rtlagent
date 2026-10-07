"""Crash-safety contracts for developer report writes."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.artifact_io import atomic_write_text


class ArtifactIoTests(unittest.TestCase):
    def test_atomic_write_replaces_complete_text_and_removes_staging_file(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "result.json"
            atomic_write_text(target, '{"status":"complete"}\n')
            self.assertEqual(target.read_text(encoding="utf-8"),
                             '{"status":"complete"}\n')
            self.assertEqual(list(root.glob(".result.json.*")), [])

    def test_replace_failure_preserves_previous_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / "result.json"
            target.write_text("previous\n", encoding="utf-8")
            with patch("scripts.artifact_io.os.replace", side_effect=OSError("blocked")):
                with self.assertRaises(OSError):
                    atomic_write_text(target, "replacement\n")
            self.assertEqual(target.read_text(encoding="utf-8"), "previous\n")
            self.assertEqual(list(root.glob(".result.json.*")), [])


if __name__ == "__main__":
    unittest.main()
