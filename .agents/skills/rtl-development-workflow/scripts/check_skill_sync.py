"""Fail when project skills changed without workflow routing review."""

import hashlib
import json
from pathlib import Path
import re
import sys


WORKFLOW_DIR = Path(__file__).resolve().parents[1]
SKILL_ROOT = WORKFLOW_DIR.parent
WORKFLOW_SKILL = WORKFLOW_DIR / "SKILL.md"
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
        relative = skill_file.relative_to(SKILL_ROOT).as_posix()
        actual[relative] = digest(skill_file)

    for path in sorted(actual.keys() - expected.keys()):
        errors.append(f"new project skill is not reviewed by workflow: {path}")
    for path in sorted(expected.keys() - actual.keys()):
        errors.append(f"registered project skill is missing: {path}")
    workflow_path = WORKFLOW_SKILL.relative_to(SKILL_ROOT).as_posix()
    workflow = WORKFLOW_SKILL.read_text(encoding="utf-8")
    for path in sorted(actual.keys() & expected.keys()):
        if actual[path] != str(expected[path].get("sha256", "")).lower():
            errors.append(f"project skill changed; review workflow and update registry: {path}")
        name = expected[path].get("name")
        route = expected[path].get("route")
        if route not in ("coordinator", "rtl-workflow", "independent"):
            errors.append(f"invalid skill route: {path}")
        elif path == workflow_path and route != "coordinator":
            errors.append(f"workflow skill must use coordinator route: {path}")
        elif path != workflow_path and route == "coordinator":
            errors.append(f"only the workflow skill may use coordinator route: {path}")
        elif route == "rtl-workflow" and (not name or name not in workflow):
            errors.append(f"RTL workflow does not route registered skill: {name!r}")
        if not expected[path].get("routing_review"):
            errors.append(f"routing review is missing: {path}")

    for markdown in sorted(SKILL_ROOT.rglob("*.md")):
        for link in re.findall(r"\]\(([^)]+)\)", markdown.read_text(encoding="utf-8")):
            target = link.split("#", 1)[0]
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            if not (markdown.parent / target).exists():
                errors.append(f"broken skill link: {markdown.relative_to(SKILL_ROOT)} -> {link}")

    if errors:
        print("Skill synchronization check failed:")
        for error in errors:
            print(f"- {error}")
        print("Review audience, route and links, then update the coding-skill registry.")
        return 1

    coordinators = sum(entry.get("route") == "coordinator" for entry in entries)
    print(f"Skill synchronization check passed: {len(actual)} coding skills "
          f"reviewed ({coordinators} coordinator plus {len(actual) - coordinators} routed skills).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
