---
name: skill-router
description: Route project tasks from compact metadata before loading domain skills. Use at task start and whenever the objective, stage, tool, output, or observed error changes.
---

# Project Skill Router

Use [the route metadata](references/skill-routes.json) as the project routing
control plane. During matching, read only each entry's `name`, `trigger`,
`exclude`, and `path`; do not open routed skill bodies or enumerate `skill/`.
Consider runtime skills only from metadata already supplied by the host.

1. An available skill explicitly named by the user takes precedence.
2. Require a precise `trigger`; an applicable `exclude` vetoes the route. Never
   use possibility, broad topical overlap, or a catch-all relevance threshold.
3. Prefer the narrowest match. Select at most one domain route and one leaf for
   the current stage. A leaf must carry its compact cross-domain invariants; do
   not load sibling skills merely because it refers to their concepts.
4. Only after selection, read the chosen `SKILL.md` completely. Read supporting
   references only when the current workflow branch requires them.
5. Re-route incrementally only when the objective, stage, tool, requested output,
   or observed error changes; do not preload later-stage or sibling skills.
6. If nothing matches, proceed normally without project skill bodies. Never load
   all skills as a fallback.
7. Treat `verification-plots` and `vivado-schematic-export` as mutually exclusive
   unless the user explicitly requests both.

Routing does not expand task scope or permissions. After a project Skill change,
update the compact routes and project skill registry, then run the repository
skill synchronization check.
