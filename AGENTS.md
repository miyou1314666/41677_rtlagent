# Project Agent Instructions

## Constitution: Architecture and Metadata-First Routing

Before planning, answering, editing, or running commands, read
`skill/skill-router/SKILL.md` and perform its routing pass. That router is the
authority for selection precedence, precise triggers, exclusions, incremental
phase routing, unmatched tasks, and mutually exclusive visual routes.

During matching, inspect only `name`, `trigger`, `exclude`, and `path` from
`skill/skill-router/references/skill-routes.json`. Do not enumerate project
skill directories or open routed `SKILL.md` files before selection. Consider
runtime skills only from metadata already exposed by the host. After selection,
read the chosen skill body completely and load supporting references only for
the current branch. Routing never grants additional permissions.

For implementation and structural changes, also review the system's main flow,
module responsibilities, dependency directions, and data ownership in the
architecture documentation, then check that code and documentation agree.
Explain where a change belongs, whether an existing capability covers it, and
which boundaries it affects. A local patch review alone is not a system design
review.

Extend the system through its defined modules and interfaces. Adding tools,
models, tests, or implementations within those boundaries is normal development.
Changes to the overall architecture or externally supported contracts need a
concrete proposal and user confirmation unless already authorized. Proposals
must include responsibilities, dependencies, data flow, directory changes,
alternatives, and verification.

Keep architecture documentation consistent with structural changes. Review the
complete change for duplicated entry points, circular dependencies, scattered
configuration, hidden state, and unrelated responsibilities. Existing placement,
passing tests, and prior effort are evidence, not reasons to preserve coupling.

## Project References

- Team repository: https://github.com/miyou1314666/Fodex
- Official competition repository: https://gitee.com/Vickyiii/rtlagent2026
- Official interface: https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md
- Official scoring: https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md
- Project navigation: [README.md](README.md).
- System design: [architecture](docs/architecture.md).
- Integration work: [migration plan](docs/migration-plan.md).
- Skill audiences and current locations: [skill ownership](docs/skills.md).

Verify competition claims against the relevant official document. Historical
phase notes and test reports describe their recorded scope; they do not approve
future architecture. If a document conflicts with the ownership rules below,
report the exact conflict and follow these rules for new work. Do not claim that
files have migrated merely because policy or target paths changed.

## Code and Document Ownership

| Location | Responsibility |
| --- | --- |
| `agent/` | Competition agent: solving, model interaction, context, events, and runtime state. |
| `agent/tools/` | Core tool capabilities, including RTL checks and FPGA verification. These are competition source code. |
| `adapter/` | Replaceable environment/platform integration. No solving policy or ownership of core public contracts. |
| `serve/` | Service transport and startup configuration. |
| `skill/` | Target location for skills and domain knowledge consumed by the competition RTL agent. |
| `.agents/skills/` | Target location for repository-owned skills used by coding agents developing this project. |
| `tests/` | Python software tests and test-only fixtures; do not add tests beside production modules. |
| `examples/` | Example RTL, testbenches, constraints, and reproduction material. |
| `scripts/` | Developer and evaluation commands, not the competition solving loop. |
| `docs/` | Architecture, contributor and operation guides, and clearly identified historical reports. |

Select environment implementations at composition or configuration boundaries.
Removing a development adapter must not remove the agent's core tools or require
rewriting solving logic. Keep shared runtime interfaces outside removable
adapters. Do not import development workflows or test utilities into production.
Store generated task data and developer test logs outside source directories.

## Coding-Agent Skills and Competition Skills

The coding-agent skills currently under `skill/` are legacy locations pending
the reviewed migration described in `docs/skills.md`. Their current paths remain
executable until files and consumers are actually moved. They must not become
competition runtime knowledge merely because they share the `skill/` directory.

Use metadata-first routing instead of reading every repository skill. A selected
domain workflow may route to one current-stage leaf; do not preload sibling
skills. Identify a skill's audience from its contents and ownership inventory,
not only its directory. Git, contributor review, regression, and maintenance
procedures are coding-agent concerns. Runtime prompts and RTL-solving knowledge
require separate curation.

Maintain routing and references within the affected skill set. Changes to Git
skills must not require updating an unrelated RTL workflow. Reusable RTL lessons
may be curated for runtime use, but copying developer instructions, incident
bookkeeping, or local paths is not curation.

## Tests and Verification

Organize Python tests under `tests/` by the behavior they verify. Keep fixtures
under `tests/fixtures/`. Make unit, contract, integration, and end-to-end scope
identifiable, and separately identify dependencies on real models, Vivado, and
operating systems. Live dependencies require explicit configuration; ordinary
checks must not silently call paid APIs or start real tools.

When moving tests, update discovery and compare collected inventories before and
after the move. Do not change frameworks merely to relocate files. Test expected
behavior from requirements or independent oracles; never weaken assertions to
conceal missing functionality. Run focused checks while iterating and affected
integration or regression checks before handoff. Report exact commands, failures,
and skips. Documentation-only changes need document and link checks, not model or
Vivado execution.

Separate candidate rejection, environment failure, and software defects.
Preserve failure evidence, verify fixes, and promote only reusable verified
lessons to the shared knowledge base. Report test outcomes and incident-audit
outcomes separately. DUT compilation, model-generated tests, and synthesis do
not prove official L2/L3.

## Skill Maintenance

For any project Skill addition, removal, rename, or material update, update the
compact routes and project skill registry. Update
`skill/rtl-development-workflow/SKILL.md` when RTL routing, handoffs, retries,
links, or completion criteria change. Then run:

```text
python -B skill/rtl-development-workflow/scripts/check_skill_sync.py
```

The synchronization check detects route, link, and content-hash drift; it does
not certify a skill's audience or architectural correctness.

## Rules and Collaboration

Propose a rule change only for a demonstrated contradiction, obsolete assumption,
or concrete correctness or maintenance problem. Cite the exact rule and evidence,
explain the consequence, and propose the smallest correction. A proposal does
not suspend the rule; resolve material conflicts with the user before dependent
changes.

Preserve the official baseline and its isolation from agent tools and skills.
`run.sh` remains a placeholder; `run_baseline.sh` executes the official
`baseline.py`. `agent.vivado_agent` and `agent.artifacts` remain separate
verification and archive interfaces until an approved migration changes them.

Do not expose secrets in code, tests, logs, or documents. Preserve unrelated
user changes. Follow the team's Git contributor skills; development authorization
does not by itself authorize publishing, destructive Git actions, or messaging
others. Report only actual stage results.

Keep this file in English and limited to durable project rules. Put temporary
status, machine setup, investigation results, and task-specific restrictions in
appropriate task records. Detailed tool commands belong in maintained guides or
skills, with one authoritative definition rather than repeated conflicting copies.
