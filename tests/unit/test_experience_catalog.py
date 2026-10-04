"""Runtime experience catalog validation and external publication."""

import json
from pathlib import Path
import tempfile
import unittest

from agent.context.experience import ExperienceCatalogError, catalog_snapshot
from scripts.experience_catalog import inspect_catalogs, publish_reviewed_entry


def _empty(path: Path) -> None:
    path.write_text('{"schema_version": 1, "lessons": []}\n', encoding="utf-8")


def _error_entry(identifier="compile-syntax") -> dict:
    return {
        "id": identifier,
        "kind": "error_lesson",
        "applicability": ["Vivado compile failure in candidate RTL"],
        "diagnostic_codes": ["[VRFC 10-4982]"],
        "stable_phrases": ["syntax error"],
        "match_conditions": {
            "stages": ["compile"],
            "tools": ["vivado"],
            "tool_versions": ["2026.1"],
            "languages": ["systemverilog"],
            "rtl_constructs": ["declaration_or_syntax"],
        },
        "cause": "A candidate declaration is syntactically incomplete.",
        "actions": ["Correct the first causal declaration error and rerun the frozen plan."],
        "counterindications": ["The diagnostic belongs to the testbench."],
        "limitations": ["Applies only when source-role evidence identifies candidate RTL."],
        "verification_scope": ["compile", "elaborate", "synthesize"],
        "evidence": {"source_hashes": ["sha256:" + "a" * 64], "evidence_refs": []},
    }


def _design_entry(identifier="vector-operator-semantics") -> dict:
    return {
        "id": identifier,
        "kind": "design_pattern",
        "applicability": ["Vector outputs and scalar aggregate truth outputs"],
        "features": ["vector_bitwise_logic", "scalar_logical_logic"],
        "preconditions": ["vector_bitwise_logic", "scalar_logical_logic"],
        "design_decision": "Use bitwise operators for vector results and logical operators for scalar truth.",
        "rationale": "The two operator classes have different result-width semantics.",
        "invariants": ["Preserve vector width and scalar logical output width."],
        "alternatives": [],
        "tradeoffs": [],
        "avoid_when": ["A reduction operator is explicitly required."],
        "limitations": ["Four-state behavior requires separate review."],
        "verification_scope": ["compile", "simulate", "synthesize"],
        "evidence": {"source_hashes": ["sha256:" + "b" * 64], "evidence_refs": []},
    }


class ExperienceCatalogTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.design = self.root / "design.json"
        self.error = self.root / "error.json"
        _empty(self.design)
        _empty(self.error)
        self.sources = (self.design, self.error)

    def test_empty_catalogs_form_a_stable_typed_snapshot(self):
        first = inspect_catalogs(self.sources)
        second = inspect_catalogs(self.sources)
        self.assertEqual(first, second)
        self.assertTrue(first["empty"])
        self.assertEqual(first["counts"], {"design_pattern": 0, "error_lesson": 0})

    def test_legacy_untyped_entry_is_rejected_instead_of_silently_loaded(self):
        self.error.write_text(json.dumps({"schema_version": 1, "lessons": [
            {"id": "legacy", "verification": {"status": "verified"}}
        ]}), encoding="utf-8")
        with self.assertRaisesRegex(ExperienceCatalogError, "entry.kind"):
            catalog_snapshot(self.sources)

    def test_reviewed_entry_is_published_and_archived(self):
        parent = inspect_catalogs(self.sources)
        result_file = self.root / "promotion-result.json"
        result = publish_reviewed_entry(
            _error_entry(), expected_parent_hash=parent["catalog_hash"],
            reviewer="reviewer-1", policy_version="policy-v1",
            evaluation_ref="evaluation/held-out.json",
            evidence_refs=["runs/task/experience/candidates.json"],
            candidate_id="exp_001", reason_codes=["evidence_verified"],
            history_root=self.root / "history", sources=self.sources,
            result_path=result_file)
        self.assertEqual(result["status"], "published")
        self.assertNotEqual(result["parent_snapshot"], result["new_snapshot"])
        catalog, snapshot = catalog_snapshot(self.sources)
        self.assertEqual([entry["id"] for entry in catalog["lessons"]], ["compile-syntax"])
        self.assertEqual(snapshot["counts"]["error_lesson"], 1)
        self.assertTrue(result_file.is_file())
        self.assertTrue(Path(result["new_snapshot"]["manifest_ref"]).is_file())
        self.assertTrue(Path(result["new_snapshot"]["rollback_manifest_ref"]).is_file())

    def test_reviewed_design_entry_routes_only_to_the_design_catalog(self):
        parent = inspect_catalogs(self.sources)
        error_before = self.error.read_bytes()
        result = publish_reviewed_entry(
            _design_entry(), expected_parent_hash=parent["catalog_hash"],
            reviewer="reviewer-1", policy_version="policy-v1",
            evaluation_ref="evaluation/held-out.json",
            evidence_refs=["runs/task/experience/candidates.json#design"],
            candidate_id="exp_0123456789abcdef", reason_codes=["design_evidence_verified"],
            history_root=self.root / "history", sources=self.sources)
        catalog, snapshot = catalog_snapshot(self.sources)
        self.assertEqual([entry["kind"] for entry in catalog["lessons"]],
                         ["design_pattern"])
        self.assertEqual(snapshot["counts"], {"design_pattern": 1, "error_lesson": 0})
        self.assertEqual(self.error.read_bytes(), error_before)
        self.assertEqual(result["decisions"][0]["kind"], "design_pattern")

    def test_stale_parent_hash_rejects_without_writing(self):
        before = self.error.read_bytes()
        with self.assertRaisesRegex(ExperienceCatalogError, "catalog changed"):
            publish_reviewed_entry(
                _error_entry(), expected_parent_hash="sha256:" + "0" * 64,
                reviewer="reviewer-1", policy_version="policy-v1",
                evaluation_ref="evaluation/held-out.json", evidence_refs=["evidence/ref"],
                candidate_id="exp_001", reason_codes=["reviewed"],
                history_root=self.root / "history", sources=self.sources)
        self.assertEqual(self.error.read_bytes(), before)

    def test_result_write_failure_rolls_back_catalog_and_pointer(self):
        before = self.error.read_bytes()
        parent = inspect_catalogs(self.sources)
        result_directory = self.root / "result-is-a-directory"
        result_directory.mkdir()
        with self.assertRaises(OSError):
            publish_reviewed_entry(
                _error_entry(), expected_parent_hash=parent["catalog_hash"],
                reviewer="reviewer-1", policy_version="policy-v1",
                evaluation_ref="evaluation/held-out.json", evidence_refs=["evidence/ref"],
                candidate_id="exp_001", reason_codes=["reviewed"],
                history_root=self.root / "history", sources=self.sources,
                result_path=result_directory)
        self.assertEqual(self.error.read_bytes(), before)
        self.assertFalse((self.root / "history" / "current.json").exists())

    def test_publication_requires_nonempty_review_evidence(self):
        parent = inspect_catalogs(self.sources)
        with self.assertRaisesRegex(ExperienceCatalogError, "evidence_refs"):
            publish_reviewed_entry(
                _error_entry(), expected_parent_hash=parent["catalog_hash"],
                reviewer="reviewer-1", policy_version="policy-v1",
                evaluation_ref="evaluation/held-out.json", evidence_refs=[],
                candidate_id="exp_001", reason_codes=["reviewed"],
                history_root=self.root / "history", sources=self.sources)

    def test_error_publication_requires_structured_match_conditions(self):
        parent = inspect_catalogs(self.sources)
        entry = _error_entry()
        del entry["match_conditions"]
        with self.assertRaisesRegex(ExperienceCatalogError, "match_conditions"):
            publish_reviewed_entry(
                entry, expected_parent_hash=parent["catalog_hash"],
                reviewer="reviewer-1", policy_version="policy-v1",
                evaluation_ref="evaluation/held-out.json", evidence_refs=["evidence/ref"],
                candidate_id="exp_001", reason_codes=["reviewed"],
                history_root=self.root / "history", sources=self.sources)

    def test_entry_kind_cannot_be_written_to_the_wrong_catalog(self):
        value = _error_entry()
        value["kind"] = "design_pattern"
        parent = inspect_catalogs(self.sources)
        with self.assertRaises(ExperienceCatalogError):
            publish_reviewed_entry(
                value, expected_parent_hash=parent["catalog_hash"],
                reviewer="reviewer-1", policy_version="policy-v1",
                evaluation_ref="evaluation/held-out.json", evidence_refs=["evidence/ref"],
                candidate_id="exp_001", reason_codes=["reviewed"],
                history_root=self.root / "history", sources=self.sources)


if __name__ == "__main__":
    unittest.main()
