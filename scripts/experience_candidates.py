"""Inspect or re-collect Fodex's centralized experience candidate catalog."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

if not __package__:
    repository = str(Path(__file__).resolve().parents[1])
    environment = dict(os.environ)
    inherited = environment.get("PYTHONPATH")
    environment["PYTHONPATH"] = (
        repository + (os.pathsep + inherited if inherited else ""))
    os.execve(sys.executable, [
        sys.executable, "-B", "-m", "scripts.experience_candidates", *sys.argv[1:]
    ], environment)

from agent.run.experience_review import (
    CandidateStoreError,
    DEFAULT_REVIEW_ROOT,
    collect_batch_candidates,
    inspect_candidate_store,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    collect = commands.add_parser("collect", help="collect one batch into the review catalog")
    collect.add_argument("--batch-output", type=Path, required=True)
    collect.add_argument("--review-root", type=Path, default=DEFAULT_REVIEW_ROOT)
    inspect = commands.add_parser("inspect", help="validate and summarize the review catalog")
    inspect.add_argument("--review-root", type=Path, default=DEFAULT_REVIEW_ROOT)
    return parser


def main(argv=None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.command == "collect":
            result = collect_batch_candidates(args.batch_output, args.review_root)
        else:
            result = inspect_candidate_store(args.review_root)
    except (CandidateStoreError, OSError, TypeError) as exc:
        print(json.dumps({
            "schema_version": 1,
            "status": "blocked",
            "error": type(exc).__name__,
            "message": str(exc),
        }, ensure_ascii=False))
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
