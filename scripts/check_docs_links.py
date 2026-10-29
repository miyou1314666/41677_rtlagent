"""Check local links in the maintained foundation guides."""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
GUIDES = ("README.md", "REPORT.md", "serve/README.md", "model/MODEL.md", "skill/README.md")


def main():
    errors = []
    guides = tuple(dict.fromkeys((*GUIDES,
                                 *(path.relative_to(ROOT).as_posix()
                                   for path in sorted((ROOT / "skill").rglob("*.md"))))))
    for name in guides:
        path = ROOT / name
        if not path.is_file():
            errors.append(f"{name}: document is missing")
            continue
        for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            target = link.split("#", 1)[0]
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            if not (path.parent / target).exists():
                errors.append(f"{name}: {link}")
    for error in errors:
        print(error)
    print(f"Checked {len(guides)} guides; {len(errors)} broken local links")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
