"""Validate project skill integrity and compact routing metadata."""

import hashlib
import json
from pathlib import Path
import re


WORKFLOW_DIR = Path(__file__).resolve().parents[1]
SKILL_ROOT = WORKFLOW_DIR.parent
REGISTRY = WORKFLOW_DIR / "references" / "project-skill-registry.json"
ROUTES = SKILL_ROOT / "skill-router" / "references" / "skill-routes.json"
ROUTER_PATH = "skill/skill-router/SKILL.md"
ROUTE_FIELDS = {"name", "trigger", "exclude", "path"}
BROAD_TRIGGER_PHRASES = (
    "1%",
    "可能相关",
    "任何相关任务",
    "any related task",
    "possibly relevant",
)


def digest(path):
    content = path.read_bytes().replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    return hashlib.sha256(content).hexdigest()


def frontmatter_name(path):
    text = path.read_text(encoding="utf-8")
    match = re.search(r"(?m)^name:\s*['\"]?([^'\"\r\n]+)", text)
    return match.group(1).strip() if match else None


def project_skill_files():
    return {
        f"skill/{path.relative_to(SKILL_ROOT).as_posix()}": path
        for path in sorted(SKILL_ROOT.glob("*/SKILL.md"))
    }


def validate_routes(skill_files):
    errors = []
    try:
        document = json.loads(ROUTES.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return [f"cannot read compact route metadata: {exc}"]

    entries = document.get("routes", [])
    seen_names = set()
    seen_paths = set()

    for index, entry in enumerate(entries):
        label = f"route[{index}]"
        if not isinstance(entry, dict) or set(entry) != ROUTE_FIELDS:
            errors.append(
                f"{label} must contain exactly name, trigger, exclude, and path"
            )
            continue

        name = entry["name"]
        path = entry["path"]
        trigger = entry["trigger"]
        exclusion = entry["exclude"]

        if not isinstance(name, str) or not name.strip() or name in seen_names:
            errors.append(f"{label} has an invalid or duplicate name: {name!r}")
        else:
            seen_names.add(name)

        if not isinstance(path, str) or path in seen_paths:
            errors.append(f"{label} has an invalid or duplicate path: {path!r}")
        else:
            seen_paths.add(path)

        for field, value in (("trigger", trigger), ("exclude", exclusion)):
            if not isinstance(value, str) or not value.strip():
                errors.append(f"{label}.{field} must be a nonempty string")

        trigger_text = trigger.casefold() if isinstance(trigger, str) else ""
        for phrase in BROAD_TRIGGER_PHRASES:
            if phrase.casefold() in trigger_text:
                errors.append(f"{label}.trigger contains broad phrase: {phrase!r}")

        skill_file = skill_files.get(path)
        if skill_file is None:
            errors.append(f"{label} points to a missing project skill: {path!r}")
        elif frontmatter_name(skill_file) != name:
            errors.append(
                f"{label} name does not match {path}: "
                f"{name!r} != {frontmatter_name(skill_file)!r}"
            )

    expected_routes = set(skill_files) - {ROUTER_PATH}
    for path in sorted(expected_routes - seen_paths):
        errors.append(f"project skill has no compact route: {path}")
    for path in sorted(seen_paths - expected_routes):
        errors.append(f"compact route is not a routable project skill: {path}")

    route_by_name = {
        entry.get("name"): entry
        for entry in entries
        if isinstance(entry, dict) and entry.get("name")
    }
    plot_exclusions = route_by_name.get("verification-plots", {}).get(
        "exclude", ""
    ).casefold()
    schematic_exclusions = route_by_name.get("vivado-schematic-export", {}).get(
        "exclude", ""
    ).casefold()
    if "schematic" not in plot_exclusions:
        errors.append("verification-plots must exclude schematic requests")
    if not any(term in schematic_exclusions for term in ("waveform", "primitive-count")):
        errors.append("vivado-schematic-export must exclude plot requests")

    for name in (
        "rtl-requirements-fidelity",
        "vivado-verify",
        "verilog-error-memory",
    ):
        exclusion = route_by_name.get(name, {}).get("exclude", "").casefold()
        if "repair" not in exclusion:
            errors.append(
                f"{name} must exclude the retained-failure repair route"
            )

    repair_path = "skill/vivado-error-repair-loop/SKILL.md"
    repair_file = skill_files.get(repair_path)
    if repair_file is not None:
        repair_text = repair_file.read_text(encoding="utf-8")
        sibling_links = re.findall(
            r"\]\(\.\./[^)]+/SKILL\.md(?:#[^)]+)?\)", repair_text
        )
        if sibling_links:
            errors.append(
                "vivado-error-repair-loop must be self-contained; "
                f"remove sibling skill links: {', '.join(sibling_links)}"
            )

    return errors


def validate_registry(skill_files):
    errors = []
    registry = json.loads(REGISTRY.read_text(encoding="utf-8"))
    entries = registry.get("skills", [])
    expected = {}

    for entry in entries:
        path = entry.get("path")
        if not path or path in expected:
            errors.append(f"invalid or duplicate registry path: {path!r}")
            continue
        expected[path] = entry

    actual = {
        path.removeprefix("skill/"): digest(skill_file)
        for path, skill_file in skill_files.items()
    }

    for path in sorted(actual.keys() - expected.keys()):
        errors.append(f"new project skill is not reviewed: {path}")
    for path in sorted(expected.keys() - actual.keys()):
        errors.append(f"registered project skill is missing: {path}")
    for path in sorted(actual.keys() & expected.keys()):
        if actual[path] != str(expected[path].get("sha256", "")).lower():
            errors.append(f"project skill changed; update registry hash: {path}")
        if not expected[path].get("routing_review"):
            errors.append(f"routing review is missing: {path}")

    return errors, len(actual)


def main():
    skill_files = project_skill_files()
    errors = validate_routes(skill_files)
    registry_errors, reviewed_count = validate_registry(skill_files)
    errors.extend(registry_errors)

    if errors:
        print("Skill synchronization check failed:")
        for error in errors:
            print(f"- {error}")
        print(
            "Update compact routes, review affected workflow handoffs, "
            "then update the project skill registry."
        )
        return 1

    routed_count = len(skill_files) - 1
    print(
        "Skill synchronization check passed: "
        f"{routed_count} routes and {reviewed_count} skill hashes reviewed."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
