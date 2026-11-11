"""Application boundary for delivery snapshots; publication never changes execution status."""
from pathlib import Path

from fodex_trylo.config import Config
from fodex_trylo.store import Store


def publish_result(config: Config, store: Store, identifier: str) -> Path | None:
    from fodex_trylo.results import ResultPublisher

    row = store.get(identifier)
    if row["status"] not in ("completed", "failed", "timed_out"):
        raise ValueError("Only terminal tasks can be published")
    try:
        # A successful delivery keeps its location even if defaults later change.
        root = Path(row["result_dir"]).parent if row["result_dir"] else (
            config.results_root or config.runtime_root / "results")
        publisher = ResultPublisher(root, root / ".publish.lock")
        directory = publisher.publish(row, store.root / identifier)
        store.record_publication(identifier, directory)
        return directory
    except (OSError, ValueError, RuntimeError) as error:
        # Keep failures in publication metadata; never retry or relabel the engine task.
        store.record_publication(identifier, None, f"{type(error).__name__}: {error}")
        return None
