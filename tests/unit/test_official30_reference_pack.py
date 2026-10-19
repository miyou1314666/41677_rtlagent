"""Structural checks for the coding-agent-authored 30-task reference pack."""

import tempfile
import unittest
from pathlib import Path

from scripts.official30_reference_pack import REFERENCES, materialize


class Official30ReferencePackTests(unittest.TestCase):
    def test_pack_has_one_reference_module_for_every_numbered_task(self):
        self.assertEqual(len(REFERENCES), 30)
        self.assertEqual(
            [task_id[:3] for task_id in sorted(REFERENCES)],
            [f"t{index:02d}" for index in range(1, 31)],
        )
        for source in REFERENCES.values():
            self.assertEqual(source.count("module ReferenceModule"), 1)
            self.assertIn("endmodule", source)

    def test_materialized_pack_is_hash_manifested(self):
        with tempfile.TemporaryDirectory(prefix="fodex-reference-pack-") as temp:
            manifest = materialize(Path(temp))
            self.assertTrue(manifest.is_file())
            self.assertEqual(len(list(Path(temp).glob("t*/reference.sv"))), 30)


if __name__ == "__main__":
    unittest.main()
