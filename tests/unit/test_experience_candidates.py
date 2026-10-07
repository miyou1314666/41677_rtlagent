"""Central candidate-review catalog collection tests."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from agent.run.experience_review import (
    CandidateStoreError,
    DEFAULT_REVIEW_ROOT,
    REPOSITORY_ROOT,
    collect_batch_candidates,
    collect_run_candidates,
    inspect_candidate_store,
)


def _candidate(kind: str, suffix: str) -> dict:
    return {
        "candidate_id": f"exp_{suffix * 16}",
        "kind": kind,
        "trust_state": "candidate",
        "claim": f"Reusable {kind} claim.",
        "applicability": ["combinational"],
        "preconditions": ["combinational"],
        "invariants_or_actions": ["Preserve the public interface"],
        "counterindications_or_avoid_when": ["state is required"],
        "limitations": ["Only the retained verification scope is supported"],
        "evidence": {
            "source_hashes": ["sha256:" + suffix * 64],
            "attempt_ids": ["attempt_001"],
            "observation_refs": [
                "attempts/attempt_001/observations/vivado.json"],
            "verification_scope": ["compile", "synthesize"],
        },
        "retrieved_memory_ids": [],
    }


def _payload_hash(candidates: list[dict]) -> str:
    payload = json.dumps(candidates, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(payload).hexdigest()


class ExperienceCandidateCollectionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.batch = self.root / "batch"
        self.batch.mkdir()
        self.review = self.root / "review"

    def _write_collection(self, task: str, run_id: str, candidates: list[dict],
                          *, status: str | None = None) -> Path:
        run = self.batch / task / "out" / "runs" / run_id
        observation = run / "attempts/attempt_001/observations/vivado.json"
        observation.parent.mkdir(parents=True)
        observation.write_text('{"outcome":"passed"}\n', encoding="utf-8")
        (observation.parent.parent / "candidate-attempt.json").write_text(
            '{"attempt_id":"attempt_001"}\n', encoding="utf-8")
        selection = run / "final/selection-record.json"
        selection.parent.mkdir(parents=True)
        selection.write_text('{"status":"published"}\n', encoding="utf-8")
        collection = run / "experience/candidates.json"
        collection.parent.mkdir(parents=True)
        collection.write_text(json.dumps({
            "schema_version": 1,
            "status": status or ("extracted" if candidates else "empty"),
            "run_id": run_id,
            "selection_ref": "final/selection-record.json",
            "policy_version": "runtime-skill-v1",
            "candidates": candidates,
            "storage_ref": "experience/candidates.json",
            "content_hash": _payload_hash(candidates),
            "failure": None,
            "disposition": "fixture",
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return collection

    def test_batch_candidates_form_one_flat_catalog(self):
        self._write_collection(
            "task-a", "run_a", [_candidate("design_pattern", "a")])
        self._write_collection(
            "task-b", "run_b", [_candidate("error_lesson", "b")])

        result = collect_batch_candidates(self.batch, self.review)

        self.assertEqual(result["status"], "updated")
        self.assertEqual(result["counts"]["candidates_added"], 2)
        document = json.loads((self.review / "candidates.json").read_text())
        self.assertEqual(document["catalog_kind"], "experience_candidate_catalog")
        self.assertEqual(len(document["candidates"]), 2)
        self.assertEqual(
            {entry["kind"] for entry in document["candidates"]},
            {"design_pattern", "error_lesson"})
        self.assertTrue(all(entry["review_status"] == "pending"
                            for entry in document["candidates"]))
        self.assertTrue(all("task_id" not in entry for entry in document["candidates"]))
        self.assertTrue(all(entry["provenance"] for entry in document["candidates"]))
        catalog_text = (self.review / "candidates.json").read_text()
        result_text = next((self.review / "collection-results").glob("*.json")).read_text()
        self.assertNotIn(str(self.root), catalog_text)
        self.assertNotIn(str(self.root), result_text)
        self.assertTrue(all(
            not Path(source["collection_ref"]).is_absolute()
            for entry in document["candidates"] for source in entry["provenance"]))
        self.assertTrue(list((self.review / "history").glob("*.json")))
        self.assertTrue(list((self.review / "collection-results").glob("*.json")))
        inspection = inspect_candidate_store(self.review)
        self.assertEqual(inspection["counts"], {
            "candidates": 2, "design_pattern": 1, "error_lesson": 1, "pending": 2})

    def test_recollect_is_idempotent_and_preserves_revision(self):
        self._write_collection(
            "task-a", "run_a", [_candidate("design_pattern", "a")])
        first = collect_batch_candidates(self.batch, self.review)
        second = collect_batch_candidates(self.batch, self.review)

        self.assertEqual(first["status"], "updated")
        self.assertEqual(second["status"], "no_change")
        self.assertEqual(second["counts"]["candidates_added"], 0)
        self.assertEqual(second["counts"]["provenance_links_added"], 0)
        self.assertEqual(first["revision"], second["revision"])
        document = json.loads((self.review / "candidates.json").read_text())
        self.assertEqual(len(document["candidates"]), 1)
        self.assertEqual(len(document["candidates"][0]["provenance"]), 1)

    def test_single_run_collection_and_batch_recheck_share_provenance(self):
        collection = self._write_collection(
            "task-a", "run_a", [_candidate("design_pattern", "a")])

        direct = collect_run_candidates(collection.parent.parent, self.review)
        batch = collect_batch_candidates(self.batch, self.review)

        self.assertEqual(direct["status"], "updated")
        self.assertEqual(direct["source_kind"], "run")
        self.assertEqual(batch["status"], "no_change")
        document = json.loads((self.review / "candidates.json").read_text())
        self.assertEqual(len(document["candidates"]), 1)
        self.assertEqual(len(document["candidates"][0]["provenance"]), 1)
        provenance = document["candidates"][0]["provenance"][0]
        self.assertEqual(provenance["collection_ref"], "experience/candidates.json")
        self.assertEqual(provenance["selection_ref"], "final/selection-record.json")

    def test_same_candidate_from_another_run_adds_provenance_not_an_entry(self):
        candidate = _candidate("design_pattern", "a")
        self._write_collection("task-a", "run_a", [candidate])
        self._write_collection("task-b", "run_b", [candidate])

        result = collect_batch_candidates(self.batch, self.review)

        document = json.loads((self.review / "candidates.json").read_text())
        self.assertEqual(result["counts"]["candidates_added"], 1)
        self.assertEqual(result["counts"]["provenance_links_added"], 2)
        self.assertEqual(len(document["candidates"]), 1)
        self.assertEqual(len(document["candidates"][0]["provenance"]), 2)

    def test_invalid_collection_does_not_change_existing_catalog(self):
        self._write_collection(
            "task-a", "run_a", [_candidate("design_pattern", "a")])
        collect_batch_candidates(self.batch, self.review)
        before = (self.review / "candidates.json").read_bytes()
        invalid = self._write_collection(
            "task-b", "run_b", [_candidate("error_lesson", "b")])
        document = json.loads(invalid.read_text())
        document["content_hash"] = "sha256:" + "0" * 64
        invalid.write_text(json.dumps(document), encoding="utf-8")

        with self.assertRaisesRegex(CandidateStoreError, "content_hash mismatch"):
            collect_batch_candidates(self.batch, self.review)

        self.assertEqual((self.review / "candidates.json").read_bytes(), before)

    def test_collection_result_failure_rolls_back_new_catalog(self):
        self._write_collection(
            "task-a", "run_a", [_candidate("design_pattern", "a")])
        batch_key = hashlib.sha256(
            str(self.batch.resolve()).encode("utf-8")).hexdigest()[:16]
        invalid_result = self.review / "collection-results" / f"{batch_key}.json"
        invalid_result.mkdir(parents=True)

        with self.assertRaises(OSError):
            collect_batch_candidates(self.batch, self.review)

        self.assertFalse((self.review / "candidates.json").exists())

    def test_default_review_root_is_the_project_directory(self):
        self.assertEqual(DEFAULT_REVIEW_ROOT, REPOSITORY_ROOT / "experience-review")
        summary = inspect_candidate_store(DEFAULT_REVIEW_ROOT)
        self.assertEqual(summary["candidate_catalog_ref"], str(
            DEFAULT_REVIEW_ROOT / "candidates.json"))

    def test_other_review_root_inside_source_tree_is_rejected_without_writing(self):
        self._write_collection("task-a", "run_a", [])
        with self.assertRaisesRegex(CandidateStoreError, "designated experience-review"):
            collect_batch_candidates(self.batch, REPOSITORY_ROOT / "tests")


if __name__ == "__main__":
    unittest.main()
