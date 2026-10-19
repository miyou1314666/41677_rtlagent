"""Check a completed output without making candidate-selection decisions."""

import hashlib
import json
from pathlib import Path

from agent.run.workspace import Workspace


def published_selection(output: Workspace, archive_path: Path | None) -> dict | None:
    """A selection record is committed only when this run's output hash matches."""
    if archive_path is None:
        return None
    try:
        archive_path = Path(archive_path).resolve()
        if archive_path.parent != output.path("runs"):
            return None
        record_path = (archive_path / "final/selection-record.json").resolve()
        if not record_path.is_relative_to(archive_path):
            return None
        record = json.loads(record_path.read_text(encoding="utf-8"))
        publication = record.get("publication", {})
        digest = hashlib.sha256(output.path("solution.v").read_bytes()).hexdigest()
        if (record.get("status") in ("published", "published_empty")
                and publication.get("output_ref") == "solution.v"
                and publication.get("output_hash") == "sha256:" + digest):
            return record
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    return None
