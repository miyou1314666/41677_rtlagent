"""Opt-in native Vivado simulation; no model calls or benchmark answers.

Checks the bounded RTL lesson, not whether a model follows its prompt.
"""
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import unittest

from agent.tools.execution.native import execute


ROOT = Path(__file__).resolve().parents[2]


def event_vectors():
    # Oracle retains accepted sample history, independently of the DUT register.
    alphabet = tuple(itertools.product((0, 1), repeat=2))
    for mode in (0, 1):
        for sequence in itertools.product(alphabet, repeat=5):
            history = [0]
            yield f"1 1 {mode} 1 0\n"  # Reset wins over an enabled high sample.
            for enabled, value in sequence:
                expected = int(enabled and value and (mode or history[-1] == 0))
                yield f"0 {enabled} {mode} {value} {expected}\n"
                if enabled:
                    history.append(value)


@unittest.skipUnless(os.name == "nt" and os.environ.get("FODEX_TEST_VIVADO_ROOT"),
                     "Requires explicitly configured Windows Vivado")
class EventQualificationTests(unittest.TestCase):
    def test_level_edge_and_disabled_history(self):
        base = Path(os.environ.get("FODEX_TEST_ARTIFACT_ROOT", tempfile.gettempdir())).resolve()
        self.assertFalse(base.is_relative_to(ROOT))
        self.assertTrue(str(base).isascii())
        base.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="event-predicate-", dir=base))
        print(f"Event qualification evidence: {work}")
        sources = ("event_qualification.sv", "tb_event_qualification.sv")
        for name in sources:
            shutil.copy2(ROOT / "tests/fixtures/rtl_behavior" / name, work / name)
        vectors = "".join(event_vectors())
        count = 2 * 4 ** 5 * 6
        self.assertEqual(vectors.count("\n"), count)
        (work / "vectors.txt").write_text(vectors, encoding="utf-8")
        binary = Path(os.environ["FODEX_TEST_VIVADO_ROOT"]) / "bin"
        commands = (("xvlog", "-sv", *sources),
                    ("xelab", "tb", "-s", "event_check"),
                    ("xsim", "event_check", "-R"))
        record = {"scope": "independent behavioral lesson check", "commands": []}
        try:
            for tool, *args in commands:
                log = work / f"{tool}.console.log"
                result = execute([str(binary / f"{tool}.bat"), *args],
                                 cwd=work, log=log, timeout=120)
                record["commands"].append({"tool": tool, "returncode": result.returncode,
                                           "timed_out": result.timed_out,
                                           "elapsed_s": result.elapsed_s})
                self.assertFalse(result.timed_out)
                self.assertFalse(result.cleanup_error)
                self.assertEqual(result.returncode, 0, log.read_text(encoding="utf-8", errors="replace"))
            text = log.read_text(encoding="utf-8", errors="replace")
            rows = re.findall(r"EVENT_RESULT variant=(\d+) cases=(\d+) mismatches=(\d+)", text)
            self.assertEqual(len(rows), 5, text)
            for variant, cases, mismatches in map(lambda row: tuple(map(int, row)), rows):
                self.assertEqual(cases, count)
                if variant < 2:
                    self.assertEqual(mismatches, 0)
                else:
                    self.assertGreater(mismatches, 0)
            self.assertIn("EVENT_CHECK_PASS", text)
            record.update(status="passed", variants=rows)
        finally:
            (work / "result.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
