---
name: rtl-development-workflow
description: Route Fodex coding agents through the applicable developer RTL requirements, implementation, verification, failure-repair, and evidence procedures. Use for RTL, testbench, RTL-tooling, or developer Vivado tasks; not ordinary Python, Git, documentation, or competition runtime solving.
---

# RTL Development Workflow

Audience: coding agents developing Fodex. This is a repository coding skill, outside the competition runtime; see
[skill ownership](../../../AGENTS.md).

This is a routing coordinator, not a mandatory linear pipeline. Execute only the
procedures whose trigger is present in the current task. It coordinates developer
work and does not define the competition runtime's solving loop, prompts, or
knowledge. Use [the architecture](../../../AGENTS.md) to locate code,
dependencies, data ownership, and verification boundaries before editing.

## Select the route

| Current task or evidence | Procedure to execute | Handoff |
| --- | --- | --- |
| Implementing or changing RTL, creating its testbench, or accepting an RTL repair | `rtl-requirements-fidelity` | Requirement IDs, interface, assumptions, implementation and independent evidence |
| Running a developer full-flow check with explicit RTL, self-checking testbench and target | `vivado-verify` | Source roles and hashes, top names, part, constraints, deadline and result path |
| A concrete RTL, regression, or EDA-tool failure has been observed, or a retained incident is explicitly audited | `verilog-error-memory` | Original evidence, cause classification, incident disposition and verified lesson when one exists |
| A Vivado failure is to be corrected | `vivado-error-repair-loop` plus the two routes above | Requirement IDs, failed attempt, diagnostics, hypothesis, correction and fresh complete-flow result |
| Archived waveform or primitive-count images are requested | `verification-plots` | Selected attempt, source kind and hashes, manifest and image paths |
| Native Vivado RTL or synthesized connectivity is requested | `vivado-schematic-export` | Successful selected attempt, RTL/DCP hashes, GUI environment and manifest |

An explanation, review, or status request remains read-only unless the user also
asks for a change. Ordinary Python, Git, documentation, and competition-runtime
tasks leave this coordinator and use their own applicable workflows. A Python
change to developer RTL verification infrastructure is not ordinary Python: use
the architecture and its software tests, but do not pretend it is an RTL design.

## Coordinate the work

1. Classify the request as read-only analysis, implementation, verification,
   failure repair, or evidence rendering. Determine the authorized changes from
   the request and select only the matching rows above; ask only when a missing
   choice would materially change the result.
2. Before implementation, inspect the architecture and affected code. Explain
   where the change belongs, whether an existing capability already covers it,
   and which interfaces, dependencies and data owners it affects. A change to
   overall architecture or an externally supported contract needs the proposal
   and confirmation required by `AGENTS.md`; ordinary work inside an established
   boundary can proceed.
3. For RTL or testbench changes, apply `rtl-requirements-fidelity` and define the
   acceptance evidence before editing. Inspect existing sources and tests, then
   make the smallest complete change that preserves interfaces and requirements.
   Expected results must be independent of the DUT; cover specified boundaries,
   reset/control interactions and X/Z behavior where relevant.
4. Select verification by affected responsibility and risk. Start with focused,
   deterministic checks, then run the broader affected suite. Use `vivado-verify`
   only when its full-flow contract applies and its RTL, testbench, top, target and
   constraint applicability are known. Do not substitute competition candidate
   verification or infer functional correctness from compilation or synthesis
   alone.
5. If a check fails, preserve its command, inputs, result and first causal
   diagnostic before editing. Invoke `verilog-error-memory` only now. Separate
   candidate/testbench defects from invocation, environment, license and software
   defects. Enter `vivado-error-repair-loop` only when correction is requested;
   obey its retry bound and rerun the required complete flow after a correction.
6. Render plots or native schematics only on their explicit routes. Each output
   has its own source and manifest requirements and does not prove another stage.
7. At completion, review the full diff for duplicated entry points, dependency
   reversals, scattered configuration, hidden state and unrelated changes. Keep
   architecture documentation consistent with structural changes.
8. Report requirement status, exact checks and outcomes, skipped or unavailable
   stages, warnings, evidence paths and remaining limits. Follow the
   `verilog-error-memory` closeout: use its test-and-audit run after repairing a
   developer regression/tool failure, and its check-only mode for an audit-only
   request. Merely touching RTL does not create an incident. Keep test outcomes
   separate from incident-audit outcomes.

Stop and report the evidence instead of guessing when an ambiguity changes
observable behavior, a required full-flow input is missing, an environment issue
needs external action, or the bounded repair loop is exhausted. Never weaken an
acceptance check, silently change the target, or claim official L2/L3, timing
closure, bitstream readiness, or hardware correctness from narrower evidence.

## Choose verification proportionately

| Affected work | Expected verification |
| --- | --- |
| RTL or testbench behavior | Requirement-mapped self-checks and the requested or acceptance-relevant RTL/Vivado stages |
| Developer verification/tooling Python | Focused unit/contract tests, affected integration checks, and `scripts.check_boundaries`; real Vivado only when explicitly configured or required |
| Coding-skill or maintained guide | Skill validation, synchronization and local-link checks; no RTL/Vivado run solely because the document describes RTL |
| Archived plot or schematic | Source/result/manifest integrity and readable requested outputs; rerun Vivado only when required evidence is absent |

Real Vivado and GUI export require explicit configuration. Report them as skipped
or unavailable when they are outside the task rather than silently starting them
or treating their absence as a pass.

## Developer maintenance

`git-commit-conventions` governs branch names and atomic commits;
`git-review-merge-reminders` governs publication/review handoff. They apply to
repository collaboration independently of this RTL workflow. Git operations
are not prerequisites for an RTL result, and neither skill grants authorization.

The [coding-skill registry](references/project-skill-registry.json) and its checker
inventory every developer skill, including this coordinator. After a skill
change, review its audience, links and conditions, then update the registry
hash/review and run:

```sh
python3 -B .agents/skills/rtl-development-workflow/scripts/check_skill_sync.py
```

Update this workflow's RTL table or steps when ordering, handoffs, retry rules or
completion evidence change. A Git-only edit needs no change to RTL stages.
The checker detects file drift, including changes to this workflow; it cannot
certify the meaning of a procedure.
The competition runtime reads only curated knowledge under `skill/`; this
coding-skill checker never selects runtime knowledge for the solver.
