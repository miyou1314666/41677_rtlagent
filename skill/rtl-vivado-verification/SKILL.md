---
name: rtl-vivado-verification
description: Run one configured Vivado verification of a statically eligible archived candidate, retain stage evidence, and return a VerificationObservation with outcome, failure cause and established scope.
---

# RTL Vivado Verification

Audience: the competition RTL agent after static checks pass for a candidate.

The host invokes the injected verifier once for this candidate and records the
result. Use the archived RTL and the verification plan fixed for this attempt.
The coordinator handles the next attempt, selection and publication.

## Inputs and Stage Relationship

- An archived `CandidateAttempt` from generation or repair and a passing
  `StaticObservation` with the same attempt ID and candidate hash.
- `ProblemDefinition.verification_obligations` and original input references.
- The configured verifier, language mode, Vivado version, FPGA part, clocks,
  constraints and stage deadline within `SolveState.time_budget.work_deadline`.
- A previously frozen testbench and its origin/hash when simulation is enabled.
- An attempt-owned workspace and archive destination.

Candidate generation and repair currently produce one `candidate.sv` with the
DUT and helpers. The source hash uses the same definition throughout these
stages. DUT-only verification runs compilation, elaboration and synthesis;
behavioral simulation is available through the separately configured frozen
self-test path. Record which path this attempt uses.

## Procedure

### 1. Confirm Inputs and Plan

Check the archived candidate identity against the static result. Freeze the
stage sequence, top names, source roles, tool configuration, testbench hash,
completion markers and time limits before execution. Use the run's part and
constraints. A clock used by the testbench and a synthesis clock constraint
serve different purposes; record the ones actually supplied to each tool.

For a frozen testbench, check its bytes before and after execution. Keep its
expected values, assertions and stimulus fixed through the candidate repair
sequence. A testbench correction needs a separately identified plan based on
the original requirements.

### 2. Execute the Configured Stages

Use a fresh attempt-owned tool workspace with staged copies of the inputs and
their hashes. The configured backend owns process launch, deadlines and cleanup.
Run stages in order and stop dependent stages after a blocking failure.

| Stage | Main question | Evidence |
| --- | --- | --- |
| `preflight` | Are the requested installation, version and part available? | Tool/version/part result and log |
| `compile` | Does the tool accept the source syntax and declarations? | `xvlog` result and diagnostics |
| `elaborate` | Can the configured top, parameters and hierarchy be resolved? | `xelab` result and diagnostics |
| `simulate` | Does the frozen testbench's expected behavior match this DUT? | Self-check result, completion marker and configured waveform files |
| `synthesize` | Can the DUT be mapped by synthesis under this configuration? | Synthesis result, checkpoint and configured reports |

A stage passes when its process result, diagnostics, configured completion marker
and required artifacts agree. Record unexecuted dependent stages as `not_run`.
Read [evidence interpretation](references/evidence.md) when simulation,
synthesis or warning classification needs closer inspection.

### 3. Describe Behavioral Evidence

When simulation runs, identify the failing assertion or check and keep any
reported expected/actual values, event time, signal context and related
requirement IDs. For sequential mismatches, inspect stimulus timing and the
sampling point as well as the DUT logic. The frozen testbench remains the input
to this verification attempt.

State what the available checks exercised: reset, control priority, boundaries,
latency or other declared obligations. Record coverage from retained tests and
results. Model-generated tests carry `model_proposed_unreviewed` coverage;
provided or human tests need evidence of independent review before receiving
`independent` coverage. A DUT-only pass leaves functional behavior unverified.

### 4. Describe Synthesis Evidence

Record the actual target, constraints, resources, black-box findings, inferred
storage and reported DRC scope. Required level-sensitive storage is a design
requirement; compare latch findings with that requirement. A constant or direct
connection can optimize to very little hardware, so interpret empty-design
policy failures against the original function.

Use timing reports only for the constraints and design stage they cover.
Missing clocks leave the affected paths unconstrained. Synthesis timing is an
estimate; post-route timing closure and bitstream readiness need their own
executed flows. Record deferred board checks explicitly.

### 5. Classify the Result

Use `passed` for completion of every required stage, `failed` for an established
blocking failure, `unavailable` for a required capability that could not run and
`unknown` when the evidence is inconclusive.

Determine cause from the first causal diagnostic and input role. Use the
existing cause values in the [handoff](references/handoff.md): candidate,
testbench, configuration, tool, environment, license, invocation, cancellation
or internal; successful results use `none`.

A candidate-owned diagnostic is actionable when a source correction can address
the observed failure while preserving the requirements. The coordinator also
checks remaining time and attempts before allowing repair. Keep broad symptom
messages separate from established causes; archive later diagnostics for context.

### 6. Retain the Observation

Archive the structured tool result, stage logs, input hashes, scripts and
artifacts that were produced, together with cancellation and cleanup results.
Then build one `VerificationObservation` tied to the same source and plan.
If evidence storage or identity checks fail, report an internal, inconclusive
observation with the retained failure details.

List established stages and requirements separately from unfinished or
unsupported scope. The coordinator sends a successful observation to
`rtl-candidate-selection`; an actionable candidate failure may go to
`rtl-error-memory-retrieval`, repair and fresh static checks. Tool or environment
failures retain their own cause and proceed under the coordinator's selection
and publication policy. RTL repair requires a candidate-owned, actionable,
retryable observation and remaining budget.

## Output

The [VerificationObservation handoff](references/handoff.md) retains the existing
schema and status vocabulary. Keep summaries bounded and point to the complete
run evidence. This stage's result describes the configured verification; final
selection, official evaluation and experience extraction consume that scope.
