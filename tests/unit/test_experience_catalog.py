"""Runtime experience catalog validation and external publication."""

import json
from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
from pathlib import Path
import tempfile
import unittest

from agent.context.experience import ExperienceCatalogError, catalog_snapshot
from agent.solver.stages import error_guidance
from scripts.experience_catalog import (DEFAULT_REVIEWED_ERROR_SEEDS, inspect_catalogs,
                                        main, narrow_preconditions,
                                        publish_reviewed_entry,
                                        sync_reviewed_error_seeds,
                                        sync_reviewed_experience_seeds)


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

    def _seed_manifest(self, name: str, entry: dict | None) -> Path:
        evaluation = self.root / f"{name}-evaluation.json"
        evidence = self.root / f"{name}-evidence.json"
        source = self.root / f"{name}.sv"
        evaluation.write_text('{"status":"reviewed"}\n', encoding="utf-8")
        evidence.write_text('{"scope":"fixture"}\n', encoding="utf-8")
        source.write_text(f"module {name}; endmodule\n", encoding="utf-8")
        entries = [] if entry is None else [{
            "candidate_id": f"reviewed-{name}",
            "reason_codes": ["repository_reviewed", "full_regression_required"],
            "source_files": [source.name],
            "entry": entry,
        }]
        manifest = self.root / f"{name}-seeds.json"
        manifest.write_text(json.dumps({
            "schema_version": 1,
            "reviewer": "repository-reviewer",
            "policy_version": "full-regression-seed-v1",
            "evaluation_ref": evaluation.name,
            "evidence_refs": [evidence.name],
            "entries": entries,
        }), encoding="utf-8")
        return manifest

    def _publish_for_maintenance(self, entry=None):
        entry = _design_entry() if entry is None else entry
        return publish_reviewed_entry(
            entry, expected_parent_hash=inspect_catalogs(self.sources)["catalog_hash"],
            reviewer="original-reviewer", policy_version="original-policy",
            evaluation_ref="original-evaluation.json", evidence_refs=["original-evidence.json"],
            candidate_id="exp_original", reason_codes=["reviewed"],
            history_root=self.root / "history", sources=self.sources)

    def _narrow(self, **overrides):
        options = {
            "entry_id": "vector-operator-semantics",
            "add_preconditions": ["combinational"],
            "expected_parent_hash": inspect_catalogs(self.sources)["catalog_hash"],
            "reviewer": "maintenance-reviewer", "policy_version": "maintenance-policy",
            "review_ref": "review/condition-correction.md",
            "validation_ref": "review/retrieval-gate-tests.json",
            "reason_codes": ["enforce_declared_scope"],
            "history_root": self.root / "history", "sources": self.sources,
            "result_path": self.root / "maintenance-result.json",
        }
        return narrow_preconditions(**{**options, **overrides})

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

    def test_full_regression_seed_sync_publishes_once_and_is_idempotent(self):
        result_path = self.root / "seed-result.json"
        first = sync_reviewed_error_seeds(
            manifest_path=DEFAULT_REVIEWED_ERROR_SEEDS,
            history_root=self.root / "history", result_path=result_path,
            sources=self.sources)
        self.assertEqual(first["status"], "published")
        catalog, snapshot = catalog_snapshot(self.sources)
        self.assertEqual(snapshot["counts"], {"design_pattern": 0, "error_lesson": 2})
        self.assertEqual([item["id"] for item in catalog["lessons"]],
                         ["vivado-candidate-declaration-syntax", "ansi-port-redeclaration"])
        entry = catalog["lessons"][0]
        self.assertEqual(entry["id"], "vivado-candidate-declaration-syntax")
        self.assertEqual(entry["trust_state"], "promoted")
        fixture_root = Path(__file__).resolve().parents[1] / "fixtures/runtime_error_experience"
        self.assertEqual(entry["evidence"]["source_hashes"], [
            "sha256:" + hashlib.sha256((fixture_root / name).read_bytes()).hexdigest()
            for name in ("failed_candidate.sv", "repaired_candidate.sv")
        ])
        guidance = error_guidance({
            "attempt_id": "attempt_001",
            "cause": {"owner": "candidate", "actionable": True},
            "producer": {"tool": "vivado", "version": "2026.1",
                         "language": "systemverilog"},
            "rtl_constructs": ["declaration_or_syntax"],
            "stages": [{"name": "compile", "outcome": "failed",
                        "diagnostic_codes": ["[VRFC 10-4982]"]}],
            "diagnostic": {"summary": "ERROR: [VRFC 10-4982] syntax error"},
        }, {}, catalog, snapshot)
        self.assertEqual(guidance["status"], "matched")
        self.assertEqual(guidance["guidance"][0]["memory_ids"],
                         ["vivado-candidate-declaration-syntax"])
        retained = self.error.read_bytes()

        second = sync_reviewed_error_seeds(
            manifest_path=DEFAULT_REVIEWED_ERROR_SEEDS,
            history_root=self.root / "history", result_path=result_path,
            sources=self.sources)

        self.assertEqual(second["status"], "no_change")
        self.assertEqual(second["decisions"][0]["decision"], "existing")
        self.assertEqual(self.error.read_bytes(), retained)
        self.assertEqual(json.loads(result_path.read_text()), second)

    def test_full_regression_seed_sync_rejects_conflicting_existing_entry(self):
        sync_reviewed_error_seeds(
            manifest_path=DEFAULT_REVIEWED_ERROR_SEEDS,
            history_root=self.root / "history", sources=self.sources)
        document = json.loads(self.error.read_text())
        document["lessons"][0]["actions"].append("Conflicting local action")
        self.error.write_text(json.dumps(document), encoding="utf-8")
        before = self.error.read_bytes()

        with self.assertRaisesRegex(ExperienceCatalogError, "conflicts"):
            sync_reviewed_error_seeds(
                manifest_path=DEFAULT_REVIEWED_ERROR_SEEDS,
                history_root=self.root / "history", sources=self.sources)

        self.assertEqual(self.error.read_bytes(), before)

    def test_full_regression_experience_seed_sync_publishes_design_and_error_once(self):
        design_manifest = self._seed_manifest("design-seed", _design_entry())
        error_manifest = self._seed_manifest("error-seed", _error_entry())
        result_path = self.root / "experience-seed-result.json"

        first = sync_reviewed_experience_seeds(
            design_manifest_path=design_manifest,
            error_manifest_path=error_manifest,
            history_root=self.root / "history", result_path=result_path,
            sources=self.sources, repository_root=self.root)

        self.assertEqual(first["status"], "published")
        catalog, snapshot = catalog_snapshot(self.sources)
        self.assertEqual(snapshot["counts"], {"design_pattern": 1, "error_lesson": 1})
        self.assertEqual([entry["kind"] for entry in catalog["lessons"]],
                         ["design_pattern", "error_lesson"])
        self.assertEqual({item["kind"] for item in first["decisions"]},
                         {"design_pattern", "error_lesson"})
        self.assertTrue(all(item["decision"] == "promoted"
                            for item in first["decisions"]))
        retained = [path.read_bytes() for path in self.sources]

        second = sync_reviewed_experience_seeds(
            design_manifest_path=design_manifest,
            error_manifest_path=error_manifest,
            history_root=self.root / "history", result_path=result_path,
            sources=self.sources, repository_root=self.root)

        self.assertEqual(second["status"], "no_change")
        self.assertTrue(all(item["decision"] == "existing"
                            for item in second["decisions"]))
        self.assertEqual([path.read_bytes() for path in self.sources], retained)

    def test_cross_catalog_seed_sync_rolls_back_both_catalogs(self):
        design_manifest = self._seed_manifest("design-rollback", _design_entry())
        error_manifest = self._seed_manifest("error-rollback", _error_entry())
        before = [path.read_bytes() for path in self.sources]
        invalid_result = self.root / "result-directory"
        invalid_result.mkdir()

        with self.assertRaises(OSError):
            sync_reviewed_experience_seeds(
                design_manifest_path=design_manifest,
                error_manifest_path=error_manifest,
                history_root=self.root / "history", result_path=invalid_result,
                sources=self.sources, repository_root=self.root)

        self.assertEqual([path.read_bytes() for path in self.sources], before)
        self.assertFalse((self.root / "history" / "current.json").exists())

    def test_combined_seed_sync_cli_publishes_design_seed(self):
        design_manifest = self._seed_manifest("design-cli", _design_entry())
        error_manifest = self._seed_manifest("error-cli-empty", None)
        for manifest in (design_manifest, error_manifest):
            document = json.loads(manifest.read_text(encoding="utf-8"))
            document["evaluation_ref"] = (
                "tests/fixtures/runtime_design_experience/evaluation.json")
            document["evidence_refs"] = ["tests/unit/test_experience_catalog.py"]
            for seed in document["entries"]:
                seed["source_files"] = [
                    "tests/fixtures/runtime_error_experience/repaired_candidate.sv"]
            manifest.write_text(json.dumps(document), encoding="utf-8")
        arguments = [
            "--design-catalog", str(self.design), "--error-catalog", str(self.error),
            "sync-reviewed-experience-seeds",
            "--design-manifest", str(design_manifest),
            "--error-manifest", str(error_manifest),
            "--history-root", str(self.root / "history"),
            "--result", str(self.root / "combined-result.json"),
        ]
        output = io.StringIO()

        with redirect_stdout(output):
            self.assertEqual(main(arguments), 0)

        result = json.loads(output.getvalue())
        self.assertEqual(result["status"], "published")
        catalog, snapshot = catalog_snapshot(self.sources)
        self.assertEqual(snapshot["counts"], {"design_pattern": 1, "error_lesson": 0})
        self.assertEqual(catalog["lessons"][0]["kind"], "design_pattern")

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

    def test_narrowing_preserves_claim_evidence_promotion_and_frozen_view(self):
        self._publish_for_maintenance()
        self._publish_for_maintenance(_design_entry("other-pattern"))
        old_catalog, parent = catalog_snapshot(self.sources)
        frozen = deepcopy(old_catalog)
        before = self.design.read_bytes()
        error_before = self.error.read_bytes()

        result = self._narrow(add_preconditions=["combinational", "combinational"])

        current, snapshot = catalog_snapshot(self.sources)
        original = old_catalog["lessons"][0]
        expected = {**original, "preconditions": [*original["preconditions"], "combinational"]}
        self.assertEqual(current["lessons"], [expected, old_catalog["lessons"][1]])
        self.assertEqual(old_catalog, frozen)
        self.assertEqual(self.error.read_bytes(), error_before)
        self.assertNotEqual(snapshot["catalog_hash"], parent["catalog_hash"])
        self.assertEqual(result["parent_snapshot"]["catalog_hash"], parent["catalog_hash"])
        previous_archive = Path(result["new_snapshot"]["rollback_manifest_ref"]).parent
        new_archive = Path(result["new_snapshot"]["manifest_ref"]).parent
        self.assertEqual((previous_archive / "design-lessons.json").read_bytes(), before)
        self.assertEqual((new_archive / "design-lessons.json").read_bytes(), self.design.read_bytes())
        self.assertEqual((new_archive / "error-lessons.json").read_bytes(), error_before)
        self.assertEqual(json.loads((self.root / "maintenance-result.json").read_text()), result)
        record = result["maintenance"]
        self.assertEqual(record["operation"], "narrow_preconditions")
        self.assertEqual(record["added_preconditions"], ["combinational"])
        self.assertEqual(record["reviewer"], "maintenance-reviewer")
        self.assertEqual(record["review_ref"], "review/condition-correction.md")
        self.assertEqual(record["validation_ref"], "review/retrieval-gate-tests.json")
        self.assertEqual(record["validation_scope"], "retrieval_gate_software_regression")
        self.assertNotIn("evaluation_ref", result)
        self.assertNotIn("decisions", result)
        pointer = json.loads((self.root / "history/current.json").read_text())
        self.assertEqual(pointer["catalog_hash"], snapshot["catalog_hash"])

    def test_narrowing_cannot_create_an_entry_or_modify_an_error_lesson(self):
        self._publish_for_maintenance(_error_entry())
        before = [path.read_bytes() for path in self.sources]
        for entry_id, message in (("missing", "not found"),
                                  ("compile-syntax", "only design_pattern")):
            with self.subTest(entry_id=entry_id), self.assertRaisesRegex(
                    ExperienceCatalogError, message):
                self._narrow(entry_id=entry_id)
        self.assertEqual([path.read_bytes() for path in self.sources], before)

    def test_narrowing_cannot_promote_a_candidate_catalog_entry(self):
        self._publish_for_maintenance()
        document = json.loads(self.design.read_text())
        document["lessons"][0]["trust_state"] = "candidate"
        self.design.write_text(json.dumps(document), encoding="utf-8")
        before = self.design.read_bytes()
        with self.assertRaisesRegex(ExperienceCatalogError, "not promoted"):
            narrow_preconditions(
                "vector-operator-semantics", add_preconditions=["combinational"],
                expected_parent_hash="sha256:" + "0" * 64,
                reviewer="reviewer", policy_version="policy", review_ref="review.md",
                validation_ref="tests.json", reason_codes=["reviewed"],
                history_root=self.root / "history", result_path=self.root / "result.json",
                sources=self.sources)
        self.assertEqual(self.design.read_bytes(), before)

    def test_narrowing_requires_new_normalized_conjuncts(self):
        self._publish_for_maintenance()
        before = self.design.read_bytes()
        for conditions in ([], [""], ["Combinational"], ["sequential or combinational"],
                           ["-vector_bitwise_logic"], ["vector_bitwise_logic"],
                           "combinational", [None]):
            with self.subTest(conditions=conditions), self.assertRaises(ExperienceCatalogError):
                self._narrow(add_preconditions=conditions)
        self.assertEqual(self.design.read_bytes(), before)

    def test_narrowing_cannot_change_other_entry_fields(self):
        self._publish_for_maintenance()
        before = self.design.read_bytes()
        # The maintenance API accepts additions, never replacement entry data.
        for fields in ({"entry": _design_entry()}, {"preconditions": []},
                       {"promotion": {"reviewer": "replacement"}}):
            with self.subTest(fields=fields), self.assertRaises(TypeError):
                self._narrow(**fields)
        self.assertEqual(self.design.read_bytes(), before)

    def test_narrowing_requires_retained_review_and_validation(self):
        self._publish_for_maintenance()
        before = self.design.read_bytes()
        for fields in ({"reviewer": ""}, {"policy_version": ""}, {"review_ref": ""},
                       {"validation_ref": ""}, {"reason_codes": []}, {"result_path": None}):
            with self.subTest(fields=fields), self.assertRaises(ExperienceCatalogError):
                self._narrow(**fields)
        self.assertEqual(self.design.read_bytes(), before)

    def test_narrowing_rejects_stale_parent_without_changing_current_pointer(self):
        stale = inspect_catalogs(self.sources)["catalog_hash"]
        self._publish_for_maintenance()
        before = self.design.read_bytes()
        pointer_before = (self.root / "history/current.json").read_bytes()
        with self.assertRaisesRegex(ExperienceCatalogError, "catalog changed"):
            self._narrow(expected_parent_hash=stale)
        self.assertEqual(self.design.read_bytes(), before)
        self.assertEqual((self.root / "history/current.json").read_bytes(), pointer_before)

    def test_narrowing_result_failure_restores_existing_catalog_and_pointer(self):
        self._publish_for_maintenance()
        before = self.design.read_bytes()
        pointer_before = (self.root / "history/current.json").read_bytes()
        invalid_result = self.root / "result-directory"
        invalid_result.mkdir()
        with self.assertRaises(OSError):
            self._narrow(result_path=invalid_result)
        self.assertEqual(self.design.read_bytes(), before)
        self.assertEqual((self.root / "history/current.json").read_bytes(), pointer_before)

    def test_narrowing_cannot_overwrite_snapshot_evidence(self):
        publication = self._publish_for_maintenance()
        manifest = Path(publication["new_snapshot"]["manifest_ref"])
        # An older, non-parent snapshot is protected too.
        self._publish_for_maintenance(_design_entry("other-pattern"))
        for result_path in (manifest, manifest.parent / "design-lessons.json"):
            before = self.design.read_bytes()
            retained = result_path.read_bytes()
            with self.subTest(path=result_path), self.assertRaisesRegex(
                    ExperienceCatalogError, "retained snapshots"):
                self._narrow(result_path=result_path)
            self.assertEqual(self.design.read_bytes(), before)
            self.assertEqual(result_path.read_bytes(), retained)

    def test_narrowing_cli_records_maintenance_without_new_promotion(self):
        self._publish_for_maintenance()
        parent = inspect_catalogs(self.sources)
        arguments = [
            "--design-catalog", str(self.design), "--error-catalog", str(self.error),
            "narrow-preconditions", "--entry-id", "vector-operator-semantics",
            "--add-precondition", "combinational", "--expected-parent", parent["catalog_hash"],
            "--reviewer", "cli-reviewer", "--policy-version", "maintenance-policy",
            "--review-ref", "review.md", "--validation-ref", "gate-tests.json",
            "--reason-code", "enforce_declared_scope", "--history-root", str(self.root / "history"),
            "--result", str(self.root / "cli-result.json"),
        ]
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(arguments), 0)
        record = json.loads(output.getvalue())
        self.assertEqual(record["maintenance"]["reviewer"], "cli-reviewer")
        current, _ = catalog_snapshot(self.sources)
        self.assertEqual(current["lessons"][0]["promotion"]["reviewer"], "original-reviewer")


if __name__ == "__main__":
    unittest.main()
