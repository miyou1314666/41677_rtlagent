"""Check local links in the maintained foundation guides."""

from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
GUIDES = (
    "AGENTS.md", "README.md", "adapter/README.md", "docs/architecture.md",
    "docs/container.md", "docs/generation-budget.md", "serve/README.md", "model/MODEL.md", "skill/README.md",
    "docs/migration-plan.md", "docs/fusion-record.md", "docs/skills.md", "docs/vivado-tools.md",
    "docs/baseline.md", "docs/团队工作路线.md", "docs/开发环境安装说明.md",
    "docs/运行产物结构.md", "docs/WSL调用Windows-Vivado.md",
    "docs/Git使用与协作流程.md", "examples/wsl-validation/README.md",
    "skill/rtl-solving-workflow/SKILL.md",
    "skill/rtl-run-initialization/SKILL.md",
    "skill/rtl-design-memory-retrieval/SKILL.md",
    "skill/rtl-candidate-generation/SKILL.md", "skill/rtl-static-check/SKILL.md",
    "skill/rtl-vivado-verification/SKILL.md", "skill/rtl-error-memory-retrieval/SKILL.md",
    "skill/rtl-candidate-repair/SKILL.md", "skill/rtl-candidate-selection/SKILL.md",
    "skill/rtl-experience-extraction/SKILL.md", "skill/rtl-experience-promotion/SKILL.md",
    "skill/rtl-problem-decomposition/SKILL.md", "docs/runtime-experience-policy.md",
    "docs/testbench-tool.md", "docs/rtl-repair-tool.md",
)


def main():
    errors = []
    guides = tuple(dict.fromkeys((*GUIDES, "docs/runtime-skill-loading.md",
                                 *(path.relative_to(ROOT).as_posix()
                                   for path in sorted((ROOT / "skill").glob("*/SKILL.md"))))))
    for name in guides:
        path = ROOT / name
        for link in re.findall(r"\]\(([^)]+)\)", path.read_text(encoding="utf-8")):
            target = link.split("#", 1)[0]
            if not target or "://" in target or target.startswith("mailto:"):
                continue
            if "evidence/" in target:
                continue  # Dated, deliberately ignored machine-local artifacts.
            if not (path.parent / target).exists():
                errors.append(f"{name}: {link}")
    for error in errors:
        print(error)
    print(f"Checked {len(guides)} guides; {len(errors)} broken local links")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
