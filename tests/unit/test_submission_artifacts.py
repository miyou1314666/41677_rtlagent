"""HTTP artifact bytes must be identical on Windows and Linux; standard library only."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from scripts.submission_smoke import save_result


class SubmissionArtifactTests(unittest.TestCase):
    def test_saves_exact_utf8_bytes_without_newline_translation(self):
        value = {"solution": "module TopModule;\n// 校验\nendmodule\n",
                 "trace": '{"tool":"llm"}\n', "status": "done"}
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory) / "result"
            save_result(out, value)
            for name, key in (("solution.v", "solution"), ("trace.jsonl", "trace")):
                self.assertEqual((out / name).read_bytes(), value[key].encode("utf-8"))
                self.assertEqual(hashlib.sha256((out / name).read_bytes()).hexdigest(),
                                 hashlib.sha256(value[key].encode("utf-8")).hexdigest())
            self.assertEqual(json.loads((out / "result.json").read_bytes()), value)


if __name__ == "__main__":
    unittest.main()
