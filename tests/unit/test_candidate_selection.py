"""Candidate ordering is deterministic and independent of diagnostics wording."""

import hashlib
import json
import unittest

from agent.solver.selection import fallback_rank, known_candidate_failure, retained_plan_passed


class CandidateSelectionTests(unittest.TestCase):
    def rank(self, number=1, *, static="passed", outcome="failed", issues=(),
             progress=0, broken=None, mismatch=False):
        plan = {"attempt_id": f"attempt_{number:03d}", "candidate_hash": "sha256:source",
                "stages": ["preflight", "compile", "elaborate", "synthesize"]}
        digest = hashlib.sha256(json.dumps(
            plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        plan["plan_id"] = "sha256:" + digest[:16]
        observation = {"attempt_id": plan["attempt_id"], "candidate_hash": plan["candidate_hash"],
                       "plan_id": "different" if mismatch else plan["plan_id"],
                       "outcome": outcome, "issues": list(issues)}
        stages = [{"name": name, "success": i <= progress,
                   "returncode": 0 if i <= progress else 1}
                  for i, name in enumerate(plan["stages"])]
        if broken:
            stages[1].update(broken)
        return fallback_rank(number, {"status": static}, observation,
                             {"stages": stages}, plan)

    def test_unrejected_candidate_beats_known_failed_candidate(self):
        self.assertGreater(self.rank(1, outcome="unavailable"), self.rank(2, progress=2))

    def test_stage_progress_beats_recency_and_ties_prefer_newer(self):
        self.assertGreater(self.rank(1, progress=2), self.rank(2, progress=0))
        self.assertGreater(self.rank(2, progress=1), self.rank(1, progress=1))

    def test_environment_failure_does_not_erase_simultaneous_rtl_error(self):
        mixed = self.rank(2, outcome="unavailable", progress=2,
                          issues=[{"owner": "candidate", "summary": "arbitrary diagnostic"}])
        self.assertGreater(self.rank(1, outcome="unknown"), mixed)
        self.assertTrue(known_candidate_failure({}, {
            "outcome": "unavailable", "issues": [{"owner": "candidate"}]}))

    def test_no_credit_after_failed_or_inconsistent_stage(self):
        for broken in ({"success": False}, {"returncode": 1}, {"timed_out": True},
                       {"cleanup_error": "still alive"}, {"name": "synthesize"}):
            with self.subTest(broken=broken):
                self.assertEqual(self.rank(progress=3, broken=broken), (0, 0, 1))

    def test_unbound_plan_and_absent_report_receive_no_progress_credit(self):
        self.assertEqual(self.rank(progress=3, mismatch=True), (0, 0, 1))
        self.assertEqual(fallback_rank(1, {"status": "passed"}, {}, {}, {}), (1, 0, 1))

    def test_unchecked_candidate_remains_last_resort(self):
        self.assertLess(fallback_rank(2, {}, {}, {}, {}), self.rank(1, outcome="unknown"))

    def test_recovery_pass_requires_every_frozen_stage_without_execution_faults(self):
        plan = {"attempt_id": "attempt_001", "candidate_hash": "sha256:source",
                "stages": ["preflight", "compile", "elaborate", "synthesize"]}
        plan["plan_id"] = "sha256:" + hashlib.sha256(json.dumps(
            plan, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:16]
        observation = {"attempt_id": plan["attempt_id"], "candidate_hash": plan["candidate_hash"],
                       "plan_id": plan["plan_id"], "outcome": "passed"}
        stages = [{"name": name, "success": True, "returncode": 0} for name in plan["stages"]]
        static = {"status": "passed"}
        self.assertTrue(retained_plan_passed(static, observation, {"success": True, "stages": stages}, plan))
        for fault in ({"returncode": 1}, {"success": False}, {"timed_out": True},
                      {"cleanup_error": "not stopped"}, {"name": "compile"}):
            with self.subTest(fault=fault):
                bad = [dict(stage) for stage in stages]
                bad[-1].update(fault)
                self.assertFalse(retained_plan_passed(static, observation, {"success": True, "stages": bad}, plan))
        self.assertFalse(retained_plan_passed(static, observation, {"success": True, "stages": stages[:-1]}, plan))
        self.assertFalse(retained_plan_passed(static, {**observation, "purpose": "interface_diagnostics"},
                                             {"success": True, "stages": stages}, plan))

