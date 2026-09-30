---
name: rtl-development-workflow
description: Coordinate developer RTL implementation, verification, repair, and evidence-based completion in Fodex. Use only when a task directly creates, changes, runs, verifies, or fixes Verilog, SystemVerilog, or RTL.
---

# RTL Development Workflow

Audience: coding agents developing Fodex. This legacy location is not a
competition runtime skill package; see [skill ownership](../../docs/skills.md)
and [the architecture](../../docs/architecture.md).

Use this skill only after `skill-router` selects the RTL domain. It is a stage
router and lifecycle contract, not a reason to inspect every project skill.
Keep each specialized skill as the authority for its own procedure.

## Stage Routing

Do not enumerate skill directories or preload the leaf skills below. Match the
current stage, reject an applicable exclusion in the compact route metadata, and
read only the selected leaf skill's complete `SKILL.md`. Re-route when the stage,
tool, requested output, or observed error changes.

| Current stage | Load | Handoff |
| --- | --- | --- |
| Implementing or changing RTL outside a retained-failure repair loop, or designing acceptance tests | `rtl-requirements-fidelity` | Requirement IDs, interfaces, behavior, constraints, tests, and completion criteria |
| Actually compiling, elaborating, behaviorally simulating, synthesizing, or judging a Vivado run | `vivado-verify` | RTL/testbench inputs, tops, part, constraints, expected stages, and evidence paths |
| Capturing or auditing an observed Verilog/EDA error without an iterative Vivado correction loop | `verilog-error-memory` | Stage, compact diagnostic, stable keywords, source location, tool version, and retained evidence paths |
| Correcting and rerunning after a retained Vivado failure | `vivado-error-repair-loop` | Requirements and acceptance checks, failed result and log, input mapping, part/version, ranked lesson summaries, current incident, and retry count |
| Producing archived waveform or primitive-count PNGs | `verification-plots` | Selected attempt, VCD or TRACE source, signals, hashes, and requested zoom |
| Producing native Vivado RTL or synthesis connectivity SVGs | `vivado-schematic-export` | Successful attempt, RTL and DCP hashes, Vivado version, and GUI availability |

`verification-plots` and `vivado-schematic-export` are mutually exclusive unless
the user explicitly requests both. If no leaf route matches the current stage,
continue the RTL task without loading one as a fallback. Each leaf carries the
compact invariants it needs; do not preload or load sibling skills as implicit
dependencies.

## Lifecycle

1. Outside a retained-failure repair loop, use `rtl-requirements-fidelity` for
   implementation, modification, and test design. The self-contained repair
   leaf carries the compact acceptance gate needed during repair. Preserve
   supplied interfaces unless the user authorizes a change.
2. Keep synthesizable RTL separate from testbench code and tool configuration.
   Use a self-checking testbench for requested behavioral verification, including
   reset, normal operation, specified boundaries and corner cases, X/Z detection,
   and a finite watchdog.
3. For an initial or non-repair Vivado run, use `vivado-verify` and
   `python -B -m agent.vivado_agent`; do not reimplement the tool flow. For the
   documented WSL route, explicitly launch Windows Python rather than inferring
   native Linux or container validation. The selected repair leaf invokes the
   same Agent from its own compact contract without loading `vivado-verify`.
   Follow `result_file` only for required evidence while retaining logs, hashes,
   reports, waveforms, and checkpoints from every attempt.
4. An observed error is a routing event. Preserve its original evidence before
   editing. Use `verilog-error-memory` for incident capture or diagnosis without
   iterative Vivado repair. Use only `vivado-error-repair-loop` when a retained
   Vivado failure must drive corrections and reruns; it is self-contained and
   must not load the requirements, verification, or error-memory sibling skills.
   Keep the complete experience catalog out of context: use the result's Top-K
   shared summaries and expand only a diagnostics-supported lesson ID. Treat the
   current incident as evidence, never as an experience-matching source.
5. Allow at most three unsuccessful corrections for the same blocker. Then keep
   the incident unresolved and report the evidence and required external change.
6. After a successful archived attempt, load only the requested visual skill and
   judge that stage from its manifest and actual outputs. A primitive-count chart
   is not a native schematic, and sampled TRACE points do not prove unobserved
   waveform transitions.
7. Apply the requirements completion gate whenever behavior or acceptance is in
   scope. Tool success alone is insufficient. Report warnings and deferred checks;
   simulation and synthesis do not imply implementation, timing closure,
   bitstream readiness, official L2/L3, or hardware validation.
8. Before reporting RTL, Vivado, or related adapter regression work complete,
   run `python -B -m agent.closeout run`. It discovers `tests/unit`,
   `tests/contract`, and `tests/integration`, prints a concise summary, and saves
   full output to its reported log. Real Vivado tests skip unless configured; set
   `FODEX_TEST_VIVADO_ROOT` and use `--require-vivado` when required. Report test
   and incident-audit results separately. Documentation-only changes need link
   and skill checks, not Vivado or the full application regression suite.

## Skill Maintenance

The compact project routing source is
[`skill-routes.json`](../skill-router/references/skill-routes.json). Any project
skill addition, removal, rename, or material trigger change must update that file
and the [`project-skill-registry.json`](references/project-skill-registry.json).
Update this workflow when RTL ordering, stage routes, handoffs, retry rules,
links, or completion evidence change. Keep detailed leaf procedures out of this
router.

After review, update changed skill hashes and routing reviews, then run:

```text
python -B skill/rtl-development-workflow/scripts/check_skill_sync.py
```

The registry checker detects file drift; it cannot certify the meaning or
audience of a procedure. The planned coding-skill migration does not change the
current executable paths until the files and their consumers are actually moved.

## Completion Report

State which routes were selected and why, which stages actually ran, what failed
and was repaired, which prior experience matched, and where fresh evidence is
stored. Distinguish passed stages from skipped or unsupported stages. Never
infer success from generated scripts, old results, or an experience entry.
