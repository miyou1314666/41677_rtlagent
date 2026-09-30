"""Fail when project skills changed without workflow routing review."""

import hashlib
import json
from pathlib import Path
import sys


WORKFLOW_DIR = Path(__file__).resolve().parents[1]
SKILL_ROOT = WORKFLOW_DIR.parent
REGISTRY = WORKFLOW_DIR / "references" / "project-skill-registry.json"


def digest(path):
    content = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(content).hexdigest()


def main():
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    entries = registry.get("skills", [])
    expected = {}
    errors = []

    for entry in entries:
        path = entry.get("path")
        if not path or path in expected:
            errors.append(f"invalid or duplicate registry path: {path!r}")
            continue
        expected[path] = entry

    actual = {}
    for skill_file in sorted(SKILL_ROOT.glob("*/SKILL.md")):
        if skill_file.parent == WORKFLOW_DIR:
            continue
        relative = skill_file.relative_to(SKILL_ROOT).as_posix()
        actual[relative] = digest(skill_file)

    for path in sorted(actual.keys() - expected.keys()):
        errors.append(f"new project skill is not reviewed by workflow: {path}")
    for path in sorted(expected.keys() - actual.keys()):
        errors.append(f"registered project skill is missing: {path}")
    for path in sorted(actual.keys() & expected.keys()):
        if actual[path] != str(expected[path].get("sha256", "")).lower():
            errors.append(f"project skill changed; review workflow and update registry: {path}")
        name = expected[path].get("name")
        if not name or name not in (WORKFLOW_DIR / "SKILL.md").read_text(encoding="utf-8"):
            errors.append(f"workflow does not route registered skill: {name!r}")
        if not expected[path].get("routing_review"):
            errors.append(f"routing review is missing: {path}")

    if errors:
        print("Skill synchronization check failed:")
        for error in errors:
            print(f"- {error}")
        print("Read the changed skill, update rtl-development-workflow/SKILL.md, then update its registry hash.")
        return 1

    print(f"Skill synchronization check passed: {len(actual)} project skills reviewed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
