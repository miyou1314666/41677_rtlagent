# Skill Ownership

## Two audiences

Repository coding agents develop Fodex. The competition agent generates RTL for
an input problem. Their instructions have different consumers and release scopes.

| Set | Target location | Reader | Content |
| --- | --- | --- | --- |
| Coding skills | `.agents/skills/` | Coding agent: route from compact metadata, then read the selected skill bodies | Git, implementation, developer validation, diagnostics and maintenance |
| Competition skills | `skill/` | Solving runtime: select relevant domain content | RTL requirements, reusable design/repair knowledge and applicable tool guidance |

Environment-provided coding skills follow the host's discovery and applicability
rules. They are not files to copy into the contest skill package. Reading a team
coding skill does not activate every command or cause a Git/docs task to run RTL.

## Current inventory

All ten existing SKILL.md files are **developer-facing procedures at legacy
locations**. Use `skill-router` to select only the applicable domain and current
stage skill until they are moved. Do not glob this directory into either a coding
context or a competition prompt. Their links and commands still refer to the
existing implementation; new code follows [the architecture](architecture.md).

| Existing skill | Developer purpose | Runtime material, if any |
| --- | --- | --- |
| [skill-router](../skill/skill-router/SKILL.md) | Select coding skills from compact route metadata | None; it is not the competition runtime selector |
| [git-commit-conventions](../skill/git-commit-conventions/SKILL.md) | Branches and atomic commits | None |
| [git-review-merge-reminders](../skill/git-review-merge-reminders/SKILL.md) | PR preparation and merge handoff | None |
| [rtl-development-workflow](../skill/rtl-development-workflow/SKILL.md) | Coordinate developer RTL work | Do not use as the competition controller |
| [rtl-requirements-fidelity](../skill/rtl-requirements-fidelity/SKILL.md) | Trace requirements and review repairs | Curate RTL principles separately from interactive developer acceptance |
| [verilog-error-memory](../skill/verilog-error-memory/SKILL.md) | Diagnose failures and maintain evidence | Review lessons individually; developer incident procedures are excluded |
| [vivado-verify](../skill/vivado-verify/SKILL.md) | Execute and interpret developer verification | Tool evidence semantics can inform runtime tools; CLI/GUI/closeout steps are not a runtime policy |
| [vivado-error-repair-loop](../skill/vivado-error-repair-loop/SKILL.md) | Bounded developer repair | Runtime retries are owned by the solve budget, not this developer workflow |
| [verification-plots](../skill/verification-plots/SKILL.md) | Inspect archived evidence | No automatic plotting in the solving loop |
| [vivado-schematic-export](../skill/vivado-schematic-export/SKILL.md) | Export developer GUI diagrams | No GUI requirement for solving |

The JSON catalog at `skill/verilog-error-memory/references/error-memory.json`
is a separate data asset: `agent/error_memory.py` reads it directly. Moving the
SKILL.md must not silently relocate or delete this catalog. Inspect its consumers,
split developer experience from runtime lessons, and update imports/paths and
tests in the same migration. Historical evidence keeps its original provenance.

## Maintenance during migration

The current registry and checker are still located under
`skill/rtl-development-workflow/`. They inventory legacy developer files, while
`skill/skill-router/references/skill-routes.json` selects applicable coding
procedures from compact metadata. None of these files selects competition runtime
skills. Keep their path/hash checks consistent until the coding-skill migration
replaces this arrangement. Run from the repository root:

```sh
python3 -B skill/rtl-development-workflow/scripts/check_skill_sync.py
```

A changed hash and a nonempty review string show that files were accounted for,
not that a workflow is correct. Review audience, triggers, links and execution
conditions. Git procedure changes do not require changing RTL execution stages.
Changes affecting stage order, handoffs or evidence do require workflow updates.

The migration must give each set its own ownership and checks, remove global
`skill/*/SKILL.md` assumptions, and keep runtime discovery out of coding workflows.
No loader or directory migration is claimed by this document.
