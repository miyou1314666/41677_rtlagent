# Skill Ownership

Repository coding agents read the nine procedures under `.agents/skills/` and
execute only those relevant to their task. Competition runtime workflow and
read-only RTL knowledge belong under `skill/`; the runtime must never scan
`.agents/skills/` or load Git, regression, incident-audit, or contributor
instructions into a solve prompt.

## Competition Runtime Skill And Knowledge

[RTL solving workflow](../skill/rtl-solving-workflow/SKILL.md) is the coordinator
for the intended competition lifecycle. It owns stage order, handoffs,
transitions, deadline-aware stopping and completion reporting; detailed stage
rules belong to these runtime Skills:

| Phase | Runtime Skill | Responsibility |
| --- | --- | --- |
| 0 | [run initialization](../skill/rtl-run-initialization/SKILL.md) | Freeze sources, limits, capabilities, storage and one read-only knowledge snapshot into `SolveState` |
| 1 | [problem decomposition](../skill/rtl-problem-decomposition/SKILL.md) | Produce traceable, implementation-neutral `ProblemDefinition`, including supplied behavioral evidence |
| 2 | [design-memory retrieval](../skill/rtl-design-memory-retrieval/SKILL.md) | Select only applicable promoted design patterns into bounded `DesignGuidance` |
| 3 | [candidate generation](../skill/rtl-candidate-generation/SKILL.md) | Generate, hash and archive one complete initial `CandidateAttempt` |
| 4 | [static check](../skill/rtl-static-check/SKILL.md) | Check archive integrity, source support, top/module structure and public interface |
| 5 | [Vivado verification](../skill/rtl-vivado-verification/SKILL.md) | Run the frozen configured verification plan and retain scoped evidence |
| 6 | [error-memory retrieval](../skill/rtl-error-memory-retrieval/SKILL.md) | Match promoted error lessons to one candidate-owned actionable diagnostic |
| 7 | [candidate repair](../skill/rtl-candidate-repair/SKILL.md) | Generate and archive one complete child attempt without changing checks |
| 8 | [candidate selection](../skill/rtl-candidate-selection/SKILL.md) | Select by evidence and atomically publish a candidate or required empty result |
| 9 | [experience extraction](../skill/rtl-experience-extraction/SKILL.md) | Extract sanitized untrusted candidates into the completed run after publication |
| 10 | [experience promotion](../skill/rtl-experience-promotion/SKILL.md) | Outside the solve, review and atomically publish a new immutable snapshot for future runs |

The shared trust, evidence and snapshot rules remain in the
[runtime experience policy design](runtime-experience-policy.md); the dedicated
retrieval, extraction and promotion Skills apply those rules to their own stages.

These runtime Skills are design specifications at present. The current runtime
does not load the coordinator or any stage Skill, extract experience candidates
or promote knowledge, so their presence must not be reported as active behavior.
Runtime integration and tests are separate future work.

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

The designed workflow preserves that boundary: a solve may eventually extract
untrusted `candidate` experience under its own run only after publication is
safe. A separate curation operation must validate and promote it before a later
solve may retrieve it from a new immutable knowledge snapshot.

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
