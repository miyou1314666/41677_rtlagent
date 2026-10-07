"""Collect run-local experience candidates into the versioned review catalog.

The competition solver remains the owner of immutable per-run extraction
records. This post-solve module validates completed run artifacts and maintains
one flat, append-only-by-import candidate view for reviewers. It never promotes
a candidate or changes runtime knowledge.
"""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REVIEW_ROOT = REPOSITORY_ROOT / "experience-review"
CANDIDATE_FIELDS = (
    "candidate_id",
    "kind",
    "trust_state",
    "claim",
    "applicability",
    "preconditions",
    "invariants_or_actions",
    "counterindications_or_avoid_when",
    "limitations",
    "evidence",
    "retrieved_memory_ids",
)
CANDIDATE_KINDS = {"design_pattern", "error_lesson"}
EXTRACTION_STATUSES = {"extracted", "empty", "skipped", "failed"}
REVIEW_STATUSES = {"pending", "deferred", "rejected", "verified", "promoted", "merged"}
STORE_KIND = "experience_candidate_catalog"


class CandidateStoreError(ValueError):
    """A run collection or centralized candidate catalog is invalid."""


def atomic_write_bytes(path: Path, content: bytes) -> None:
    """Replace one review artifact only after its complete contents reach disk."""
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _canonical_bytes(value) -> bytes:
    return json.dumps(
        value, ensure_ascii=True, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")


def _sha256(value) -> str:
    return "sha256:" + hashlib.sha256(_canonical_bytes(value)).hexdigest()


def _encode(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _text(value, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CandidateStoreError(f"{name} must be a nonempty string")
    return value


def _text_list(value, name: str, *, nonempty: bool = False) -> list[str]:
    if (not isinstance(value, list) or (nonempty and not value)
            or any(not isinstance(item, str) or not item.strip() for item in value)):
        qualifier = "nonempty " if nonempty else ""
        raise CandidateStoreError(f"{name} must be a {qualifier}text list")
    return value


def validate_candidate(candidate: dict) -> None:
    """Validate the serialized candidate boundary independently of the producer."""
    if not isinstance(candidate, dict):
        raise CandidateStoreError("candidate must be an object")
    unknown = set(candidate) - set(CANDIDATE_FIELDS)
    missing = set(CANDIDATE_FIELDS) - set(candidate)
    if unknown or missing:
        raise CandidateStoreError(
            f"candidate fields differ from schema; missing={sorted(missing)}, "
            f"unknown={sorted(unknown)}")
    if not re.fullmatch(r"exp_[0-9a-f]{16}", str(candidate.get("candidate_id", ""))):
        raise CandidateStoreError("candidate_id must be exp_ followed by 16 lowercase hex digits")
    if candidate.get("kind") not in CANDIDATE_KINDS:
        raise CandidateStoreError("candidate.kind is unsupported")
    if candidate.get("trust_state") != "candidate":
        raise CandidateStoreError("candidate.trust_state must remain candidate")
    _text(candidate.get("claim"), "candidate.claim")
    for field in (
            "applicability", "preconditions", "invariants_or_actions",
            "counterindications_or_avoid_when", "limitations", "retrieved_memory_ids"):
        _text_list(candidate.get(field), f"candidate.{field}")
    evidence = candidate.get("evidence")
    if not isinstance(evidence, dict):
        raise CandidateStoreError("candidate.evidence must be an object")
    expected_evidence = {
        "source_hashes", "attempt_ids", "observation_refs", "verification_scope"}
    if set(evidence) != expected_evidence:
        raise CandidateStoreError("candidate.evidence fields differ from schema")
    for field in sorted(expected_evidence):
        _text_list(evidence.get(field), f"candidate.evidence.{field}", nonempty=True)
    if any(not re.fullmatch(r"sha256:[0-9a-f]{64}", value)
           for value in evidence["source_hashes"]):
        raise CandidateStoreError("candidate.evidence.source_hashes must contain SHA-256 values")


def _safe_run_reference(run_root: Path, reference: str, name: str) -> Path:
    reference = _text(reference, name)
    relative = Path(reference)
    if relative.is_absolute():
        raise CandidateStoreError(f"{name} must be relative to its run")
    resolved = (run_root / relative).resolve()
    if not resolved.is_relative_to(run_root) or not resolved.is_file():
        raise CandidateStoreError(f"{name} is missing or escapes its run: {reference}")
    return resolved


def _load_collection(path: Path, source_root: Path
                     ) -> tuple[dict, list[tuple[dict, dict]]]:
    resolved = path.resolve()
    if not resolved.is_relative_to(source_root):
        raise CandidateStoreError(f"candidate collection escapes its source root: {path}")
    try:
        raw = resolved.read_bytes()
        document = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise CandidateStoreError(f"cannot read candidate collection {resolved}: {exc}") from exc
    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise CandidateStoreError(f"candidate collection has an unsupported schema: {resolved}")
    status = document.get("status")
    if status not in EXTRACTION_STATUSES:
        raise CandidateStoreError(f"candidate collection has an invalid status: {resolved}")
    run_root = resolved.parent.parent.resolve()
    run_id = _text(document.get("run_id"), "collection.run_id")
    if run_id != run_root.name:
        raise CandidateStoreError(f"candidate collection run_id does not match its directory: {resolved}")
    if document.get("storage_ref") != "experience/candidates.json":
        raise CandidateStoreError(f"candidate collection has an invalid storage_ref: {resolved}")
    _text(document.get("policy_version"), "collection.policy_version")
    if document.get("selection_ref") != "final/selection-record.json":
        raise CandidateStoreError(f"candidate collection has an invalid selection_ref: {resolved}")
    selection = _safe_run_reference(
        run_root, document["selection_ref"], "collection.selection_ref")
    candidates = document.get("candidates")
    if not isinstance(candidates, list):
        raise CandidateStoreError(f"candidate collection candidates must be a list: {resolved}")
    expected_hash = _sha256(candidates)
    if document.get("content_hash") != expected_hash:
        raise CandidateStoreError(f"candidate collection content_hash mismatch: {resolved}")
    if (status == "extracted") != bool(candidates):
        raise CandidateStoreError(
            f"candidate collection status and candidate count disagree: {resolved}")

    identifiers = [candidate.get("candidate_id") for candidate in candidates
                   if isinstance(candidate, dict)]
    if len(identifiers) != len(candidates) or len(identifiers) != len(set(identifiers)):
        raise CandidateStoreError(f"candidate IDs must be unique within a collection: {resolved}")
    retained = []
    for candidate in candidates:
        validate_candidate(candidate)
        for attempt_id in candidate["evidence"]["attempt_ids"]:
            if not re.fullmatch(r"attempt_[0-9]{3}", attempt_id):
                raise CandidateStoreError(f"invalid evidence attempt ID in {resolved}")
            _safe_run_reference(
                run_root, f"attempts/{attempt_id}/candidate-attempt.json",
                "candidate.evidence.attempt_ids")
        for reference in candidate["evidence"]["observation_refs"]:
            _safe_run_reference(run_root, reference, "candidate.evidence.observation_refs")
        provenance = {
            "run_id": run_id,
            "candidate_id": candidate["candidate_id"],
            "collection_hash": expected_hash,
            "collection_file_hash": "sha256:" + hashlib.sha256(raw).hexdigest(),
            "collection_ref": resolved.relative_to(run_root).as_posix(),
            "selection_ref": selection.relative_to(run_root).as_posix(),
        }
        retained.append((deepcopy(candidate), provenance))
    return {
        "collection_ref": resolved.relative_to(run_root).as_posix(),
        "collection_file_hash": "sha256:" + hashlib.sha256(raw).hexdigest(),
        "run_id": run_id,
        "status": status,
        "candidate_count": len(candidates),
        "content_hash": expected_hash,
    }, retained


def _store_hash(revision: int, candidates: list[dict]) -> str:
    return _sha256({"revision": revision, "candidates": candidates})


def _empty_store() -> dict:
    return {
        "schema_version": 1,
        "catalog_kind": STORE_KIND,
        "revision": 0,
        "catalog_hash": _store_hash(0, []),
        "candidates": [],
    }


def _candidate_core(entry: dict) -> dict:
    return {field: deepcopy(entry[field]) for field in CANDIDATE_FIELDS}


def _validate_provenance(value: dict) -> None:
    expected = {
        "run_id", "candidate_id", "collection_hash", "collection_file_hash",
        "collection_ref", "selection_ref"}
    if not isinstance(value, dict) or set(value) != expected:
        raise CandidateStoreError("candidate provenance fields differ from schema")
    for field in sorted(expected):
        _text(value.get(field), f"candidate.provenance.{field}")
    for field in ("collection_hash", "collection_file_hash"):
        if not re.fullmatch(r"sha256:[0-9a-f]{64}", value[field]):
            raise CandidateStoreError(f"candidate.provenance.{field} must be a SHA-256 value")
    for field in ("collection_ref", "selection_ref"):
        reference = Path(value[field])
        if reference.is_absolute() or ".." in reference.parts:
            raise CandidateStoreError(
                f"candidate.provenance.{field} must stay relative to its run")


def validate_store(document: dict) -> None:
    if not isinstance(document, dict) or set(document) != {
            "schema_version", "catalog_kind", "revision", "catalog_hash", "candidates"}:
        raise CandidateStoreError("candidate catalog fields differ from schema")
    if document.get("schema_version") != 1 or document.get("catalog_kind") != STORE_KIND:
        raise CandidateStoreError("candidate catalog has an unsupported schema")
    revision = document.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 0:
        raise CandidateStoreError("candidate catalog revision must be a nonnegative integer")
    entries = document.get("candidates")
    if not isinstance(entries, list):
        raise CandidateStoreError("candidate catalog candidates must be a list")
    keys = []
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {
                *CANDIDATE_FIELDS, "candidate_key", "review_status", "provenance"}:
            raise CandidateStoreError("candidate catalog entry fields differ from schema")
        core = _candidate_core(entry)
        validate_candidate(core)
        expected_key = _sha256(core)
        if entry.get("candidate_key") != expected_key:
            raise CandidateStoreError("candidate catalog entry key does not match its content")
        if entry.get("review_status") not in REVIEW_STATUSES:
            raise CandidateStoreError("candidate catalog entry has an invalid review_status")
        provenance = entry.get("provenance")
        if not isinstance(provenance, list) or not provenance:
            raise CandidateStoreError("candidate catalog entry provenance must be nonempty")
        for source in provenance:
            _validate_provenance(source)
            if source["candidate_id"] != core["candidate_id"]:
                raise CandidateStoreError(
                    "candidate provenance ID does not match the candidate entry")
        serialized_sources = [_canonical_bytes(source) for source in provenance]
        if len(serialized_sources) != len(set(serialized_sources)):
            raise CandidateStoreError("candidate catalog entry has duplicate provenance")
        keys.append(entry["candidate_key"])
    if keys != sorted(keys) or len(keys) != len(set(keys)):
        raise CandidateStoreError("candidate catalog keys must be sorted and unique")
    if document.get("catalog_hash") != _store_hash(revision, entries):
        raise CandidateStoreError("candidate catalog hash does not match its content")


def _review_root(path: Path) -> Path:
    root = Path(path).expanduser().resolve()
    repository = REPOSITORY_ROOT.resolve()
    default_root = DEFAULT_REVIEW_ROOT.resolve()
    if root == root.parent:
        raise CandidateStoreError("experience review root cannot be a filesystem root")
    if (root == repository or root.is_relative_to(repository)) and root != default_root:
        raise CandidateStoreError(
            "an experience review root inside the repository must be the designated "
            "experience-review directory")
    if root.exists() and not root.is_dir():
        raise CandidateStoreError("experience review root must be a directory")
    return root


@contextmanager
def _store_lock(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    path = root / ".candidates.lock"
    with path.open("a+b") as stream:
        stream.seek(0, os.SEEK_END)
        if stream.tell() == 0:
            stream.write(b"\0")
            stream.flush()
        stream.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def _read_store(path: Path) -> tuple[dict, bytes | None]:
    if not path.exists():
        return _empty_store(), None
    try:
        raw = path.read_bytes()
        document = json.loads(raw)
    except (OSError, json.JSONDecodeError) as exc:
        raise CandidateStoreError(f"cannot read candidate catalog {path}: {exc}") from exc
    validate_store(document)
    return document, raw


def _retain_snapshot(history_root: Path, document: dict, encoded: bytes) -> Path:
    history_root.mkdir(parents=True, exist_ok=True)
    destination = history_root / f"{document['catalog_hash'].removeprefix('sha256:')}.json"
    if destination.exists():
        if destination.read_bytes() != encoded:
            raise CandidateStoreError("candidate history conflicts with its catalog hash")
    else:
        atomic_write_bytes(destination, encoded)
    return destination


def _collect_candidate_paths(*, collection_paths: list[Path], source_root: Path,
                             source_kind: str, review_root: Path) -> dict:
    """Validate and import a resolved set of run-local candidate collections."""
    source_root = Path(source_root).expanduser().resolve()
    if source_kind not in ("run", "batch"):
        raise CandidateStoreError("candidate collection source kind is unsupported")
    if not source_root.is_dir():
        raise CandidateStoreError(f"candidate source root not found: {source_root}")
    root = _review_root(review_root)
    source_key_input = (str(source_root) if source_kind == "batch"
                        else f"run\0{source_root}")
    source_key = hashlib.sha256(source_key_input.encode("utf-8")).hexdigest()[:16]
    source_results = []
    incoming: list[tuple[dict, dict]] = []
    for path in sorted(collection_paths, key=lambda item: item.as_posix()):
        source, candidates = _load_collection(path, source_root)
        source_results.append(source)
        incoming.extend(candidates)

    store_path = root / "candidates.json"
    history_root = root / "history"
    result_path = root / "collection-results" / f"{source_key}.json"
    with _store_lock(root):
        current, original = _read_store(store_path)
        entries = deepcopy(current["candidates"])
        by_key = {entry["candidate_key"]: entry for entry in entries}
        added_candidates = 0
        added_provenance = 0
        for candidate, provenance in incoming:
            key = _sha256(candidate)
            entry = by_key.get(key)
            if entry is None:
                entry = {
                    "candidate_key": key,
                    **deepcopy(candidate),
                    "review_status": "pending",
                    "provenance": [provenance],
                }
                entries.append(entry)
                by_key[key] = entry
                added_candidates += 1
                added_provenance += 1
            else:
                if _candidate_core(entry) != candidate:
                    raise CandidateStoreError("candidate key collision in centralized catalog")
                if provenance not in entry["provenance"]:
                    entry["provenance"].append(provenance)
                    entry["provenance"].sort(
                        key=lambda item: (item["run_id"], item["candidate_id"],
                                          item["collection_ref"]))
                    added_provenance += 1
        entries.sort(key=lambda entry: entry["candidate_key"])
        needs_write = original is None or entries != current["candidates"]
        revision = current["revision"] + (1 if needs_write else 0)
        updated = {
            "schema_version": 1,
            "catalog_kind": STORE_KIND,
            "revision": revision,
            "catalog_hash": _store_hash(revision, entries),
            "candidates": entries,
        }
        validate_store(updated)
        updated_bytes = _encode(updated)
        parent_bytes = _encode(current) if original is None else original
        if original is not None:
            _retain_snapshot(history_root, current, parent_bytes)
        if needs_write:
            _retain_snapshot(history_root, updated, updated_bytes)

        status_counts = {status: 0 for status in sorted(EXTRACTION_STATUSES)}
        for source in source_results:
            status_counts[source["status"]] += 1
        persisted_result = {
            "schema_version": 1,
            "status": "updated" if needs_write else "no_change",
            "source_key": source_key,
            "source_kind": source_kind,
            "source_name": source_root.name,
            "candidate_catalog_ref": "candidates.json",
            "collection_result_ref": result_path.relative_to(root).as_posix(),
            "parent_catalog_hash": current["catalog_hash"],
            "catalog_hash": updated["catalog_hash"],
            "revision": revision,
            "counts": {
                "collections": len(source_results),
                "collection_statuses": status_counts,
                "candidates_discovered": len(incoming),
                "candidates_added": added_candidates,
                "provenance_links_added": added_provenance,
                "catalog_candidates": len(entries),
                "design_pattern": sum(
                    entry["kind"] == "design_pattern" for entry in entries),
                "error_lesson": sum(
                    entry["kind"] == "error_lesson" for entry in entries),
            },
            "sources": source_results,
        }
        result_bytes = _encode(persisted_result)
        try:
            if needs_write:
                atomic_write_bytes(store_path, updated_bytes)
            atomic_write_bytes(result_path, result_bytes)
        except Exception:
            if needs_write:
                if original is None:
                    store_path.unlink(missing_ok=True)
                else:
                    atomic_write_bytes(store_path, original)
            raise
        result = deepcopy(persisted_result)
        result.update({
            "source_root": str(source_root),
            "candidate_catalog_ref": str(store_path),
            "collection_result_ref": str(result_path),
        })
        return result


def collect_run_candidates(run_root: Path, review_root: Path = DEFAULT_REVIEW_ROOT) -> dict:
    """Import one completed solve's collection immediately after that solve."""
    run = Path(run_root).expanduser().resolve()
    if not run.is_dir():
        raise CandidateStoreError(f"run directory not found: {run}")
    collection = run / "experience/candidates.json"
    if not collection.is_file():
        root = _review_root(review_root)
        return {
            "schema_version": 1,
            "status": "not_available",
            "source_kind": "run",
            "source_root": str(run),
            "candidate_catalog_ref": str(root / "candidates.json"),
            "collection_result_ref": None,
            "counts": {
                "collections": 0,
                "candidates_discovered": 0,
                "candidates_added": 0,
                "provenance_links_added": 0,
            },
        }
    return _collect_candidate_paths(
        collection_paths=[collection], source_root=run,
        source_kind="run", review_root=review_root)


def collect_batch_candidates(batch_output: Path, review_root: Path = DEFAULT_REVIEW_ROOT) -> dict:
    """Re-import every valid run-local collection from one completed batch."""
    batch_root = Path(batch_output).expanduser().resolve()
    if not batch_root.is_dir():
        raise CandidateStoreError(f"batch output directory not found: {batch_root}")
    result = _collect_candidate_paths(
        collection_paths=list(batch_root.glob(
            "*/out/runs/*/experience/candidates.json")),
        source_root=batch_root, source_kind="batch", review_root=review_root)
    result["batch_output"] = str(batch_root)
    return result


def inspect_candidate_store(review_root: Path) -> dict:
    root = _review_root(review_root)
    document, _ = _read_store(root / "candidates.json")
    return {
        "schema_version": 1,
        "candidate_catalog_ref": str(root / "candidates.json"),
        "revision": document["revision"],
        "catalog_hash": document["catalog_hash"],
        "counts": {
            "candidates": len(document["candidates"]),
            "design_pattern": sum(
                item["kind"] == "design_pattern" for item in document["candidates"]),
            "error_lesson": sum(
                item["kind"] == "error_lesson" for item in document["candidates"]),
            "pending": sum(
                item["review_status"] == "pending" for item in document["candidates"]),
        },
    }
