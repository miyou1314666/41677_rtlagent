---
name: rtl-development-workflow
description: Coordinate developer RTL implementation, simulation, synthesis and repair in Fodex. Execute this workflow for RTL development or verification tasks, not ordinary Python, Git or documentation changes.
---

# RTL Development Workflow

Audience: coding agents developing Fodex. This is a repository coding skill, outside the competition runtime; see
[skill ownership](../../../docs/skills.md).

Read all repository coding skills as required by `AGENTS.md`; reading does not
execute their procedures. Use the host's applicability rules for environment
skills. This workflow coordinates only the RTL work requested by the task.
It does not define the competition runtime's solving loop or code placement.
Use [the architecture](../../../docs/architecture.md) for those boundaries.

## RTL procedures

| Skill | Execute when | Handoff |
| --- | --- | --- |
| `rtl-requirements-fidelity` | Implementing RTL, writing its tests or accepting a repair | Requirements, interface and expected behavior mapped to evidence |
| `verilog-error-memory` | Diagnosing an RTL/tool failure or auditing developer regression | Original evidence, cause classification and verified lessons |
| `vivado-verify` | Running Vivado stages | Source roles, target, configuration, deadline and result/log paths |
| `vivado-error-repair-loop` | Correcting a Vivado failure | Requirements, diagnostic codes, failed inputs and previous attempts |
| `verification-plots` | Waveform or primitive-count images are requested | Archived attempt, source kind and hashes |
| `vivado-schematic-export` | Native connectivity schematics are requested | Successful archived attempt, RTL/DCP hashes and GUI-capable environment |

## Execution

1. Apply `rtl-requirements-fidelity`. Read the supplied problem and identify the
   interface, clock/reset semantics, behavior, target and required verification.
   Keep the requirement/evidence record with the task, outside skill source.
2. Inspect existing RTL and its tests. For an observed failure, use
   `verilog-error-memory` before choosing a repair. Historical lessons apply only
   when current evidence supports the same cause.
3. Implement synthesizable RTL and independent self-checking expectations.
   Cover specified boundaries, reset and control interactions. Detect X/Z where
   relevant and bound simulation with a watchdog; do not invent requirements.
4. Use `vivado-verify` for requested compilation, elaboration, simulation and
   synthesis. Preserve source roles/hashes, stage logs, waveforms and reports.
   For the existing WSL route, explicitly launch Windows Python as documented in
   the WSL guide; do not infer native Linux or container validation from it.
5. Classify failures before editing. Environment/license failures need environment
   corrections; candidate or testbench failures need requirement-based diagnosis.
   Use `vivado-error-repair-loop` for the bounded developer repair procedure.
   Preserve failed evidence and rerun the required flow after a correction.
6. Generate plots or native schematics only if requested, using their respective
   skills. They have distinct evidence requirements; one does not prove the other.
7. Review required behavior against current results. Report actual stages,
   warnings, skipped checks and testbench origin. Compilation, model-origin tests
   or synthesis cannot establish official L2/L3 or hardware correctness.
8. For RTL/tool regression work, execute the closeout procedure in
   `verilog-error-memory`. Report both test and incident-audit results. Preserve
   unresolved incidents without pretending that unrelated historical failures
   were caused or fixed by this task. Documentation-only changes use document and
   skill checks, not Vivado or the application regression suite.

## Developer maintenance

`git-commit-conventions` governs branch names and atomic commits;
`git-review-merge-reminders` governs publication/review handoff. They apply to
repository collaboration independently of this RTL workflow. Git operations
are not prerequisites for an RTL result, and neither skill grants authorization.

The [coding-skill registry](references/project-skill-registry.json) and its checker
inventory the developer skills. After a skill change, review
its audience, links and conditions, then update the registry hash/review and run:

```sh
python3 -B .agents/skills/rtl-development-workflow/scripts/check_skill_sync.py
```

Update this workflow's RTL table or steps when ordering, handoffs, retry rules or
completion evidence change. A Git-only edit needs no change to RTL stages.
The checker detects file drift; it cannot certify the meaning of a procedure.
The competition runtime reads only curated knowledge under `skill/`; this
coding-skill checker never selects runtime knowledge for the solver.
