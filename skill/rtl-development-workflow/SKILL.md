---
name: rtl-development-workflow
description: Orchestrate end-to-end Verilog/SystemVerilog work from requirements and RTL/testbench authoring through compilation, simulation, synthesis, repair, and evidence-based completion. Use for any task that creates, changes, runs, verifies, or fixes RTL.
---

# RTL Development Workflow

Use this skill as the orchestration layer for the complete RTL lifecycle. It
decides which specialized skills to invoke and in what order; each specialized
skill remains the authority for its own procedure and acceptance rules.

## Dynamic Skill Discovery

Before planning or acting, inspect both sources of skills:

1. every skill exposed by the current AI/runtime environment; and
2. every project skill under `skill/*/SKILL.md`.

The project directory is not a complete list of available skills. Runtime skills
may be installed, removed, or updated independently. Treat the current runtime
catalog as authoritative for availability, and apply the project's 1% relevance
threshold to every discovered skill. Read the complete `SKILL.md` of every
possible match before continuing. Re-run discovery when the task scope changes,
a new file type or tool appears, or an error reveals a new domain.

The routing table below records maintained project dependencies. It is not a
substitute for dynamic discovery and must not be treated as exhaustive.
Its review state is tracked in
[the project skill registry](references/project-skill-registry.json).

| Skill | Invoke when | Role in this workflow |
| --- | --- | --- |
| `git-commit-conventions` | Creating or renaming a branch, analyzing changes, planning staged groups, writing commit messages, or committing | Derive lowercase typed branch names from the primary goal, split actual diffs into atomic tasks, and generate Chinese commit titles with required reason, change, and verification body sections |
| `git-review-merge-reminders` | A verified push leads to MR/PR preparation, an MR/PR is merged, or post-merge handoff begins | Inspect branch diff and every commit to draft a Chinese PR description for the user's manual web creation; give one peer-review reminder before creation and cleanup/main refresh guidance only after confirmed merge |
| `rtl-requirements-fidelity` | A problem statement is implemented, RTL is changed, tests are written, or a repair is accepted | Preserve the complete requirement contract and trace each requirement to implementation and evidence |
| `verilog-error-memory` | At the start of every Verilog/SystemVerilog task, on every error, and at regression closeout | Search prior experience, capture failures, classify passed fault injections after assertions, record verified resolutions, and run the executable closeout audit |
| `verification-plots` | Archived waveform PNGs, zoomed waveforms, or synthesized primitive-count charts are requested | Use the shared renderer once for both PNG types; distinguish VCD transitions from TRACE samples and check source and image hashes |
| `vivado-verify` | Compilation, elaboration, behavioral simulation, synthesis, native schematic export, or Vivado troubleshooting is required | Execute and judge the Vivado flow using retained logs, WDB/VCD waveforms, timeout cleanup diagnostics, native schematic evidence when requested, and synthesis reports |
| `vivado-schematic-export` | A native Vivado RTL or synthesized connectivity diagram is requested | Export both GUI schematic SVGs from a successful archived attempt and verify its RTL, DCP, script, log, and output hashes |
| `vivado-error-repair-loop` | A Vivado failure requires one or more evidence-driven source or environment corrections | Map Vivado diagnostics to original inputs, bound iterative repairs, rerun the full flow, and close verified incidents |

When a runtime-provided skill is relevant, integrate it at the stage described by
its own instructions. Do not copy its detailed procedure into this workflow.

## Workflow

1. Invoke [rtl-requirements-fidelity](../rtl-requirements-fidelity/SKILL.md) before
   implementation. Maintain its requirement-to-implementation-to-evidence
   checklist and pass it to verification and repair. Extract module names, ports, widths, clock
   and reset semantics, timing assumptions, target language, target FPGA part,
   constraints, expected behavior, and completion criteria. Preserve supplied
   interfaces unless the user explicitly authorizes a change.
2. Invoke `verilog-error-memory` and search verified experience before writing or
   changing RTL. Inspect existing source, tests, scripts, and tool boundaries.
3. Plan the smallest coherent implementation. Separate synthesizable RTL from
   testbench code and tool configuration. Avoid inferred latches, unsized or
   ambiguous arithmetic, uncontrolled clock-domain crossings, and simulation-only
   constructs in synthesizable modules unless the specification requires them.
4. Write or update RTL and a self-checking testbench. Cover reset, normal
   operation, control-disabled behavior, boundaries, overflow/underflow where
   relevant, and the stated corner cases. Use assertions or reference-model
   comparisons that detect X/Z values, plus a finite watchdog.
