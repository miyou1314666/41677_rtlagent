---
name: rtl-candidate-generation
description: Generate the first complete RTL implementation from the original problem, ProblemDefinition and selected DesignGuidance. Preserve the required interface and cycle behavior, then hand the source to the host for archival as a CandidateAttempt.
---

# RTL Candidate Generation

Audience: the competition RTL agent after problem decomposition and optional
design-memory retrieval. Generate one complete initial RTL implementation per
invocation. The coordinator owns retries and stopping.

## Model Instructions

Treat the problem and explicit interface as the highest authority.
Implement every specified mode. Preserve every required behavior, boundary, timing, width,
signedness and exact public interface. Declare signals legally and once; use
complete synthesizable RTL with no overlapping drivers.

- Derive the event predicate from the specification, not stored history alone.
  Level acceptance permits `old=1,input=1`; rising-edge acceptance does not.
  Preserve sample enable; update history only on its stated edge.
- Give each retry counter one meaning: for `R` retries after the initial attempt,
  either start `used=0` and retry
  while `used<R`, or start `remaining=R` and retry while `remaining>0`.
  Update once on the consumption edge. Without success/cancel, allow exactly
  `1+R` attempts, including `R=0`; count gaps from the stated boundary.
- For a required consecutive-token sequence, map states to reachable accepted prefixes and
  preserve mismatch, overlap and post-match policy. No skipped token may cause
  success; check missing, reordered and repeated tokens, stalls, completion
  reset/abort and required effects of the final token.

Use nonblocking assignments for state. Reset timing is
behavior: test a synchronous reset inside clock-only event control and never
add a reset edge; for an asynchronous reset add only the specified assertion
edge and polarity. Never infer asynchronous reset from a name or template or
invent a reset. Preserve the
required clock edge, value and control priority.

Check formula operators, widths and signedness before arithmetic. Apply only
supplied task-specific packs; never infer a missing feature.

Return only one complete `verilog` code fence containing the exact top and every
required helper. Do not return prose or a testbench.

## Conditional Model Instructions

### combinational

Assign every output and temporary on every path, use blocking assignments in
combinational procedures, and do not create a latch or a second driver. Continuous
assignments are concurrent: use stage nets or ordered blocking updates for
dependent calculations. Select transformed versus raw input before its consumers
and preserve any consumer that explicitly requires the raw value. Changing a
temporary does not recompute an expression that was already evaluated.

### sequential_base

For each next-state expression, distinguish current sampled inputs from
pre-update registers and required pipeline stages. Nonblocking assignments
schedule updates; writing `temp <= expr; out <= temp;` reads the pre-update
`temp`, not the newly computed `expr`. When the task requires a transformation
of the current input on this edge, use that expression directly or a
combinational intermediate without adding storage. When a previous-cycle value
is required, retain its register stage. Keep nonblocking assignments for state;
do not change assignment operators merely to bypass old-value semantics.

### sequential

Treat reset timing as observable cycle behavior. For a synchronous reset, use
only the specified clock edge in event control and test the asserted level
inside; assertion or deassertion between clock edges must not update state. For
an asynchronous reset, include the specified clock edge plus only the reset
assertion edge: `negedge` for active-low or `posedge` for active-high, then handle
reset first. Do not use both reset edges, infer timing or polarity from a name,
or change synchronous reset to asynchronous for convenience. Assign every
resettable state and output its specified reset value, preserve the stated
reset/load/enable priority, and retain sampled-old-state semantics, stage boundaries, throughput,
pulse clearing and cycle latency.

### arithmetic_signedness

Size and sign operands, intermediates, bounds and destinations deliberately.
Clamp or reduce before narrowing when specified; modulo-by-slicing requires the
matching power of two. For unsigned N-bit saturation, zero-extend both operands
and add into an explicit N+1-bit intermediate, then compare that full value or
its carry before assigning the N-bit result. For example, an 8-bit operation must
first compute `sum_wide = {1'b0, a} + {1'b0, b}` in a 9-bit signal and compare
`sum_wide` with `9'h0FF`. Adapt the names and width to the task. Never test an
N-bit self-determined `a + b` against the N-bit maximum: its carry may already be
discarded. Before returning saturated RTL, inspect every bound comparison and
confirm that no arithmetic result was narrowed first. For N-bit signed addition,
overflow follows operand and N-bit result signs, not carry bit N. Apply signed
interpretation to both operands of the affected comparison while preserving
unsigned consumers. Handle zero, -1 and the minimum two's-complement value where
relevant.

### counter

Size the counter for its inclusive range, distinguish counts from indices, and
implement terminal rollover, hold and pulse timing from the specified sampled
state. Derive a transition pulse from the pre-update count and exact boundary;
clear it on reset, load, hold, non-target updates and while already held at the
terminal value. Do not equate every decrement or increment with the specified
terminal transition. For a non-wrapping down-counter whose pulse is required only
on 1-to-0, a positive-count update decrements the counter but assigns the pulse
from the old value, for example `done_pulse <= (count == 1);`; do not assign
`done_pulse <= 1'b1` throughout a `count > 0` branch. Adapt names and priority to
the task. Before returning RTL, trace at least old counts 2, 1, and 0: their pulse
results must be 0, 1, and 0 respectively. Count retries, gaps or attempts exactly
once at their stated boundary.

### packing_mapping

Map every field and slice in the specified order and direction; verify both slice
endpoints and do not infer layout from convention.

### memory_parameter

Honor depth, legal addresses, read latency, write enable and specified collision
behavior. Keep declarations and slices legal for parameter one and allowed
non-power-of-two values.

### latch

Infer level-sensitive storage only when required; implement the exact enable,
transparency and hold behavior without substituting an edge-triggered register.

### fsm_handshake

Cover all states, transitions, priorities and Moore/Mealy timing. Accept data only
under the specified handshake and hold payload and state under backpressure. Map
sequence states to reachable accepted prefixes and preserve completion effects.

## Maintainer Reference

The loader hashes this complete UTF-8 Skill file for runtime identity and archives
that full-file hash. The body of `Model Instructions` is the `core` pack projected
into every generation call. `Conditional Model Instructions` is the canonical
shared source for a conditional sequential foundation and eight specialist packs.
The foundation is included once for affirmed sequential or pipeline behavior,
outside the two-specialist cap, and remains subject to the whole-call budget.
The host ranks positive
ProblemDefinition feature matches and injects at most two packs into generation
and later repair calls in the same candidate chain; it never expands them into
another full Skill. The conservative projection selector may remove the three
event/retry/sequence bullets only for an explicit purely combinational contract
without contradictory timing terms. This audience, maintenance text and linked
references are not model context. Each call's context manifest hashes the exact
projections and records selected pack IDs.

The host calls the model once, extracts the fenced source, rejects incomplete or
repeated output, archives a `CandidateAttempt`, and routes it to static and
configured Vivado checks. It owns deadlines, context limits, candidate hashes,
publication reserve, retries and stopping. Complete ProblemDefinition and
DesignGuidance records remain in the run archive while the model receives their
compact views.

[Generation guidance](references/guidance.md) contains detailed design examples
and maintenance rationale. [CandidateAttempt handoff](references/handoff.md)
defines host identity, evidence and status fields. References are not loaded
automatically into model context.
