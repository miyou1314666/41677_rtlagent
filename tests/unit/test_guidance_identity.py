"""Distinct RTL advice must survive retrieval deduplication; no live tools."""

from copy import deepcopy
import unittest

from agent.solver.stages import design_guidance, error_guidance
from tests.unit.test_runtime_skills import _promoted_design, _promoted_error


class GuidanceIdentityTests(unittest.TestCase):
    def test_design_identity_preserves_case_and_invariants(self):
        problem = {"retrieval_features": ["combinational"], "requirements": [
            {"id": "R1", "requirement": "Implement combinational logic."}]}
        for field, first, second in (
            ("design_decision", "Drive y from A.", "Drive y from a."),
            ("applicability", ["Input A is valid"], ["Input a is valid"]),
            ("avoid_when", ["A is signed"], ["a is signed"]),
            ("invariants", ["Preserve active-high enable"], ["Preserve active-low enable"]),
        ):
            with self.subTest(field=field):
                a = _promoted_design("a")
                b = deepcopy(a)
                b["id"] = "b"
                a[field], b[field] = first, second
                result = design_guidance(problem, {"lessons": [a, b]}, {},
                                         max_context_chars=10000)
                self.assertEqual([g["memory_ids"] for g in result["guidance"]],
                                 [["a"], ["b"]])

    def test_error_identity_preserves_case_and_action_order(self):
        observation = {
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "syntax error"},
        }
        for field, first, second in (
            ("cause", "A is undeclared", "a is undeclared"),
            ("actions", ["Declare A"], ["Declare a"]),
            ("actions", ["Extend", "Shift"], ["Shift", "Extend"]),
            ("applicability", ["A is a variable"], ["a is a variable"]),
            ("counterindications", ["A is a net"], ["a is a net"]),
        ):
            with self.subTest(field=field):
                a = _promoted_error("a")
                b = deepcopy(a)
                b["id"] = "b"
                a[field], b[field] = first, second
                result = error_guidance(observation, {}, {"lessons": [a, b]}, {},
                                        max_context_chars=10000)
                self.assertEqual([g["memory_ids"] for g in result["guidance"]],
                                 [["a"], ["b"]])
