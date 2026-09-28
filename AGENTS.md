# Project Agent Instructions

## Constitution: Metadata-First Skill Routing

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

## Skill Maintenance

For any project Skill addition, removal, rename, or material update, update the
compact routes and project skill registry. Update
`skill/rtl-development-workflow/SKILL.md` when RTL routing, handoffs, retries,
links, or completion criteria change. Then run:

```text
python -B skill/rtl-development-workflow/scripts/check_skill_sync.py
```

## Repository Boundaries

Keep tool execution in `adapter/`, orchestration in `agent/`, reusable procedures
in `skill/`, and example RTL/testbenches/constraints in `examples/`. The current
`run.sh` and `run_baseline.sh` are placeholders; `agent.vivado_agent` and
`agent.artifacts` are separate verification and archive interfaces. Report only
actual stage results and preserve unrelated user edits.
