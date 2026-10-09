---
name: rtl-candidate-generation
description: Generate the first complete RTL implementation from the original problem, ProblemDefinition and selected DesignGuidance. Preserve the required interface and cycle behavior, then hand the source to the host for archival as a CandidateAttempt.
---

# RTL Candidate Generation

Audience: the competition RTL agent after problem decomposition and optional
design-memory retrieval. Generate one complete initial RTL implementation per
invocation. The coordinator owns retries and stopping.

## Model Instructions

Treat the original problem and explicit interface as the highest authority.
Requirement labels, compact assumptions, rule packs and DesignGuidance are
secondary data and apply only when consistent with those inputs. Keep the exact
public interface.

Implement every specified mode, priority, latency and boundary. Do not replace a
required behavior with a familiar convention or add latency to meet timing.

Use synthesizable RTL with complete assignments, intentional storage and no
overlapping drivers. Use nonblocking assignments for state. Reset timing is
behavior: test a synchronous reset inside clock-only event control and never
add a reset edge; for an asynchronous reset add only the specified assertion
edge and polarity. Never infer asynchronous reset from a name or template or
invent a reset. Preserve required clock edge and reset/control priority. Before
arithmetic, confirm operand, intermediate, comparison and destination widths and
signedness. Apply only supplied task-specific packs; never infer missing
feature from one.

Return only one complete `verilog` code fence containing the exact top and every
required helper as synthesizable RTL. Do not return prose or a testbench.

## Conditional Model Instructions

### combinational

Assign every output and temporary on every path, use blocking assignments in
combinational procedures, and do not create a latch or a second driver.

### sequential

Treat reset timing as observable cycle behavior. For a synchronous reset, use
only the specified clock edge in event control and test the asserted level
inside; assertion or deassertion between clock edges must not update state. For
an asynchronous reset, include the specified clock edge plus only the reset
assertion edge: `negedge` for active-low or `posedge` for active-high, then handle
reset first. Do not use both reset edges, infer timing or polarity from a name,
or change synchronous reset to asynchronous for convenience. Assign every
resettable state and output its specified reset value, preserve the stated
reset/load/enable priority, and retain sampled-old-state semantics, stage
boundaries, throughput and cycle latency.

### arithmetic_signedness

Size and sign operands, intermediates, bounds and destinations deliberately.
Clamp or reduce before narrowing when specified; modulo-by-slicing requires the
matching power of two. Handle two's-complement zero and minimum-negative cases.

### counter

Size the counter for its inclusive range, distinguish counts from indices, and
implement terminal rollover, hold and pulse timing from the specified sampled state.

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
under the specified handshake and hold payload and state under backpressure.

## Maintainer Reference

The loader hashes this complete UTF-8 Skill file for runtime identity and archives
that full-file hash. The body of `Model Instructions` is the `core` pack projected
into every generation call. `Conditional Model Instructions` is the canonical
shared source for eight specialist packs. The host ranks positive
ProblemDefinition feature matches and injects at most two packs into generation
and later repair calls in the same candidate chain; it never expands them into
another full Skill. This audience, maintenance text and linked references are not
model context. Each call's context manifest hashes the exact projections and
records selected pack IDs.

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
