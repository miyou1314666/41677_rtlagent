"""Inspect, publish, and narrow reviewed competition-runtime experience entries.

Publication is intentionally outside active solves. The command validates the
entry, checks the caller's parent catalog hash, archives immutable before/after
snapshots, atomically replaces one typed catalog, and records PromotionResult.
It does not review evidence or decide that a candidate deserves promotion.
Scope maintenance preserves the original promotion and records its own review.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile

from agent.context.experience import (
    DEFAULT_CATALOGS,
    ExperienceCatalogError,
    catalog_snapshot,
    encode_catalog_document,
    validate_catalog_entry,
)


def _atomic_write(path: Path, data: bytes) -> None:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_name = tempfile.mkstemp(prefix=".fodex-experience-", dir=path.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def _publication_lock(sources: tuple[Path, Path]):
    """Serialize publishers for the same source pair without dirtying the repo."""
    identity = "\0".join(str(path) for path in sources).encode("utf-8")
    lock_root = Path(tempfile.gettempdir()) / "fodex-experience-catalog-locks"
    lock_root.mkdir(parents=True, exist_ok=True)
    lock_path = lock_root / (hashlib.sha256(identity).hexdigest() + ".lock")
    with lock_path.open("a+b") as stream:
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


def _snapshot_key(snapshot: dict) -> str:
    return snapshot["catalog_hash"].removeprefix("sha256:")


def _archive_snapshot(sources: tuple[Path, Path], snapshot: dict,
                      history_root: Path) -> Path:
    history_root = history_root.resolve()
    history_root.mkdir(parents=True, exist_ok=True)
    destination = history_root / _snapshot_key(snapshot)
    expected = [source.read_bytes() for source in sources]
    if destination.exists():
        retained = [(destination / name).read_bytes()
                    for name in ("design-lessons.json", "error-lessons.json")]
        if retained != expected:
            raise ExperienceCatalogError("retained snapshot bytes do not match its catalog hash")
        return destination

    staging = Path(tempfile.mkdtemp(prefix=".fodex-snapshot-", dir=history_root))
    try:
        (staging / "design-lessons.json").write_bytes(expected[0])
        (staging / "error-lessons.json").write_bytes(expected[1])
        (staging / "manifest.json").write_text(
            json.dumps({"schema_version": 1, **snapshot}, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8")
        staging.rename(destination)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return destination


def inspect_catalogs(sources: tuple[Path, Path] = DEFAULT_CATALOGS) -> dict:
    catalog, snapshot = catalog_snapshot(tuple(Path(path) for path in sources))
    return {"schema_version": 1, **snapshot,
            "entry_ids": [entry["id"] for entry in catalog["lessons"]]}


def _publication_paths(sources, history_root, result_path):
    # 本次操作的结果文件要单独保存，不能覆盖经验库、版本记录或历史备份。
    sources = tuple(Path(path).resolve() for path in sources)
    if len(sources) != 2:
        raise ExperienceCatalogError("publication requires design and error catalog paths")
    if sources[0] == sources[1]:
        raise ExperienceCatalogError("design and error catalogs must be different files")
    history_root = Path(history_root).resolve()
    result_path = Path(result_path).resolve() if result_path is not None else None
    pointer = history_root / "current.json"
    if result_path in sources or result_path == pointer:
        raise ExperienceCatalogError("result path must not overlap catalogs or current.json")
    if result_path is not None and result_path.is_relative_to(history_root):
        relative = result_path.relative_to(history_root)
        if relative.parts and re.fullmatch(r"[0-9a-f]{64}", relative.parts[0]):
            raise ExperienceCatalogError("result path must not overwrite retained snapshots")
    return sources, history_root, result_path


def _commit_catalog_update(*, sources, parent, history_root, target,
                           original, updated, result_path, result_fields):
    """Commit one validated update while the caller holds the publication lock."""
    pointer = history_root / "current.json"
    previous_archive = _archive_snapshot(sources, parent, history_root)
    # 调用前已加锁，防止两个维护操作同时写入。先备份旧版，再保存新版和版本记录。
    # 写到一半出错时，下面会恢复原经验库和版本记录，避免留下不一致的文件。
    pointer_existed = pointer.is_file()
    pointer_original = pointer.read_bytes() if pointer_existed else b""
    try:
        _atomic_write(target, updated)
        _, new_snapshot = catalog_snapshot(sources)
        new_archive = _archive_snapshot(sources, new_snapshot, history_root)
        _atomic_write(pointer, (
            json.dumps({"schema_version": 1,
                        "snapshot_id": new_snapshot["snapshot_id"],
                        "catalog_hash": new_snapshot["catalog_hash"],
                        "manifest_ref": str(new_archive / "manifest.json")},
                       ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        result = {
            "schema_version": 1,
            "status": "published",
            "parent_snapshot": {
                "snapshot_id": parent["snapshot_id"],
                "catalog_hash": parent["catalog_hash"],
            },
            "new_snapshot": {
                "snapshot_id": new_snapshot["snapshot_id"],
                "catalog_hash": new_snapshot["catalog_hash"],
                "manifest_ref": str(new_archive / "manifest.json"),
                "rollback_snapshot_id": parent["snapshot_id"],
                "rollback_manifest_ref": str(previous_archive / "manifest.json"),
            },
            **result_fields,
            "failure": None,
        }
        if result_path is not None:
            _atomic_write(result_path, (json.dumps(
                result, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        return result
    except Exception as publication_error:
        # 历史备份继续保留；把正在使用的经验库和版本记录恢复原样，恢复失败就报错。
        rollback_errors = []
        try:
            _atomic_write(target, original)
        except Exception as exc:
            rollback_errors.append(exc)
        try:
            if pointer_existed:
                _atomic_write(pointer, pointer_original)
            else:
                pointer.unlink(missing_ok=True)
        except Exception as exc:
            rollback_errors.append(exc)
        if rollback_errors:
            raise ExperienceCatalogError(
                "publication failed and the catalog or pointer rollback was incomplete"
            ) from publication_error
        raise


def publish_reviewed_entry(entry: dict, *, expected_parent_hash: str,
                           reviewer: str, policy_version: str,
                           evaluation_ref: str, evidence_refs: list[str],
                           candidate_id: str, reason_codes: list[str],
                           history_root: Path,
                           sources: tuple[Path, Path] = DEFAULT_CATALOGS,
                           result_path: Path | None = None) -> dict:
    """Publish one already reviewed entry with compare-and-swap protection."""
    sources, history_root, result_path = _publication_paths(
        sources, history_root, result_path)
    if not isinstance(candidate_id, str) or not candidate_id.strip():
        raise ExperienceCatalogError("candidate_id must be a nonempty string")
    if (not evidence_refs or not all(
            isinstance(value, str) and value.strip() for value in evidence_refs)):
        raise ExperienceCatalogError("evidence_refs must contain nonempty strings")
    if (not reason_codes or not all(
            isinstance(value, str) and value.strip() for value in reason_codes)):
        raise ExperienceCatalogError("reason_codes must contain nonempty strings")

    with _publication_lock(sources):
        current_catalog, parent = catalog_snapshot(sources)
        if parent["catalog_hash"] != expected_parent_hash:
            raise ExperienceCatalogError(
                f"catalog changed: expected {expected_parent_hash}, found {parent['catalog_hash']}")
        if any(existing["id"] == entry.get("id")
               for existing in current_catalog["lessons"]):
            raise ExperienceCatalogError(f"experience id already exists: {entry.get('id')}")

        promoted = deepcopy(entry)
        promoted["trust_state"] = "promoted"
        evidence = promoted.get("evidence")
        if not isinstance(evidence, dict):
            raise ExperienceCatalogError("entry.evidence must be an object")
        retained_refs = evidence.get("evidence_refs", [])
        if not isinstance(retained_refs, list):
            raise ExperienceCatalogError("entry.evidence.evidence_refs must be a list")
        evidence["evidence_refs"] = list(dict.fromkeys([*retained_refs, *evidence_refs]))
        promoted["promotion"] = {
            "reviewer": reviewer,
            "policy_version": policy_version,
            "evaluation_ref": evaluation_ref,
        }
        validate_catalog_entry(promoted)

        target_index = 0 if promoted["kind"] == "design_pattern" else 1
        expected_kind = promoted["kind"]
        target = sources[target_index]
        original = target.read_bytes()
        document = json.loads(original)
        document["lessons"].append(promoted)
        updated = encode_catalog_document(document, expected_kind=expected_kind)

        return _commit_catalog_update(
            sources=sources, parent=parent, history_root=history_root, target=target,
            original=original, updated=updated, result_path=result_path,
            result_fields={
                "decisions": [{
                    "candidate_id": candidate_id,
                    "kind": promoted["kind"],
                    "decision": "promoted",
                    "catalog_entry_ids": [promoted["id"]],
                    "reason_codes": reason_codes,
                    "evidence_refs": promoted["evidence"]["evidence_refs"],
                    "reviewer": reviewer,
                    "policy_version": policy_version,
                }],
                "evaluation_ref": evaluation_ref,
            })


def narrow_preconditions(entry_id: str, *, add_preconditions: list[str],
                         expected_parent_hash: str, reviewer: str, policy_version: str,
                         review_ref: str, validation_ref: str, reason_codes: list[str],
                         history_root: Path, result_path: Path | None,
                         sources: tuple[Path, Path] = DEFAULT_CATALOGS) -> dict:
    """Record an authorized scope correction without creating or re-promoting a lesson.

    Only conjunction terms may be added to an existing design pattern. Original
    claims, evidence and promotion metadata are preserved. The separate maintenance
    record describes condition-gate software review, not a new model evaluation.
    """
    # 人工审核后，用此命令给旧经验增加使用条件；Agent 解题时不会调用它。
    # 新条件必须和旧条件一起满足。保留原经验和验证记录，另外记录这次改了什么。
    if result_path is None:
        raise ExperienceCatalogError("maintenance requires a retained result_path")
    sources, history_root, result_path = _publication_paths(
        sources, history_root, result_path)
    for name, value in (("entry_id", entry_id), ("reviewer", reviewer),
                        ("policy_version", policy_version), ("review_ref", review_ref),
                        ("validation_ref", validation_ref)):
        if not isinstance(value, str) or not value.strip():
            raise ExperienceCatalogError(f"{name} must be a nonempty string")
    if (not isinstance(add_preconditions, list) or not add_preconditions
            or any(not isinstance(value, str)
                   or not re.fullmatch(r"[a-z0-9][a-z0-9._-]*", value)
                   for value in add_preconditions)):
        raise ExperienceCatalogError("add_preconditions must contain normalized feature tokens")
    if (not isinstance(reason_codes, list) or not reason_codes
            or any(not isinstance(value, str) or not value.strip() for value in reason_codes)):
        raise ExperienceCatalogError("reason_codes must contain nonempty strings")

    with _publication_lock(sources):
        current_catalog, parent = catalog_snapshot(sources)
        # 确认经验库还是审核时的那个版本；如果别人已经改过，就停止，避免覆盖队友的修改。
        if parent["catalog_hash"] != expected_parent_hash:
            raise ExperienceCatalogError(
                f"catalog changed: expected {expected_parent_hash}, found {parent['catalog_hash']}")
        entry = next((item for item in current_catalog["lessons"]
                      if item["id"] == entry_id), None)
        if entry is None:
            raise ExperienceCatalogError(f"existing experience id not found: {entry_id}")
        if entry["kind"] != "design_pattern":
            raise ExperienceCatalogError("only design_pattern preconditions can be narrowed")
        previous = entry["preconditions"]
        known = {value.strip().lower() for value in previous}
        added = list(dict.fromkeys(value for value in add_preconditions if value not in known))
        if not added:
            raise ExperienceCatalogError("at least one new precondition is required")
        revised = deepcopy(entry)
        revised["preconditions"] = [*previous, *added]
        validate_catalog_entry(revised, expected_kind="design_pattern")
        target = sources[0]
        original = target.read_bytes()
        document = json.loads(original)
        for index, item in enumerate(document["lessons"]):
            if item["id"] == entry_id:
                document["lessons"][index] = revised
                break
        updated = encode_catalog_document(document, expected_kind="design_pattern")
        return _commit_catalog_update(
            sources=sources, parent=parent, history_root=history_root, target=target,
            original=original, updated=updated, result_path=result_path,
            result_fields={"maintenance": {
                "operation": "narrow_preconditions", "catalog_entry_id": entry_id,
                "previous_preconditions": previous, "added_preconditions": added,
                "updated_preconditions": revised["preconditions"],
                "reviewer": reviewer, "policy_version": policy_version,
                "review_ref": review_ref, "validation_ref": validation_ref,
                "validation_scope": "retrieval_gate_software_regression",
                "reason_codes": reason_codes,
            }})


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--design-catalog", type=Path, default=DEFAULT_CATALOGS[0])
    parser.add_argument("--error-catalog", type=Path, default=DEFAULT_CATALOGS[1])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("inspect", help="validate catalogs and print the frozen snapshot")
    publish = commands.add_parser(
        "publish-reviewed", help="publish one externally reviewed promoted entry")
    publish.add_argument("--entry", type=Path, required=True)
    publish.add_argument("--evaluation-ref", required=True)
    publish.add_argument("--evidence-ref", action="append", required=True)
    publish.add_argument("--candidate-id", required=True)
    narrow = commands.add_parser(
        "narrow-preconditions", help="add reviewed hard conditions to an existing design entry")
    narrow.add_argument("--entry-id", required=True)
    narrow.add_argument("--add-precondition", action="append", required=True)
    narrow.add_argument("--review-ref", required=True)
    narrow.add_argument("--validation-ref", required=True)
    for command in (publish, narrow):
        command.add_argument("--expected-parent", required=True)
        command.add_argument("--reviewer", required=True)
        command.add_argument("--policy-version", required=True)
        command.add_argument("--reason-code", action="append", required=True)
        command.add_argument("--history-root", type=Path, required=True)
        command.add_argument("--result", type=Path, required=True)
    return parser


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    sources = (args.design_catalog, args.error_catalog)
    try:
        if args.command == "inspect":
            result = inspect_catalogs(sources)
        elif args.command == "narrow-preconditions":
            result = narrow_preconditions(
                args.entry_id, add_preconditions=args.add_precondition,
                expected_parent_hash=args.expected_parent, reviewer=args.reviewer,
                policy_version=args.policy_version, review_ref=args.review_ref,
                validation_ref=args.validation_ref, reason_codes=args.reason_code,
                history_root=args.history_root, result_path=args.result, sources=sources)
        else:
            entry = json.loads(args.entry.read_text(encoding="utf-8"))
            result = publish_reviewed_entry(
                entry, expected_parent_hash=args.expected_parent,
                reviewer=args.reviewer, policy_version=args.policy_version,
                evaluation_ref=args.evaluation_ref, evidence_refs=args.evidence_ref,
                candidate_id=args.candidate_id, reason_codes=args.reason_code,
                history_root=args.history_root, sources=sources,
                result_path=args.result)
    except (OSError, ValueError, TypeError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "blocked", "error": type(exc).__name__,
                          "message": str(exc)}, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
