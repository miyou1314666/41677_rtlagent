"""Validated, immutable runtime experience catalog snapshots.

Active solves only read these catalogs. Shared-catalog publication is an
explicit out-of-band maintenance operation implemented under ``scripts``.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re


_SKILL_ROOT = Path(__file__).resolve().parents[2] / "skill"
DEFAULT_DESIGN_CATALOG = (
    _SKILL_ROOT / "rtl-design-memory-retrieval" / "experiences" / "lessons.json"
)
DEFAULT_ERROR_CATALOG = (
    _SKILL_ROOT / "rtl-error-memory-retrieval" / "experiences" / "lessons.json"
)
DEFAULT_CATALOGS = (DEFAULT_DESIGN_CATALOG, DEFAULT_ERROR_CATALOG)

_KINDS = ("design_pattern", "error_lesson")
_ID = re.compile(r"[a-z0-9][a-z0-9._-]*\Z")
_SHA256 = re.compile(r"sha256:[0-9a-f]{64}\Z")


class ExperienceCatalogError(ValueError):
    """A shared runtime catalog does not satisfy the promoted-entry contract."""


def _text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ExperienceCatalogError(f"{field} must be a nonempty string")
    return value


def _text_list(value, field: str, *, nonempty: bool = False) -> list[str]:
    if not isinstance(value, list) or any(
            not isinstance(item, str) or not item.strip() for item in value):
        raise ExperienceCatalogError(f"{field} must be a list of nonempty strings")
    if nonempty and not value:
        raise ExperienceCatalogError(f"{field} must not be empty")
    return value


def validate_catalog_entry(entry: dict, *, expected_kind: str | None = None) -> None:
    """Validate one runtime-visible, already promoted catalog entry."""
    if not isinstance(entry, dict):
        raise ExperienceCatalogError("catalog entries must be objects")
    identifier = _text(entry.get("id"), "entry.id")
    if not _ID.fullmatch(identifier):
        raise ExperienceCatalogError(
            "entry.id must use lowercase ASCII letters, digits, dots, underscores or hyphens")
    kind = entry.get("kind")
    if kind not in _KINDS:
        raise ExperienceCatalogError("entry.kind must be design_pattern or error_lesson")
    if expected_kind is not None and kind != expected_kind:
        raise ExperienceCatalogError(
            f"{identifier} has kind {kind}, expected {expected_kind}")
    if entry.get("trust_state") != "promoted":
        raise ExperienceCatalogError(
            f"{identifier} is not promoted; candidate and verified entries stay outside shared catalogs")

    _text_list(entry.get("applicability"), f"{identifier}.applicability", nonempty=True)
    _text_list(entry.get("limitations"), f"{identifier}.limitations")
    _text_list(entry.get("verification_scope"), f"{identifier}.verification_scope",
               nonempty=True)

    evidence = entry.get("evidence")
    if not isinstance(evidence, dict):
        raise ExperienceCatalogError(f"{identifier}.evidence must be an object")
    source_hashes = _text_list(
        evidence.get("source_hashes"), f"{identifier}.evidence.source_hashes", nonempty=True)
    if any(not _SHA256.fullmatch(value) for value in source_hashes):
        raise ExperienceCatalogError(
            f"{identifier}.evidence.source_hashes must contain sha256:<64 lowercase hex>")
    _text_list(evidence.get("evidence_refs"),
               f"{identifier}.evidence.evidence_refs", nonempty=True)

    promotion = entry.get("promotion")
    if not isinstance(promotion, dict):
        raise ExperienceCatalogError(f"{identifier}.promotion must be an object")
    _text(promotion.get("reviewer"), f"{identifier}.promotion.reviewer")
    _text(promotion.get("policy_version"), f"{identifier}.promotion.policy_version")
    _text(promotion.get("evaluation_ref"), f"{identifier}.promotion.evaluation_ref")

    patterns = entry.get("required_patterns", [])
    _text_list(patterns, f"{identifier}.required_patterns")
    for pattern in patterns:
        try:
            re.compile(pattern)
        except re.error as error:
            raise ExperienceCatalogError(f"{identifier}: invalid required pattern") from error

    if kind == "design_pattern":
        _text_list(entry.get("features"), f"{identifier}.features", nonempty=True)
        _text_list(entry.get("preconditions"), f"{identifier}.preconditions")
        _text(entry.get("design_decision"), f"{identifier}.design_decision")
        _text(entry.get("rationale"), f"{identifier}.rationale")
        _text_list(entry.get("invariants"), f"{identifier}.invariants", nonempty=True)
        for field in ("alternatives", "tradeoffs", "avoid_when"):
            _text_list(entry.get(field), f"{identifier}.{field}")
    else:
        codes = _text_list(entry.get("diagnostic_codes"),
                           f"{identifier}.diagnostic_codes")
        phrases = _text_list(entry.get("stable_phrases"),
                             f"{identifier}.stable_phrases")
        if not any(len(value) >= 8 for value in (*codes, *phrases)):
            raise ExperienceCatalogError(
                f"{identifier} needs a diagnostic code or stable phrase of at least 8 characters")
        _text(entry.get("cause"), f"{identifier}.cause")
        _text_list(entry.get("actions"), f"{identifier}.actions", nonempty=True)
        _text_list(entry.get("counterindications"), f"{identifier}.counterindications")
        conditions = entry.get("match_conditions")
        if not isinstance(conditions, dict):
            raise ExperienceCatalogError(
                f"{identifier}.match_conditions must be an object")
        for field in ("stages", "tools", "languages", "rtl_constructs"):
            values = _text_list(
                conditions.get(field), f"{identifier}.match_conditions.{field}",
                nonempty=True)
            if any(not _ID.fullmatch(value) for value in values):
                raise ExperienceCatalogError(
                    f"{identifier}.match_conditions.{field} must contain normalized tokens")
        versions = _text_list(
            conditions.get("tool_versions"),
            f"{identifier}.match_conditions.tool_versions")
        if any(not _ID.fullmatch(value) for value in versions):
            raise ExperienceCatalogError(
                f"{identifier}.match_conditions.tool_versions must contain normalized versions")


def validate_catalog_document(value: dict, *, expected_kind: str | None = None) -> None:
    """Validate one source document without mutating it."""
    if (not isinstance(value, dict)
            or isinstance(value.get("schema_version"), bool)
            or value.get("schema_version") != 1):
        raise ExperienceCatalogError("catalog schema_version must be 1")
    lessons = value.get("lessons")
    if not isinstance(lessons, list):
        raise ExperienceCatalogError("catalog must contain a lessons array")
    seen: set[str] = set()
    for entry in lessons:
        validate_catalog_entry(entry, expected_kind=expected_kind)
        if entry["id"] in seen:
            raise ExperienceCatalogError(f"duplicate experience id: {entry['id']}")
        seen.add(entry["id"])


def encode_catalog_document(value: dict, *, expected_kind: str | None = None) -> bytes:
    """Return deterministic UTF-8 bytes after validating a catalog document."""
    validate_catalog_document(value, expected_kind=expected_kind)
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def catalog_snapshot(path: Path | tuple[Path, ...]) -> tuple[dict, dict]:
    """Read and freeze a coherent promoted-only view of configured catalogs."""
    paths = path if isinstance(path, tuple) else (path,)
    if not paths:
        raise ExperienceCatalogError("at least one experience catalog is required")
    resolved = tuple(Path(source) for source in paths)
    contents = [source.read_bytes() for source in resolved]
    values = [json.loads(data) for data in contents]
    expected_kinds = _KINDS if len(values) == 2 else (None,) * len(values)
    for value, expected_kind in zip(values, expected_kinds, strict=True):
        validate_catalog_document(value, expected_kind=expected_kind)

    lessons = [entry for value in values for entry in value["lessons"]]
    ids = [entry["id"] for entry in lessons]
    if len(ids) != len(set(ids)):
        raise ExperienceCatalogError("experience catalog IDs must be unique across sources")

    # Length framing binds every configured source and avoids ambiguous byte
    # concatenation. It also keeps empty catalogs in the snapshot identity.
    data = (contents[0] if len(contents) == 1 else
            b"fodex-experience-catalogs-v2\0" + b"".join(
                len(content).to_bytes(8, "big") + content for content in contents))
    digest = hashlib.sha256(data).hexdigest()
    counts = {kind: sum(entry["kind"] == kind for entry in lessons) for kind in _KINDS}
    return {"schema_version": 1, "lessons": lessons}, {
        "snapshot_id": f"sha256:{digest[:16]}",
        "catalog_hash": f"sha256:{digest}",
        "empty": not lessons,
        "promoted_entry_count": len(lessons),
        "counts": counts,
        "source_hashes": ["sha256:" + hashlib.sha256(content).hexdigest()
                          for content in contents],
    }
