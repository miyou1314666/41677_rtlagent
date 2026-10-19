# Project Agent Instructions

## Architecture First

Before implementation, review the system's main flow, module responsibilities,
dependency directions, and data ownership. Use the architecture documentation
and inspect the code to check that they agree. Then explain where the requested
change belongs, whether an existing capability covers it, and which boundaries
it affects. A local patch review alone is not a system design review.

Audit previous designs and development decisions. Existing placement, passing
tests, and prior effort are not reasons to perpetuate duplication or coupling.
Evaluate reuse against the actual requirement; avoid both copying a bad pattern
and replacing working code for personal style preferences.

Extend the system through its defined modules and interfaces. Adding tools,
models, tests, or implementations within those boundaries is normal development
and needs no separate architecture approval. Changes to the overall architecture
or externally supported contracts need a concrete proposal and user confirmation
unless that design and scope are already authorized. Proposals must include
responsibilities, dependencies, data flow, directory changes, alternatives, and
verification. Do not substitute a directory tree for this reasoning.

Keep architecture documentation consistent with structural changes. Review the
complete change for duplicated entry points, circular dependencies, scattered
configuration, hidden state, and unrelated responsibilities. Document a necessary
exception and its consequences rather than hiding it behind another abstraction.

## Project References

- Team repository: https://github.com/miyou1314666/Fodex
- Official competition repository: https://gitee.com/Vickyiii/rtlagent2026
- Official interface: https://gitee.com/Vickyiii/rtlagent2026/blob/master/docs/API_CONTRACT.md
- Official scoring: https://gitee.com/Vickyiii/rtlagent2026/blob/master/SCORING.md
- Project navigation: [README.md](README.md).
- System design: [architecture](docs/architecture.md).
- Integration work: [migration plan](docs/migration-plan.md).
- Skill audiences and current locations: [skill ownership](docs/skills.md).

Verify competition claims against the relevant official document. Historical
phase notes and test reports describe their recorded scope; they do not approve
future architecture. If a document conflicts with the ownership rules below,
report the exact conflict and follow these rules for new work. Do not claim that
existing files have been migrated merely because the policy has changed.

## Code and Document Ownership

| Location | Responsibility |
| --- | --- |
| `agent/` | Competition agent: solving, model interaction, context, events, and runtime state. |
| `agent/tools/` | Core tool capabilities, including RTL checks and FPGA verification. These are competition source code. |
| `adapter/` | Replaceable environment/platform integration. No solving policy, core tool definitions, or ownership of their public contracts. |
| `serve/` | Service transport and startup configuration. |
| `skill/` | Skills and domain knowledge consumed by the competition RTL agent. No contributor, Git, or coding-agent workflows. |
| `.agents/skills/` | Repository-owned skills for coding agents developing this project. Not competition runtime input. |
| `tests/` | Python software tests and test-only fixtures; do not add tests beside production modules. |
| `examples/` | Example RTL, testbenches, and constraints. |
| `scripts/` | Developer and evaluation commands, not the competition solving loop. |
| `docs/` | Architecture, contributor/operation guides, and clearly identified historical reports. |

Select environment implementations at composition/configuration boundaries.
Removing a development adapter must not remove the agent's core tools or require
rewriting its solving logic. Keep shared runtime interfaces outside removable
adapters. Do not import development workflows or test utilities into production.
Store generated task data and developer test logs outside source directories.

## Coding-Agent Skills and Competition Skills

Read every repository-owned coding-agent SKILL.md before starting project work.
Use the ownership inventory in `docs/skills.md` to include legacy locations.
Discover the skills supplied by the coding environment as well and follow their
applicable instructions. Reading a skill does not mean executing every workflow
it describes: run commands only when their conditions and the task require them.

Identify a skill's audience from its contents, not just its directory name. A
misplaced coding skill still guides development, but must not become competition
runtime knowledge. Git, contributor review, developer regression, and maintenance
procedures belong to the coding-agent skill set. Runtime prompts and RTL-solving
knowledge belong to the competition skill set. Do not require coding agents to
execute the competition agent's workflow merely to edit Python or documentation.

