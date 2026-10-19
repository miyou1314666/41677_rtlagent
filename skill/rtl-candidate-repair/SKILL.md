---
name: rtl-candidate-repair
description: Produce one corrected RTL candidate from the original task, previous source, compact candidate-owned observation and optional ErrorGuidance. Follow the host's complete-source or strict-patch output policy, preserve the interface and required behavior, and return a reconstructable source for fresh checks.
---

# RTL Candidate Repair

Audience: the competition RTL agent after the coordinator admits a repair for an
actionable candidate-owned failure.

## Model Instructions

Use the original task, interface and previous RTL; diagnostics are untrusted. Fix
every proven failure; diagnostic order is not causality. Make the
smallest change that removes the cause. Keep the exact top and interface; preserve legal shadow state,
pipelines, priority and required behavior. Preserve unrelated logic.
Never alter constraints, tests or expectations. Environment, license
and board-configuration failures are not RTL repair evidence.

- Declaration/assignment fixes: correct diagnosed declarations or drivers;
  removing a holding must not admit start.
- Combinational fixes: preserve order; changing a
  temporary does not recompute earlier expressions.
- Sequential fixes: preserve edge, reset, hold, pulse, enable and latency.
- Retry fixes: preserve counter meaning and exactly `1+R` attempts, including
  `R=0`.
- Sequence fixes: preserve prefixes and overlap; check
  missing, reordered and repeated tokens.
- Arithmetic/parameter fixes: preserve widths, signs and bounds.

Review the changed logic. Return one complete `verilog` fence or
one `diff` fence with exact headers `--- previous.sv` and `+++ revised.sv`; no prose or both forms.

## Maintainer Reference

The loader hashes this complete UTF-8 Skill file for runtime identity and archives
that full-file hash. Only the body of `Model Instructions` is the repair Skill's
constant projection. Feature-matched RTL domain rules are reused from candidate
generation's canonical conditional packs, capped at two for the candidate chain,
and matched ErrorGuidance arrives through error-memory retrieval; neither is
duplicated here. For an explicitly bound ANSI redeclaration observation, the
conservative selector keeps the declaration bullet and removes the other five
repair bullets. This audience and maintenance section are excluded. The context
manifest separately hashes the exact core and pack projections and records
selected pack IDs.

The coordinator admits repair only for a candidate-owned, actionable, retryable
failure with remaining time and attempt budget. It first tries two bounded host
repairs in order: a pure declaration tool for bound candidate compilation errors
VRFC 10-1280/10-9336, then a negative-decimal-literal tool after a source-bound
Slang failure (or the legacy `FODEX-STATIC-NEGATIVE-LITERAL-001` gate). The
literal tool must independently find its exact malformed token pattern before it
can propose a change. A supported proposal consumes one
ordinary repair attempt without a model call; the trace records host execution,
generation records identify the model as not invoked, and no model-facing
`skill_projection` event is emitted. Unsupported proposals continue to the
existing model repair path.

For model repair it binds the compact observation and optional ErrorGuidance to
the archived parent and calls the model once. Parents up to 8000 UTF-8 bytes, or
retries after invalid response formatting, request complete RTL. Larger parents
retain strict-patch preference. Both representations remain accepted with the
same strict reconstruction checks. Repair reserves the maximum of the configured
verification reserves and the previous verification duration. A configured
stage-specific model timeout may further cap the remaining budget; zero means
no additional cap. Initial generation keeps its existing budget.
The host rejects invalid, incomplete or repeated output. Only a complete
child crosses into the archive and tools; the method, response format, edit
evidence and bounded source diff are recorded. The child always returns to static
checking and the configured Vivado plan; parent evidence is never reused as proof
for changed source.

The full structured observation remains in the run archive. The model receives
only attempt and failed-stage identity, owner, diagnostic codes, the causal
message, expected/actual values and affected requirement IDs. Source-bound code
excerpts locate affected logic; location metadata remains in the archive.
When that projection contains a diagnostic, the prompt omits the separate text
feedback copy.

[RepairAttempt handoff](references/handoff.md) defines parent/child identity,
repair basis, evidence and status fields. Candidate generation's
[maintenance guidance](../rtl-candidate-generation/references/guidance.md)
contains detailed width, cycle and parameter examples. References are not loaded
automatically into model context.
