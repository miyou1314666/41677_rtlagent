"""Opt-in real Icarus simulations of independent RTL examples and known mutants.

No model, Vivado, runtime selftest, benchmark answer, or production import is used.
Set FODEX_TEST_IVERILOG and FODEX_TEST_VVP to enable. Logs and exact inputs persist
under FODEX_TEST_ARTIFACT_ROOT (or system temp), outside the source tree.
"""

import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests/fixtures/rtl_behavior"


def operand_vectors():
    # Mathematical contract: select/decode first, then multiply modulo 32.
    for raw, decode, position in itertools.product(range(32), range(2), range(8)):
        expected = (position * (raw ^ 9 if decode else raw)) % 32
        yield f"{raw} {decode} {position} {expected}\n"


def sequence_vectors():
    # The oracle stores accepted tokens, independent of the DUT's prefix FSM.
    accepted = []

    def step(event):
        reset, abort, valid, token = event
        hit = 0
        if reset or abort:
            accepted.clear()
        elif valid:
            accepted.append(token)
            accepted[:] = accepted[-3:]
            hit = int(accepted == [0, 1, 0])
        return f"{reset} {abort} {valid} {token} {hit}\n"

    # Six event types: A, B, C, stall, synchronous reset, abort.
    alphabet = ((0, 0, 1, 0), (0, 0, 1, 1), (0, 0, 1, 2),
                (0, 0, 0, 2), (1, 0, 1, 0), (0, 1, 1, 0))
    for stream in itertools.product(alphabet, repeat=6):
        yield step((1, 0, 0, 0))
        for event in stream:
            yield step(event)
    # Coincident controls and valid-low cancellation of an almost complete match.
    for reset, abort, valid in ((1, 1, 1), (1, 0, 0), (0, 1, 0)):
        for event in ((1, 0, 0, 0), (0, 0, 1, 0), (0, 0, 1, 1),
                      (reset, abort, valid, 0), (0, 0, 1, 0)):
            yield step(event)


@unittest.skipUnless(os.environ.get("FODEX_TEST_IVERILOG") or os.environ.get("FODEX_TEST_VVP"),
                     "Set FODEX_TEST_IVERILOG and FODEX_TEST_VVP for real RTL behavior tests")
class RtlBehaviorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.compiler = os.environ.get("FODEX_TEST_IVERILOG")
        cls.simulator = os.environ.get("FODEX_TEST_VVP")
        if not cls.compiler or not cls.simulator:
            raise ValueError("Both Icarus compiler and simulator must be explicitly configured")
        base = Path(os.environ.get("FODEX_TEST_ARTIFACT_ROOT", tempfile.gettempdir())).resolve()
        if base.is_relative_to(ROOT):
            raise ValueError("RTL behavior evidence must be outside the source tree")
        base.mkdir(parents=True, exist_ok=True)
        cls.evidence = Path(tempfile.mkdtemp(prefix="fodex-rtl-behavior-", dir=base))
        for name, executable in (("iverilog", cls.compiler), ("vvp", cls.simulator)):
            result = subprocess.run([executable, "-V"], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=20)
            (cls.evidence / f"{name}-version.log").write_text(
                result.stdout + result.stderr, encoding="utf-8")
        print(f"RTL behavior evidence: {cls.evidence}")

    def run_variants(self, design, vectors, expected_count, labels):
        vectors = "".join(vectors)
        self.assertEqual(vectors.count("\n"), expected_count)
        for implementation, label in enumerate(labels):
            with self.subTest(implementation=label):
                folder = self.evidence / f"{design}-{label}"
                folder.mkdir()
                sources = (f"{design}.sv", f"tb_{design}.sv")
                for name in sources:
                    shutil.copyfile(FIXTURES / name, folder / name)
                (folder / "vectors.txt").write_text(vectors, encoding="utf-8")
                record = {"implementation": label, "expected_mutant": implementation >= 2,
                          "classification": "unverified", "commands": [],
                          "inputs": [{"path": name, "sha256": hashlib.sha256(
                              (folder / name).read_bytes()).hexdigest()}
                                     for name in (*sources, "vectors.txt")]}

                def run(command, stage):
                    result = subprocess.run(command, cwd=folder, capture_output=True, text=True,
                                            encoding="utf-8", errors="replace", timeout=30)
                    log = result.stdout + result.stderr
                    (folder / f"{stage}.log").write_text(log, encoding="utf-8")
                    record["commands"].append({"argv": command, "returncode": result.returncode,
                                               "log": f"{stage}.log"})
                    return result.returncode, log

                try:
                    rc, log = run([self.compiler, "-g2012", "-s", "tb",
                                   f"-Ptb.IMPLEMENTATION={implementation}", "-o", "simulation.vvp",
                                   *sources], "compile")
                    self.assertEqual(rc, 0, log)
                    rc, log = run([self.simulator, "simulation.vvp"], "simulate")
                    matches = re.findall(r"BEHAVIOR_RESULT cases=(\d+) mismatches=(\d+)", log)
                    self.assertEqual(len(matches), 1, log)
                    cases, mismatches = map(int, matches[0])
                    self.assertEqual(cases, expected_count, log)
                    record.update(cases=cases, mismatches=mismatches)
                    if implementation >= 2:
                        self.assertEqual(rc, 1, log)
                        self.assertGreater(mismatches, 0, log)
                        self.assertIn("MISMATCH", log)
                        self.assertIn("BEHAVIOR_REJECTED", log)
                        self.assertNotIn("BEHAVIOR_PASS", log)
                        record["classification"] = "expected_fault_injection"
                    else:
                        self.assertEqual(rc, 0, log)
                        self.assertEqual(mismatches, 0, log)
                        self.assertIn("BEHAVIOR_PASS", log)
                        record["classification"] = "correct_implementation_passed"
                finally:
                    (folder / "result.json").write_text(json.dumps(record, indent=2), encoding="utf-8")

    def test_transformed_operand_accepts_both_styles_and_rejects_wrong_dependencies(self):
        self.run_variants("transformed_operand", operand_vectors(), 512,
                          ("procedural", "concurrent", "raw_operand", "stale_product"))

    def test_sequence_accepts_both_styles_and_rejects_shortcut_and_lost_overlap(self):
        self.run_variants("sequence_prefix", sequence_vectors(), 6 ** 6 * 7 + 15,
                          ("prefix_fsm", "accepted_history", "shortcut", "lost_overlap"))
