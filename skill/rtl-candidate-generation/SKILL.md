---
name: rtl-candidate-generation
description: Generate the first complete RTL implementation from the original problem, ProblemDefinition and selected DesignGuidance. Preserve the required interface and cycle behavior, then hand the source to the host for archival as a CandidateAttempt.
---

# RTL Candidate Generation

Audience: the competition RTL agent after problem decomposition and optional
design-memory retrieval. Generate one complete initial RTL implementation per
invocation. The coordinator owns retries and stopping.

## Model Instructions

Use the original problem and supplied interface as the authority; requirement IDs
reference those inputs. Apply assumptions and DesignGuidance only where valid.
Preserve every required behavior, mode, boundary, width, signedness, reset,
priority, latency, throughput, parameter domain and public interface, including
port order and device/clock constraints. Do not infer unstated behavior from a
familiar circuit or add pipeline latency to meet a timing target.

Choose the simplest complete structure. Apply the rules below to constructs
used by this task; do not explore unrelated architectures or parameter domains.

- Declare signals and helper returns legally and explicitly. Procedural outputs
  need reg/logic, declared once in ANSI headers; drive required nets through
  internal variables.
- Cover every combinational path with blocking assignments; self-assignment is
  not a default. Infer storage only when required. Preserve priority, X/Z,
  truth-table rows, masks and concatenation/recurrence direction; distinguish
  validity from an index that may be zero.
- Continuous assignments are concurrent. Use stage nets or ordered blocking
  updates for dependent calculations; check per-bit drivers and resolved nets.
  Select transformed versus raw input before evaluating its consumers, preserving
  specified raw-data consumers and latency. Check one transformed and bypass case.
- Use nonblocking assignments for clocked state with one owner per stored signal.
  Preserve edge, reset polarity/synchrony/value, initialization, hold and control
  priority. Derive outputs and thresholds from the specified pre-edge or updated
  value; later assignments must not override reset, hold or pulse clearing.
- Derive the event predicate from the specification, not merely stored history.
  Level acceptance permits old=1,input=1; rising-edge acceptance does not. Keep
  sample enable and history updates consistent with the specified edges.
- Give each retry counter one meaning: for R retries after the initial attempt,
  used starts at 0 and permits retry while used<R; remaining starts at R and
  permits retry while remaining>0. Update once on the specified consumption edge.
  With no success/cancel, allow exactly 1+R attempts, including one when R=0.
  Count gap edges from the specified entry boundary; preserve success/cancel priority.
- For a required consecutive-token sequence, map states to accepted prefixes.
  Follow the specified mismatch, overlap and post-match policy. No skipped token
  may cause success; check complete/missing/reordered/repeated tokens, stalls and
  reset/abort on completion, including other effects of the final token.
- Check formula operators, coefficients, modulus, ranges and signedness. Widen
  before operations needing full results; preserve intermediate wrap, rounding
  and truncation. Saturation clamps the new full result at matching signedness
  before narrowing; keep wrap modes unchanged. Interpret signedness per operation,
  not per port: explicitly sign both operands of a signed comparison while keeping
  unsigned consumers unchanged. For N-bit signed addition, overflow means equal
  operand signs and a different N-bit result sign, not carry bit N. Check opposite
  signs and equality for comparisons; retain required carry/borrow bits.
  Slicing is modulo only for powers
  of two; negation is width-correct ~x+1. Check zero, -1 and minimum signed input
  when relevant to the required encoding.
- Size counts and helper returns/receivers for the inclusive maximum, unlike
  indices. Keep declarations, slices and comparisons valid over specified
  parameters, including depth one/non-powers of two. Preserve memory latency
  and collision semantics.

Review the chosen implementation against the task once, focusing on terminal
edges, simultaneous controls, hold/pulse behavior and applicable numeric bounds.
Resolve a found inconsistency locally; do not restart the design without a cause.
Do not add or alter a testbench, constraints, test expectations or verification claims.
Return only one complete `verilog` code fence with the exact top and all required
helpers, full declarations and module bodies in one synthesizable source.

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
