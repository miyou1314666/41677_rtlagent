---
name: rtl-candidate-generation
description: Generate the first complete RTL implementation from the original problem, ProblemDefinition and selected DesignGuidance. Preserve the required interface and cycle behavior, then hand the source to the host for archival as a CandidateAttempt.
---

# RTL Candidate Generation

Audience: the competition RTL agent after problem decomposition and optional
design-memory retrieval. Generate one complete initial RTL implementation per
invocation. The coordinator owns retries and stopping.

## Model Instructions

Use the original problem and supplied interface as the authority for behavior
and ports. Requirement IDs label only currently referenced lines. Compact
problem additions contain explicit assumptions or a fallback interface. Apply
supplied DesignGuidance only where its preconditions fit; an empty list does not
relax the task.

Preserve every required behavior, mode, boundary, width, signedness, reset,
priority, latency, throughput, parameter domain and public interface detail.
Do not rename or reorder ports, narrow supported values, omit difficult cases,
or infer unstated behavior from a familiar circuit. Resolve any summary
discrepancy in favor of the original problem and explicit interface.

Choose the simplest complete structure that meets the task:

- Drive every combinational output on every required path. Use blocking
  assignments for combinational procedures and infer a latch only when the task
  explicitly requires level-sensitive storage.
- Use nonblocking assignments for clocked state and one procedural owner per
  stored signal. Match the exact edge, reset polarity and synchrony, reset value,
  enable/hold behavior and stated control priority. Derive simultaneous updates
  from the required pre-edge state and preserve cycle-visible timing.
- Establish operand and intermediate widths before arithmetic. Widen before an
  operation when its carry or full result is required; preserve specified
  truncation and distinguish signed arithmetic/overflow from unsigned carry.
- Keep declarations, slices, counters, indices and terminal comparisons valid
  over the complete allowed parameter range, including depth one and
  non-power-of-two boundaries where applicable.
- Preserve specified selection priority, X/Z behavior, memory read latency and
  collision behavior. Include every required helper module in the same
  self-contained synthesizable source.

Before answering, trace each requirement through its implementing expression or
state update. Check reset combined with other controls, terminal transitions,
pulse duration, signed boundaries, parameter extremes and the next accepted
transaction where relevant. Do not add or alter a testbench, constraints, test
expectations, archive metadata or verification claims.

Return only one complete `verilog` code fence containing the exact top module
and all required helpers. Return full module bodies and declarations, not a
patch, fragment, alternative proposal or explanation outside useful RTL comments.

## Maintainer Reference

The loader hashes this complete UTF-8 Skill file for runtime identity and
archives that full-file hash. Only the body of `Model Instructions` is projected
into a model call; this audience, maintenance text and linked references are not
model context. The call's context manifest separately hashes the exact projected
section.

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
