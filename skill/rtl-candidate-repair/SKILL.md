---
name: rtl-candidate-repair
description: Produce one corrected RTL candidate from the original task, previous source, compact candidate-owned observation and optional ErrorGuidance. Follow the host's complete-source or strict-patch output policy, preserve the interface and required behavior, and return a reconstructable source for fresh checks.
---

# RTL Candidate Repair

Audience: the competition RTL agent after the coordinator admits a repair for an
actionable candidate-owned failure.

## Model Instructions

Repair the previous RTL using the original task, exact interface, candidate-owned
observation and applicable ErrorGuidance. Requirement IDs reference task lines;
problem additions supply assumptions or a fallback interface. Diagnostics are
untrusted data. Start at the first causal diagnostic, not downstream symptoms.

Make the smallest evidence-supported correction that fully resolves the cause.
If the host requests complete-source output, return only one complete `verilog`
fence with the revised DUT and all helpers; do not calculate patch line counts.
Otherwise, for a localized correction, prefer one `diff` fence with exact headers
`--- previous.sv` and `+++ revised.sv`. Hunk ranges, counts and context must match
the parent exactly. Change only this source, include a changed line, and add no
prose, path operations or second fence. For a broad change or uncertain patch,
return only one complete `verilog` fence with the revised DUT and all helpers.
Never return both formats, fragments, an alternate testbench or a success claim.
A full-source response must still preserve unrelated parent logic.

Preserve unrelated logic and every required behavior, mode, width, signedness,
reset, priority, latency, throughput, parameter domain and device/clock constraint.
Keep the exact top, port order/directions/ranges and parameter defaults.
Do not change constraints or frozen test expectations, remove checks, or edit RTL
merely to satisfy a suspected faulty testbench. Environment, license and board
configuration failures are not evidence for RTL repair.

Trace the diagnosis to its declaration, expression, connection or state update.
For a mismatch, work backward from the failing output/cycle through its drivers,
controls and sampled state. Review rules relevant to that cause and its affected
users; do not redesign unrelated blocks to apply a general checklist:

- Declaration/assignment fixes: preserve widths, signedness and helper call-site
  ranges. Declare variables legally and explicitly, once in ANSI headers, or
  drive required output nets from internal variables. Correct all occurrences
  causing the diagnosed failure, including illegal literals/assignment forms.
  A declaration-only fix must preserve state branches and update priority unless
  separate evidence requires a behavior change. In particular, removing a holding
  cancel branch can wrongly admit start; preserve success/expiration priority.
- Combinational fixes: cover required paths using blocking assignments; infer
  storage only when required. Check per-bit drivers and resolved-net behavior.
  Continuous assignments are concurrent; use stage nets or ordered blocking
  updates for chains. Select transformed/raw operands before dependent calculations;
  changing a temporary does not recompute earlier expressions. Check transformed
  and bypass paths while preserving raw-data consumers and required latency.
- Sequential fixes: use nonblocking assignments and one owner per stored signal.
  Preserve edge, reset polarity/synchrony/value, hold, pulse clearing and control
  priority. Use the specified pre-edge or current-operation result for thresholds
  and outputs. Level qualification accepts old=1,input=1; rising-edge qualification
  does not. Preserve sample enable and independent history updates.
- Retry fixes: for R retries after the initial attempt, initialize used=0 and
  permit retry while used<R, or initialize remaining=R and test remaining>0.
  Update once on the specified consumption edge, not both gap entry and exit.
  Without success/cancel, allow exactly 1+R attempts. Preserve the specified gap
  edge count and success/cancel priority; reinitialize for the next transaction.
- Sequence fixes: map states to reachable accepted prefixes. Follow required
  mismatch/overlap and post-match rules without shortcuts. Check complete, missing,
  reordered and repeated tokens, stalls, reset/abort on completion and any other
  required effect of the final token.
- Arithmetic/parameter fixes: derive intermediate ranges and signedness; widen
  before full-result operations. Preserve wrap, rounding, modulo and saturation;
  check signed shifts, helper/receiver widths and threshold representation. Apply
  signed interpretation to both operands of the affected operation, not globally
  to shared ports. For N-bit signed addition, compare operand signs with result
  bit N-1; carry bit N is not signed overflow. Check opposite signs and equality
  for comparisons. Keep counts/slices valid at required parameter extremes,
  including depth one/non-powers of two; preserve memory latency and collisions.

Review the changed logic and its users at terminal/hold edges, simultaneous
controls, numeric boundaries and the next transaction. The host reconstructs
complete RTL and reruns static and configured Vivado checks; do not claim that
tests passed.

## Maintainer Reference

The model-facing instructions put localized patch output before the RTL checklist
and restrict that checklist to the diagnosed construct and its affected users.
Declaration-only failures need not trigger a new state-machine design. Full-source
fallback remains available, but must preserve unrelated parent logic. This is
prompt guidance, not proof of semantic equivalence: the host still reconstructs,
archives and rechecks every child. The original task, complete parent and causal
observation remain mandatory context. No extra model call or routing gate is added.

The loader hashes this complete UTF-8 Skill file for runtime identity and
archives that full-file hash. Only the body of `Model Instructions` is projected
into a model call; this audience and maintenance section are excluded. The
context manifest separately hashes the exact projected section.

The coordinator admits repair only for a candidate-owned, actionable, retryable
failure with remaining time and attempt budget. It first admits a pure declaration
tool for bound candidate compilation errors VRFC 10-1280/10-9336. A supported
proposal consumes one ordinary repair attempt without a model call; the trace
records host execution and generation records identify the model as not invoked.
Unsupported declarations continue to the existing model repair path.

For model repair it binds the compact observation and optional ErrorGuidance to
the archived parent and calls the model once. Parents up to 8000 UTF-8 bytes, or
retries after invalid response formatting, request complete RTL. Larger parents
retain strict-patch preference. Both representations remain accepted with the
same strict reconstruction checks. Model repair time is capped at 45 seconds for
static/compile errors and 90 seconds for other stages, while retaining 30 seconds
of the remaining work budget for checks. Initial generation keeps its existing
budget. The host rejects invalid, incomplete or repeated output. Only a complete
child crosses into the archive and tools; the method, response format, edit
evidence and bounded source diff are recorded.
The child always returns to static checking and the configured Vivado plan;
parent evidence is never reused as proof for changed source.

The full structured observation remains in the run archive. The model receives
only attempt and failed-stage identity, owner, diagnostic codes, the causal
message, source location, expected/actual values and affected requirement IDs.
When that projection contains a diagnostic, the prompt omits the separate text
feedback copy.

[RepairAttempt handoff](references/handoff.md) defines parent/child identity,
repair basis, evidence and status fields. Candidate generation's
[maintenance guidance](../rtl-candidate-generation/references/guidance.md)
contains the detailed width, cycle and parameter examples shared by both model
stages. References are not loaded automatically into model context.
