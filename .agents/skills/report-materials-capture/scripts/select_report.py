"""Select the current contributor's report from the effective Git identity."""

import argparse
import json
from pathlib import Path
import subprocess
import sys


SKILL_DIR = Path(__file__).resolve().parents[1]
MAPPING_FILE = SKILL_DIR / "references" / "contributors.json"


def normalize(value):
    return value.strip().casefold()


def git_config(repo_root, key):
    result = subprocess.run(
        ["git", "config", "--get", key],
        cwd=repo_root,
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if result.returncode == 1:
        return ""
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or f"git config failed for {key}")
    return result.stdout.strip()


def find_repo_root():
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        text=True,
        encoding="utf-8",
        errors="replace",
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(result.stderr.strip() or "not inside a Git repository")
    return Path(result.stdout.strip()).resolve()


def emit(status, **fields):
    print(json.dumps({"status": status, **fields}, ensure_ascii=False, sort_keys=True))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", help="override Git user.name for deterministic checking")
    parser.add_argument("--email", help="override Git user.email for deterministic checking")
    args = parser.parse_args()

    try:
        repo_root = find_repo_root()
        mapping = json.loads(MAPPING_FILE.read_text(encoding="utf-8"))
        contributors = mapping.get("contributors", [])
        name = args.name if args.name is not None else git_config(repo_root, "user.name")
        email = args.email if args.email is not None else git_config(repo_root, "user.email")
    except (OSError, RuntimeError, ValueError, json.JSONDecodeError) as exc:
        emit("error", reason=str(exc))
        return 2

    if not name and not email:
        emit("unconfigured", reason="effective Git user.name and user.email are empty")
        return 2
    if mapping.get("schema_version") != 1 or not isinstance(contributors, list):
        emit("error", reason="unsupported contributor mapping schema")
        return 2

    normalized_name = normalize(name)
    normalized_email = normalize(email)
    matches = []
    seen_ids = set()

    for contributor in contributors:
        if not isinstance(contributor, dict):
            emit("error", reason="each contributor mapping must be an object")
            return 2
        contributor_id = contributor.get("id")
        if not contributor_id or contributor_id in seen_ids:
            emit("error", reason="contributor ids must be present and unique")
            return 2
        seen_ids.add(contributor_id)

        matched_by = []
        raw_names = contributor.get("git_names", [])
        raw_emails = contributor.get("git_emails", [])
        if not isinstance(raw_names, list) or not isinstance(raw_emails, list):
            emit("error", reason="Git identity aliases must be arrays")
            return 2
        if not all(isinstance(item, str) for item in [*raw_names, *raw_emails]):
            emit("error", reason="Git identity aliases must be strings")
            return 2
        names = {normalize(item) for item in raw_names}
        emails = {normalize(item) for item in raw_emails}
        if normalized_name and normalized_name in names:
            matched_by.append("name")
        if normalized_email and normalized_email in emails:
            matched_by.append("email")
        if matched_by:
            matches.append((contributor, matched_by))

    if not matches:
        emit("unmatched", reason="effective Git identity is not registered")
        return 2
    if len(matches) != 1:
        emit(
            "ambiguous",
            contributors=sorted(item[0]["id"] for item in matches),
            reason="effective Git identity resolves to multiple contributors",
        )
        return 2

    contributor, matched_by = matches[0]
    report_value = contributor.get("report", "")
    if not isinstance(report_value, str) or not report_value:
        emit("error", reason="mapped report path must be a nonempty string")
        return 2
    report_path = (repo_root / report_value).resolve()
    report_root = (repo_root / "docs" / "report-materials").resolve()
    try:
        report_path.relative_to(report_root)
        relative_report = report_path.relative_to(repo_root).as_posix()
    except ValueError:
        emit("error", reason="mapped report is outside docs/report-materials")
        return 2
    if not report_path.is_file():
        emit("error", reason=f"mapped report does not exist: {relative_report}")
        return 2

    emit(
        "matched",
        contributor=contributor["id"],
        matched_by=matched_by,
        report_path=relative_report,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
