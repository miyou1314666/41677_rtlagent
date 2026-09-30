---
name: vivado-error-repair-loop
description: Run a self-contained, evidence-driven correction loop from a retained Vivado failure through a fresh complete rerun. Use only when Vivado output must drive iterative repair; exclude first runs and failure reporting without correction.
---

# Vivado Error Repair Loop

Audience: coding agents developing Fodex. This legacy location is not a
competition skill package; see [skill ownership](../../docs/skills.md).

Use this leaf after a retained Vivado compile, elaboration, simulation, or
synthesis failure when correction and rerun are in scope. It contains the
compact requirements, verification, and experience contract needed for repair.
Do not load sibling project skills merely because their concepts appear below.
Re-route only if the objective leaves this repair loop.

## Repair Input

Carry forward the user requirements and acceptance checks, failed `result.json`,
failed-stage log, `inputs` source mapping and hashes, target part, tool version,
Top-K `error_memory.lesson_summaries`, current incident path, and unsuccessful
attempt count. Inspect the current task and retained artifacts for a missing
item; do not substitute machine-local history.

## Repair Loop

1. Preserve the failing files and evidence before editing. Read the current
   stage, error, last stage object, and first causal log diagnostic. Map staged
   names such as `rtl_0.v` through `result.json.inputs` to the original source.
2. Preserve every specified interface, behavior, width, reset rule, target part,
   constraint, test expectation, and required stage. Review the self-checking
   testbench; never remove assertions, relax expected values, or add a premature
   pass marker to hide missing behavior.
3. Extract stable codes, source location, expected/actual value, and tool
   version. Classify the cause as RTL, testbench, constraints, invocation,
   environment, license, device support, or dependency. Do not edit RTL for an
   environment, license, or invocation failure.
4. Use only shared lesson summaries already present in the result. Expand one
   diagnostics-supported candidate with
   `python -B -m agent.error_memory show --id ID`. Do not load the complete
   catalog or search older local incidents.
5. Form one evidence-supported hypothesis and make the smallest correction that
   preserves the acceptance contract. For simulation mismatches, inspect
   stimulus and sampling timing; sample sequential outputs after nonblocking
   assignments settle.
6. Rerun with `python -B -m agent.vivado_agent`, supplying the explicit RTL,
   testbench, top names, part, constraints, timeout, and Vivado root as needed.
   Always run the complete preflight-through-synthesis flow in a fresh evidence
   directory, not only the previously failed command. Its stdout defaults to a
   compact summary; follow `result_file` for the full attempt evidence and use
   `--full-output` only when complete JSON is explicitly needed in the terminal.
7. Accept the attempt only when the latest result has `success=true`, required
   behavioral checks pass, simulation has its final marker and artifacts, and
   synthesis has a nonempty design, required artifacts, no black boxes or
   inferred latches, and no fatal/error/critical-warning result. Tool success
   alone does not override an unmet requirement.
8. If a later stage reveals a different defect, retain that evidence and begin a
   new blocker iteration. Otherwise continue the bounded loop for the same cause.

## Retry And Experience Rules

- Allow at most three unsuccessful corrections for the same blocker. Then stop,
  retain the latest incident as unresolved, and report the evidence and required
  external decision. A new failure at a later stage is a new blocker, but do not
  use this distinction to create an unbounded loop.
- Every failed attempt must produce a local incident under `agent/error-memory/`.
  If the Agent cannot create it, record the same core fields manually before any
  correction. It is current evidence, not an experience source.
- Apply a shared lesson only when current diagnostics support the same cause.
- After a fresh successful rerun, mark the incident resolved when practical and
  add or extend the shared catalog with stable keywords, cause, actions,
  successful result path, tool version, and relevant limitations.
- Never label an inferred or untested fix as resolved.

## Completion

Before claiming completion, run `python -B -m agent.closeout run`; its default
console output is concise and its reported log retains full test output. Use
`--verbose` only when streaming every test is needed. Report each attempt's
stage, causal diagnostic, matched shared lesson, files changed, and result path.
Include final `status`, DRC findings, `timing_closure`, and
`bitstream_ready`; distinguish behavioral simulation and synthesis from
implementation, timing closure, bitstream generation, and hardware validation.
