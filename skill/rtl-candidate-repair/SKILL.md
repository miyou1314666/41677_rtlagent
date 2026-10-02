---
name: rtl-candidate-repair
description: Repair one archived RTL candidate from a candidate-owned actionable diagnostic and bounded ErrorGuidance, producing a new complete hashed CandidateAttempt that preserves all original requirements. Do not alter tests, overwrite attempts, verify the repair or loop without coordinator approval.
---

# RTL Candidate Repair

Audience: the competition RTL agent after a static or Vivado failure has been
classified as candidate-owned, actionable and retryable and optional error
guidance has been retrieved.

Status: the competition runtime invokes this stage within the bounded retry
loop, supplies the current observation, and archives a distinct child attempt
with a bounded change summary.

## Scope

Use one trustworthy current diagnostic to generate one complete replacement RTL
source set while preserving the original interface and every unaffected
requirement. Archive it as a child attempt; later stages decide whether it works.

Do not:

- repair a testbench-, configuration-, tool-, environment-, license-,
  invocation-, cancellation-, input- or internal-owned failure;
- modify a frozen testbench, expected value, assertion or acceptance threshold;
- optimize unrelated code or reduce supported behavior to remove a failure;
- apply error memory as proof of the current cause;
- return only a patch, explanation or partial module;
- overwrite the failed attempt or claim the repair passed;
- make more than one model call per invocation.

## Required Inputs

Require:

- ready `SolveState`, positive work budget and unused repair/candidate allowance;
- immutable original problem/interface/evidence sources;
- unchanged `ProblemDefinition` and its complete requirements/ambiguities;
- the archived failed `CandidateAttempt` and its source hashes;
- a same-candidate `StaticObservation` or `VerificationObservation` with
  candidate ownership, actionable evidence and `retryable=true`;
- `ErrorGuidance` in `matched`, `empty`, or coordinator-approved memoryless
  fallback state;
- injected model configuration, prior candidate hashes and run-owned storage.

Stop without a model call when provenance does not agree, the diagnostic is not
candidate-owned, the repair limit is exhausted or publication reserve has begun.

## Repair Procedure

### 1. Revalidate Failure And Candidate

Recompute the failed candidate's source/manifest hashes and resolve the retained
diagnostic evidence. Confirm the observation belongs to this exact attempt and
that no later observation already supersedes it. Preserve failure outcome and
cause; repair permission does not make the old candidate eligible.

### 2. Define The Repair Objective

State the smallest evidence-supported objective using diagnostic code/stage,
source location, expected/actual behavior and affected requirement IDs. Also
list every interface field and unaffected requirement that must remain unchanged.

Do not infer a root cause solely from an error lesson. If current evidence
supports multiple causes, request a solution that addresses the observation
without claiming an unsupported diagnosis, or return `unsupported` when a safe
bounded repair cannot be described.

### 3. Build A Bounded Repair Context

Include the original sources, `ProblemDefinition`, complete previous RTL,
structured diagnostic, retained evidence references and only eligible
`ErrorGuidance`. Do not include unrelated raw logs, hidden evaluator material or
complete historical answers.

Tell the model to return one complete supported RTL source set with the exact
public interface. The model may restructure code when necessary for the supported
cause, but it must explain the intended change in bounded metadata rather than
embedding prose in source.

### 4. Invoke The Model Once

Cap timeout/output by the repair-stage and work deadlines. Record sanitized model
identity, parameters, finish reason, usage and request reference. A transport
failure, timeout or incomplete finish produces no child candidate.

### 5. Extract And Compare Complete RTL

Apply the same completeness rules as initial generation. Compute per-file and
canonical manifest hashes. Reject unchanged output and any hash already present
in run history as `repeated`, even when model prose or filename ordering differs.

Derive a bounded source diff between the parent and proposed child. Use it to
identify changed files/regions and detect unexpected public-interface changes;
the diff is evidence of change, not evidence that the cause was fixed.

### 6. Archive A Child Attempt

Create a new immutable attempt directory and atomically retain:

- new attempt ID and `parent_attempt_id`;
- complete source set, per-file hashes and canonical candidate hash;
- diagnostic/observation reference and affected requirement IDs;
- used error-guidance IDs;
- bounded diff/change summary;
- model provenance and generation result;
- explicit `origin = repair` and repair index.

Never replace the parent. If archival verification fails, return
`archive_failed` and do not run checks against mutable repair output.

### 7. Return For Full Rechecking

Return `repaired` only after re-reading the archived child and verifying hashes.
Set all static/Vivado eligibility and verification fields to undecided. The
coordinator must route the child to static gates, not directly to the failed
stage and never directly to selection as verified.

## RepairAttempt Handoff

Return one JSON-compatible object with this logical shape:

```json
{
  "schema_version": 1,
  "status": "repaired | unsupported | incomplete | repeated | model_unavailable | deadline | archive_failed",
  "attempt_id": "attempt_002_or_null",
  "parent_attempt_id": "attempt_001",
  "origin": "repair",
  "repair_index": 1,
  "candidate_hash": "sha256:..._or_null",
  "sources": [
    {
      "role": "rtl",
      "filename": "candidate.sv",
      "content_hash": "sha256:...",
      "archive_ref": "run_owned_reference"
    }
  ],
  "repair_basis": {
    "observation_ref": "run_owned_reference",
    "diagnostic_codes": [],
    "affected_requirement_ids": [],
    "preserved_requirement_ids": [],
    "error_guidance_ids": []
  },
  "change": {
    "changed_files": [],
    "diff_ref": "run_owned_reference_or_null",
    "summary": "bounded claimed intent, not a verification result"
  },
  "generation": {
    "model_identity": "configured_model",
    "finish_reason": "provider_finish_reason",
    "usage": {"input": null, "output": null, "unit": "tokens"},
    "request_ref": "sanitized_run_owned_reference"
  },
  "failure": null
}
```

For any status other than `repaired`, do not emit a new attempt ID or claim a
child was archived.

## Stop Conditions

Return without repair when the deadline/reserve or attempt limits are reached,
the same candidate repeats, the diagnostic is unknown/nonactionable, the failure
is not candidate-owned, a safe complete repair cannot be formulated or the model
cannot return a complete source set. The coordinator records the exact stop
reason and proceeds to selection/publication policy.

## Completion Gate

Complete with `repaired` only when a distinct complete child source set is
immutably archived and linked to its parent and diagnostic. No correctness claim
is made until the child passes new static and configured Vivado observations.