5. Invoke the relevant verification skill. For Vivado, use `vivado-verify` and
   its Agent rather than reimplementing tool commands. Compile, elaborate,
   simulate, then synthesize in dependency order. Keep testbench sources out of
   synthesis and retain logs, source hashes, reports, WDB/VCD waveforms, and checkpoints.
   For WSL with Windows Vivado, follow `vivado-verify` to launch Windows Python
   explicitly and keep tool execution in its Windows temporary directory. Carry
   the interpreter, tool root and execution platform into the report; this route
   does not establish Linux-native or container execution support.
6. If a Vivado stage fails, preserve the original evidence before editing and
   invoke `vivado-error-repair-loop`; it coordinates `verilog-error-memory` and
   `vivado-verify` for diagnosis, correction, and fresh full-flow evidence. For
   errors outside Vivado, invoke `verilog-error-memory` directly. Classify the
   cause before editing, make the smallest evidence-supported correction, and do
   not weaken checks or change requirements to obtain a pass. For tool timeouts,
   inspect process-cleanup diagnostics before treating the delay as a design or
   testbench failure.
7. Rerun the failed stage and every dependent later stage with fresh evidence.
   After three unsuccessful corrections for the same blocker, stop automatic
   repair, retain the incident as unresolved, and report the evidence and needed
   external decision or environment change.
8. After a successful attempt is archived, invoke
   [verification-plots](../verification-plots/SKILL.md) for requested waveform
   or primitive-count PNGs. One renderer invocation produces both image types.
   Invoke [vivado-schematic-export](../vivado-schematic-export/SKILL.md) for
   requested native RTL or synthesis diagrams; its GUI export follows
   `vivado-verify` and produces two SVGs. Carry the selected attempt, source
   hashes, manifest, and any testbench-origin limitation into reporting.
9. Apply the `rtl-requirements-fidelity` completion gate: every mandatory
   requirement must have implementation and current supporting evidence; tool
   success alone is insufficient. Complete only when every user-required stage has current passing evidence.
   Report warnings and deferred checks explicitly. Behavioral simulation and
   synthesis do not imply implementation, timing closure, bitstream readiness,
   or hardware validation unless those stages were separately executed and met
   their own acceptance criteria.
   Requested images require their own verified outputs and provenance; do not
   infer a native circuit diagram from a primitive-count chart or a waveform
   from testbench samples between observed points.
10. Run `python -B -m agent.closeout run` for regression closeout. When real
    Vivado regression is required, set `FODEX_TEST_VIVADO_ROOT` and pass
    `--require-vivado`; otherwise report that those tests were skipped. Resolve
    or report every pending incident and link each verified fix to its shared
    lesson and fresh evidence. A nonzero closeout result prevents claiming the
    workflow is complete.

## Skill Maintenance Contract

When the task includes branch creation, change grouping, or commit preparation, invoke
[git-commit-conventions](../git-commit-conventions/SKILL.md) before choosing the
branch name, staging strategy, or commit message. Pass the branch purpose,
current branch, status, relevant diffs, staged groups, verification evidence,
untracked files, and any user-requested commit scope. Require its proposed
atomic commit order, Chinese titles, and reason/change/verification body sections
before mutating the index. The commit skill does not authorize branch creation,
renaming, staging, committing, amending, or history edits by itself.

When the task includes publishing or merging the verified work, invoke
[git-review-merge-reminders](../git-review-merge-reminders/SKILL.md) at that handoff.
Pass the verified push result, source/target branches, MR/PR identity and status,
branch diff, complete commit list, validation evidence, merge evidence, and reminder
history. Prepare a Chinese PR title and body with one summary per commit, then
leave PR creation to the user on the hosting website. Its reminders do not add a
review approval gate or authorize Git actions; RTL-only tasks do not require
publishing or merging to be complete.

This workflow must evolve with the skills it routes. Any change that adds,
removes, renames, or materially updates a project skill must include a review and
update of this file in the same change:

1. Read the changed skill completely, including references required by it.
2. Add, remove, or revise its routing-table entry and invocation stage.
3. Update ordering, handoff data, retry rules, completion criteria, and links
   wherever the changed skill affects them.
4. Remove obsolete or duplicated instructions; keep the specialized skill as
   the source of truth for its detailed procedure.
5. Update the changed Skill's hash and routing review in
   `references/project-skill-registry.json` only after completing the review.
6. Run `python -B skill/rtl-development-workflow/scripts/check_skill_sync.py`.
   Then validate this skill and every affected skill, verify local links, and
   run the behavioral checks required by the changed contract.

For environment-provided skills outside this repository, do not hard-code an
installation path or assume permanent availability. Discover them at runtime.
If one becomes a required project dependency, add its capability and routing
condition to this file and document how absence is reported.

## Completion Report

State which skills were invoked and why, which stages actually ran, what failed
and was repaired, which prior experience matched, and where fresh evidence is
stored. Distinguish passed stages from skipped or unsupported stages. Never infer
success from generated scripts, old results, or the existence of an experience
entry.
