---
name: rtl-vivado-verification
description: Execute the current DUT-only Vivado path for a statically passing candidate and map retained tool evidence into a bounded VerificationObservation.
---

# RTL Vivado Verification

Audience: the competition RTL agent after a candidate passes the current static
gates. The host invokes one configured verifier for that attempt.

## Attempt Plan

Before invocation, the runtime writes `verification-plan.json` containing the
attempt ID and candidate hash, verifier identity, DUT top, stage names, a null
testbench field, latch policy and remaining total timeout. Its plan ID is a
short SHA-256-derived identity over those fields.

The current plan does not record language mode, Vivado version, FPGA part, clock
constraints or XDC identity. Those settings must be read from the retained tool
report and scripts when present; do not claim they were frozen by the plan.

The plan runs `preflight`, `compile`, `elaborate`, and `synthesize`.
The current defaults are Vivado `2026.1` and part `xczu3eg-sbva484-1-e`.
The competition runtime does not generate or execute a self-testbench.

## Current DUT-only Path

The built-in candidate verifier stages one `solution.sv`, checks exact Vivado
version and part availability, runs `xvlog -sv`, runs `xelab` on the DUT top and
performs out-of-context synthesis. It produces a checkpoint, utilization report
and timing summary.

During synthesis it adds a 5 ns clock only to input ports named exactly `clk` or
`clock`. It does not consume a task XDC. A pass establishes tool acceptance for
the executed compile/elaborate/synthesis path; its report explicitly leaves
functional correctness unverified.

## Retention and Consistency Checks

The runtime retains the structured report before accepting a pass. A reported
pass becomes `unknown` if there is no retained report, if the archive's source
identity disagrees, or if the report lacks the complete ordered set of successful
stages required by the plan. A non-pass that conflicts with an archive record
claiming successful verification also becomes `unknown`.

Only stages present in the report are copied into `VerificationObservation`.
The current mapper does not synthesize explicit `not_run` records for dependent
stages omitted after an early failure.

For each copied stage, process success maps to `passed`; timeout or cleanup
failure maps to `unavailable`; other unsuccessful records map to `failed`.
Diagnostic codes come from structured evidence and recognized bracketed Vivado
codes. Stage log references and duration are retained when available;
`stable_phrases` is currently empty.

## Outcome and Cause Mapping

`VerificationObservation.outcome` is the verifier's final status. Cause ownership
currently follows this order:

- pass: `none`;
- timeout/deadline: `cancellation`;
- cleanup failure: `environment`;
- an `unknown` result beginning `Frozen testbench needs review;`: `testbench`;
- other `failed`: `candidate`;
- `unavailable`: `license` only for recognized license phrases, otherwise
  `environment`;
- remaining cases: `internal`.

Only a candidate-owned retryable failure is marked actionable/retryable for RTL
repair. This mapping is conservative but does not perform full source-role causal
analysis for every diagnostic.

On an overall pass, `scope.established` lists successful `compile`, `elaborate`,
`simulate` and/or `synthesize` stages found in the report. The current
`not_established` list is limited to `functional_behavior`, `timing_closure`,
`bitstream` and `hardware`; it does not imply complete requirement coverage.
Timing closure, bitstream readiness and hardware operation remain unverified
unless explicit report fields say otherwise.

See the [VerificationObservation handoff](references/handoff.md) and
[evidence interpretation](references/evidence.md). Their richer review advice
does not add stages, constraints or coverage mappings to this implementation.