Maintain routing and references within the affected skill set. Changes to Git
skills must not require updating a runtime RTL workflow. Check changed links,
registries, and loaders when moving skills; content hashes alone do not verify
correct routing. Reusable RTL lessons may be curated for runtime use, but copying
developer instructions, incident bookkeeping, or local paths is not curation.

## Tests and Verification

Organize Python tests under `tests/` by the behavior they verify. Keep fixtures
under `tests/fixtures/`. Make unit, integration, and end-to-end scope identifiable,
and separately identify dependencies on real models, Vivado, and operating systems.
Live dependencies require explicit configuration; ordinary checks must not
silently call paid APIs or start real tools.

When moving tests, update discovery and compare collected test inventories before
and after the move. Do not change frameworks merely to relocate files. Use the
existing runner for tests that have not been migrated; its discovery paths do
not authorize adding more tests to production directories.

Test expected behavior from requirements or independent oracles. Never weaken
assertions to conceal missing functionality. Run focused checks while iterating
and the affected integration/regression checks before handoff. Report exact
commands, failures, and skips. Documentation-only changes need document/link
checks, not model or Vivado execution.

Separate candidate rejection, environment failure, and software defects. Preserve
failure evidence, verify fixes, and promote only reusable verified lessons to the
shared knowledge base. Report test outcomes and incident-audit outcomes separately;
do not hide failing gates or make unrelated historical incidents into new tasks.
DUT compilation, model-generated tests, and synthesis do not prove official L2/L3.

## Rules and Collaboration

For competition-agent tests, use the model, endpoint, streaming, thinking and
sampling settings explicitly selected for the experiment. Reuse confirmed
settings when continuing that experiment; ask once before paid calls if required
settings remain unspecified. Use the existing OpenAI-compatible client and
record the actual settings in the experiment configuration. Collect credentials
through the agreed local method; read the clipboard only after the user confirms
copying the key. Keep credentials in process memory and never persist them in
the repository, logs, reports or chat. Reuse the maintained test entry point.

When the user asks to invoke the local or competition agent for a test without
specifying an arm or protocol, default to a controlled `AGENT_SKILLS=off` then
`AGENT_SKILLS=on` comparison over exactly 30 distinct tasks generated or curated
and frozen before either arm. Freeze all other inputs and controls, and use the
official RTL level conversion as the only score: L0=0, L1=0.2, L2=0.7, L3=1.0;
the task-set score is the mean coefficient over scored tasks and capability is
`30 * task-set score`. Count pass@1 only; list pass@5 separately when sampled.
Exclude only official environment/fixture failures from the denominator, and
leave scores null when hash-bound judge evidence is incomplete. Do not treat the
Skill-off arm as the official baseline: official gain requires the unchanged
competition `baseline.py`. Use the repository's `competition-agent-ablation`
coding skill for the detailed procedure. Reports must show the total score out
of 30 and every task's separate coefficient score. An explicit user-selected protocol
overrides this default.

Propose a rule change only for a demonstrated contradiction, obsolete assumption,
or concrete correctness/maintenance problem. Cite the exact rule and evidence,
explain the consequence, and propose the smallest correction. Difficulty, personal
preference, or avoiding required work is not evidence. A proposal does not suspend
the rule; resolve material conflicts with the user before dependent changes.

Preserve the official baseline and its isolation from agent tools and skills.
Do not expose secrets in code, tests, logs, or documents. Preserve unrelated user
changes. Follow the team's Git contributor skills; development authorization does
not by itself authorize publishing, destructive Git actions, or messaging others.

Keep this file in English and limited to durable project rules. Put temporary
status, machine setup, investigation results, and task-specific restrictions in
appropriate task records. Detailed tool commands belong in maintained guides or
skills, with one authoritative definition rather than repeated conflicting copies.
