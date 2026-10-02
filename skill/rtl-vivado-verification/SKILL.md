---
name: rtl-vivado-verification
description: Verify a statically eligible archived RTL candidate with the injected Vivado flow under a bounded plan, retaining immutable evidence and separating outcome, failure ownership, retryability and established scope. Do not edit RTL, weaken a frozen testbench or start repair.
---

# RTL Vivado Verification

Audience: the competition RTL agent after static gates pass for an archived
candidate. This Skill governs one configured verification invocation; the
coordinator owns retries and repair decisions.

Status: the competition runtime invokes this stage only after static eligibility,
archives the structured tool evidence, and persists `VerificationObservation`.

## Scope

Run only the configured Vivado verification stages against the exact archived
candidate and, when supplied, the exact frozen testbench. Preserve results and
artifacts before cleanup, then state precisely what passed, failed or was not
established.

Do not:

- edit the candidate, testbench, assertions or expected values;
- generate a new testbench after observing the candidate;
- retry a tool or start RTL repair without a coordinator decision;
- interpret compilation or synthesis success as functional correctness;
- interpret a model-generated self-test as official/independent coverage;
- report implementation, timing closure, bitstream or hardware success when the
  configured flow did not establish it;
- run visualization or GUI schematic export as part of candidate acceptance.

## Required Inputs

Require:

- an archived `CandidateAttempt` and a passing `StaticObservation` for the same
  attempt/hash;
- `ProblemDefinition.verification_obligations` and original-source references;
- injected verifier identity, declared verification scope/configuration and a
  stage deadline capped by `SolveState.work_deadline`;
- a provided or previously frozen self-checking testbench when behavioral
  simulation is configured, including its origin, hash and requirement mapping;
- a new attempt-owned verification workspace and archive destination.

If no trustworthy behavioral oracle/testbench exists, do not invent one in this
stage. Run only the configured independent scope and report behavior as not
established.

## Verification Procedure

### 1. Validate Identity And Plan

Recompute candidate and manifest hashes from the archive. Validate that the
static observation names the same attempt and is eligible. Freeze the
verification plan before execution: stages, inputs, top names, testbench,
pass/failure markers, execution backend and per-stage/total budgets.

Verify the frozen testbench hash immediately before and after the flow. A changed
testbench invalidates the observation and is not an RTL failure.

### 2. Allocate An Isolated Workspace

Create a fresh attempt-owned EDA directory. Stage immutable copies of every RTL,
testbench and supported configuration input and record their source/archive
hashes. Never reuse another attempt's generated project, compiled snapshot or
result file.

The execution backend receives a controlled environment, argument vector,
working directory and deadline. The outer supervisor owns hard cancellation;
retain whether child-process cleanup actually completed.

### 3. Execute The Frozen Stage Sequence

Run the configured stages in order, stopping dependent stages after the first
blocking failure. A typical configured scope may include preflight, compile,
elaborate, behavioral simulation and synthesis, but report only stages that
actually ran.

For each stage require all configured success evidence: process result, no
blocking diagnostic, required completion marker and required artifacts. A zero
exit code or success token alone cannot override a fatal diagnostic, timeout,
cleanup failure or missing artifact.

### 4. Evaluate Behavioral Evidence

When simulation runs, map self-check labels to
`ProblemDefinition.verification_obligations`. Preserve expected/actual values,
event time and signal context from trustworthy assertions. Unknown or untested
obligations remain unverified.

Treat a model-generated testbench as `model_proposed_unreviewed` coverage unless
independent review establishes more. Do not report official hidden-test coverage.
A suspected testbench defect stops this verification plan; it must not be fixed
after seeing the candidate and rerun under the same frozen-plan identity.

### 5. Evaluate Synthesis Evidence

Record whether synthesis completed, whether the design was nonempty, unresolved
black boxes, inferred resources and actual reported DRC scope. Deferred or
unconfigured board checks remain explicit. Estimated synthesis timing is not
timing closure, and synthesis does not establish bitstream readiness.

Do not reject a candidate merely because a generic style rule dislikes a
construct that the problem explicitly requires. In particular, level-sensitive
storage supported by `ProblemDefinition` is not automatically a candidate defect
just because a checker reports an inferred latch; classify an incompatible
verifier policy separately from RTL behavior.

### 6. Classify Outcome And Cause Separately

Use outcome:

- `passed`: every required stage in the frozen plan passed;
- `failed`: retained evidence establishes a blocking failure;
- `unavailable`: a required verifier capability could not be invoked;
- `unknown`: execution/evidence cannot support a reliable verdict.

Use one primary cause owner: `none`, `candidate`, `testbench`, `configuration`,
`tool`, `environment`, `license`, `invocation`, `cancellation` or `internal`.
Candidate failure examples include supported compile errors and verified
behavior mismatches. Missing tools, corrupt result schemas and altered testbenches
are not candidate failures.

Set `retryable=true` only when the primary cause is candidate-owned, the
diagnostic is actionable, a changed candidate could address it and retry/time
budgets remain. A failed candidate stays ineligible even when not retryable.

### 7. Retain Evidence Before Cleanup

Archive the raw structured result, stage logs, staged-input manifest, scripts,
waveforms and synthesis artifacts that actually exist, each with a content hash.
Retain cancellation and cleanup evidence. Never delete the only copy of a
failure log.

The structured observation references archived evidence; it does not embed
unbounded raw logs. If archiving or hash verification fails, return `unknown`
with `internal` ownership rather than claiming the tool result was preserved.

### 8. State The Established Scope

List requirements and verification layers established by this invocation, plus
every configured or relevant scope not established. `passed` applies only to the
frozen plan. Keep selected, verified, official acceptance, timing closure and
bitstream readiness as distinct states.

## VerificationObservation Handoff

Return one JSON-compatible object with this logical shape:

```json
{
  "schema_version": 1,
  "attempt_id": "attempt_001",
  "candidate_hash": "sha256:...",
  "plan_id": "frozen_plan_id",
  "outcome": "passed | failed | unavailable | unknown",
  "cause": {
    "owner": "none | candidate | testbench | configuration | tool | environment | license | invocation | cancellation | internal",
    "kind": "stable_cause_code",
    "retryable": false,
    "actionable": false
  },
  "stages": [
    {
      "name": "preflight | compile | elaborate | simulate | synthesize",
      "outcome": "passed | failed | unavailable | unknown | not_run",
      "diagnostic_codes": [],
      "stable_phrases": [],
      "duration": null,
      "evidence_refs": []
    }
  ],
  "diagnostic": {
    "summary": "bounded evidence-based diagnostic",
    "source_ref": null,
    "location": null,
    "requirement_ids": [],
    "expected": null,
    "actual": null
  },
  "scope": {
    "established": [],
    "not_established": [],
    "testbench_origin": "provided | human | model | absent",
    "coverage_status": "independent | model_proposed_unreviewed | absent",
    "timing_closure": "verified | not_verified",
    "bitstream_ready": false
  },
  "artifact_manifest_ref": "run_owned_reference_or_null"
}
```

## Completion Gate

Complete only after input identity, frozen-plan identity, raw result and retained
evidence agree. The coordinator routes only a candidate-owned, actionable,
retryable failure to error-memory retrieval and repair. Other failures stop RTL
repair and proceed according to selection/publication policy.
