# Skill Ownership

Repository coding agents read the nine procedures under `.agents/skills/` and
execute only those relevant to their task. The competition agent's read-only RTL
knowledge belongs under `skill/`; it must never scan `.agents/skills/` or load Git,
regression, incident-audit, or contributor instructions into a solve prompt.

| Coding skill | Purpose |
| --- | --- |
| [git-commit-conventions](../.agents/skills/git-commit-conventions/SKILL.md) | Branch and commit procedure |
| [git-review-merge-reminders](../.agents/skills/git-review-merge-reminders/SKILL.md) | PR and merge handoff |
| [rtl-development-workflow](../.agents/skills/rtl-development-workflow/SKILL.md) | Developer RTL stage routing |
| [rtl-requirements-fidelity](../.agents/skills/rtl-requirements-fidelity/SKILL.md) | Requirement and evidence review |
| [verilog-error-memory](../.agents/skills/verilog-error-memory/SKILL.md) | Developer diagnosis and incident procedure |
| [vivado-verify](../.agents/skills/vivado-verify/SKILL.md) | Developer Vivado verification |
| [vivado-error-repair-loop](../.agents/skills/vivado-error-repair-loop/SKILL.md) | Bounded developer repair |
| [verification-plots](../.agents/skills/verification-plots/SKILL.md) | Archived waveform and resource plots |
| [vivado-schematic-export](../.agents/skills/vivado-schematic-export/SKILL.md) | GUI schematic export |

The original fourteen-entry catalog remains at
[developer experience](../.agents/skills/verilog-error-memory/references/error-memory.json).
Its verification fields retain dated evidence and original local paths; those
paths do not prescribe current output directories. The separate
[runtime lessons](../skill/rtl-knowledge/lessons.json) contain eight reviewed RTL
and tool-diagnostic entries without contributor commands.
`agent.context.prompts.matched_lessons` reads this curated catalog for repair
prompts and requires explicit verified status and a nonempty evidence basis.
The loader never reads the developer catalog or coding skills. Task failure
evidence stays in each run; updating shared knowledge requires deliberate review.

Developer incident records and regression logs use `FODEX_INCIDENTS_DIR` outside
the source tree. `scripts.incident_memory` reads and writes developer records;
`scripts.closeout` audits those records and explicitly selected developer runs.
The core Vivado flow does not import either module. `scripts.vivado_verify`
adds developer incident capture to the core CLI. The retained
`agent.vivado_agent` entry executes the deterministic flow without creating a
global developer incident from every failed candidate.

After a coding-skill change, review the changed procedure's audience, links and
route. Run the coding-skill checker from the repository root:

```sh
python3 -B .agents/skills/rtl-development-workflow/scripts/check_skill_sync.py
```

The checker verifies the registry, route labels, hashes and local Markdown links.
A successful check cannot establish that a procedure's instructions are correct.
