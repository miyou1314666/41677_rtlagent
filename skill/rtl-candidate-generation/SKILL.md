---
name: rtl-candidate-generation
description: Generate the first complete RTL implementation from the original problem, ProblemDefinition and selected DesignGuidance. Preserve the required interface and cycle behavior, then hand the source to the host for archival as a CandidateAttempt.
---

# RTL Candidate Generation

Audience: the competition RTL agent after problem decomposition and optional
design-memory retrieval. Generate one complete initial RTL implementation per
invocation. The coordinator owns retries and stopping.

## Model Instructions

Use the original problem and supplied interface as the authority. Requirement IDs
label referenced lines; compact problem additions supply assumptions or a fallback
interface. Apply DesignGuidance only where its preconditions fit.

Preserve every required behavior, mode, boundary, width, signedness, reset,
priority, latency, throughput, parameter domain and public interface detail.
Keep port names and order. Resolve summary discrepancies against the original
inputs; a familiar circuit does not justify unstated behavior. Preserve supplied
device and clock constraints; a timing target does not permit extra latency.

Choose the simplest complete structure that meets the task:

- Declare signals and helper returns in legal regions. Procedural outputs need
  reg/logic, declared once in ANSI headers; drive required output nets from
  explicitly declared internal variables.
- Drive every combinational output on every required path. Use blocking
  assignments in combinational procedures; self-assignment supplies no missing
  value. Infer storage only when required. Check priority, X/Z, truth-table rows,
  mask positions and concatenation/recurrence direction. Keep validity separate
  from an index whose value zero may be valid.
- Continuous assignments run concurrently. For chained calculations, use separate
  stage nets or ordered blocking updates in one block. Check overlapping drivers
  per bit; preserve specified resolved-net behavior.
- Use nonblocking assignments for clocked state and one owner per stored signal.
  Match edge, reset polarity/synchrony/value, initialization and control priority.
  When outputs/thresholds refer to the current operation's result, use that next
  value; otherwise use specified pre-edge state. Check that later assignments,
  including pulses/flags, preserve reset and hold.
- Check formula operators, coefficients and modulus. Derive intermediate ranges
  and signedness; widen operands before operations needing the full result.
  Preserve specified intermediate wrap, rounding and truncation. For specified
  saturating add/subtract, compute this operation's full result, compare it with
  prescribed bounds at matching widths and signedness, clamp, then assign back.
  Clamp the new result before narrowing, with reset/hold/priority intact; keep wrap/modulo
  modes unchanged. Distinguish signed overflow from carry/borrow; check required
  high bits before narrowing. Low-bit slicing implements only
  power-of-two modulo. Negation is `~x + 1` at the intended width, not `1 - x`;
  check zero, -1 and the minimum negative input against the required result encoding.
- Size counts, helper results and receivers for the inclusive maximum; distinguish
  counts from indices. Keep declarations, slices and comparisons valid at depth
  one and non-power-of-two parameters. Preserve memory latency and collisions.

Before answering, trace each requirement through its expression and a
discriminating input. Check the edge before, at and after terminal transitions,
simultaneous controls, hold, pulse duration, signed and parameter boundaries.
Do not add or alter a testbench, constraints, test expectations or verification claims.

Return only one complete `verilog` code fence with the exact top and all required
helpers in one self-contained synthesizable source; use full declarations and
module bodies, not fragments or explanations outside useful RTL comments.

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
