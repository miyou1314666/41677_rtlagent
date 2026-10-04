---
name: rtl-candidate-repair
description: Produce one complete corrected RTL candidate from the original task, previous source, current candidate-owned diagnostic and optional ErrorGuidance. Preserve the interface and required behavior, then return the source for a fresh static and Vivado check.
---

# RTL Candidate Repair

Audience: the competition RTL agent after the coordinator admits a repair for an
actionable candidate-owned failure.

Repair the current RTL using the supplied diagnostic and the original task.
The host calls the model once, archives the new source as a child attempt and
routes it through the checks again.

## Inputs and Output

Use the requirement-annotated original problem and interface, compact model-facing
ProblemDefinition view, complete previous RTL, current feedback and any selected
ErrorGuidance. The coordinator supplies feedback
for the archived parent candidate. Empty ErrorGuidance is sufficient for a
correction supported by the task and diagnostic.

Return one complete `verilog` code fence containing the DUT and all required
helper modules. The host saves the source as `candidate.sv`, using the same
single-file output convention as
[candidate generation](../rtl-candidate-generation/SKILL.md). The response
contains RTL only; hashes, diffs, repair records and verification verdicts are
produced by the host.

## Repair Procedure

### 1. Locate the Fault

Read the diagnostic alongside the affected source and requirement. For compiler
errors, start at the first causal message and inspect the surrounding declaration
or statement. Several later messages can come from one earlier syntax error.

For elaboration, trace the reported name through module definitions, helper
connections, port widths and parameter values. For a behavioral mismatch, work
backward from the failing output to its expression, registers, update condition
and relevant inputs.

Use the values actually present in feedback. Reasoning about an internal value
does not make it a measured value. Interpret each diagnostic in its recorded
stage and tool context.

### 2. Choose a Correction from the Evidence

Identify the behavior or construct that disagrees with the task or configured
tool support, then make a focused correction. Apply ErrorGuidance only when its
conditions fit the current source. Keep original requirements as the reference
when a historical action differs.

Use the failure type to choose what to inspect:

| Observed issue | Repair focus |
| --- | --- |
| Parse or declaration error | Statement boundaries, declaration order, legal types, constant syntax and the first reported source region |
| Missing module or port binding | Exact top and helper names, supplied definitions, named connections, dimensions and parameter overrides |
| Width or signed arithmetic | Operand width before evaluation, sign extension, comparisons, shifts and the required overflow/truncation behavior |
| Multiple procedural drivers | Give stored state one owner and express the required control priority in that owner |
| Incomplete combinational assignment | Cover each required path while preserving deliberately requested latch or X/Z behavior |
| Wrong state or output cycle | Reset, pre-edge values, enable/load priority, terminal comparison, output latency and pulse duration |
| Memory or indexed access | Legal address range, depth-one declarations, non-power-of-two wrap, read latency and collision behavior |
| Unsupported synthesis construct | Use a supported equivalent that preserves the specified function, latency and interface |

Treat a resource or timing finding through the actual report and run constraints.
Preserve the required latency and throughput when changing logic structure.
Board pin configuration, tool installation and license issues belong to the
coordinator's environment handling.

### 3. Preserve the Rest of the Design

Keep the exact public module, port order, directions, widths, signedness,
parameter defaults and allowed parameter values. Preserve specified clock edge,
reset polarity, reset synchrony, initialization, control priority and every
supported operating mode.

Use the supplied SystemVerilog and Vivado configuration. The project requests
Vivado 2026.1; target part and clock values come from the run. A repair keeps the
same constraints and frozen test expectations as its parent.

Preserve unrelated logic. Restructure an affected block when several assignments
share the fault, and carry every original branch and hold condition into the
replacement. Source change size is useful for review; requirement coverage
determines whether the correction is complete.

### 4. Review the Changed Behavior

Trace the reported failure through the proposed correction using the original
expected behavior. Check neighboring conditions affected by that change:
reset with disabled updates, simultaneous controls, terminal transitions, signed
boundaries, legal parameter extremes and the next accepted transaction as relevant.

For sequential logic, follow pre-edge state through nonblocking updates and
check when outputs become visible. For combinational logic, check every affected
branch and selection priority. Confirm helper connections still match the public
interface.

Use this review to find omissions before returning the source. Fresh static and
Vivado observations establish whether the revised candidate passes the configured
checks. When feedback reveals a conflict in the frozen test or task interpretation,
the coordinator handles that conflict as a separate verification decision.

### 5. Return the Complete Replacement

Return the entire revised implementation, including unchanged modules needed by
the DUT, in one `verilog` code fence. Keep explanatory text to useful source
comments. The correction must change the source relevant to the supported fault;
rephrased comments alone do not resolve a diagnostic.

The host compares hashes with previous attempts, retains the parent, creates a
new child and records the source difference. The next stage is
[static checking](../rtl-static-check/SKILL.md), followed by the configured
Vivado plan when its gate passes.

## Stage Handoff

The [RepairAttempt record](references/handoff.md) describes the host result.
`repaired` means a distinct complete child was archived and is ready for checks.
It leaves correctness and selection eligibility to the new observations.

The coordinator owns admission, context limits, one model call, stopping and
publication reserve. It uses the existing failure states when a complete distinct
child cannot be produced. The current loader includes this main file only;
essential repair instructions remain here.
