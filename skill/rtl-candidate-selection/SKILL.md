---
name: rtl-candidate-selection
description: Select and atomically publish the strongest eligible archived RTL candidate, or the required empty result, from all attempt evidence under the deadline and publication policy, producing an explicit SelectionRecord. Do not repair, rerun verification or label unverified work as verified.
---

# RTL Candidate Selection And Publication

Audience: the competition RTL agent when checks pass or generation/repair must
stop. This Skill is the only solve stage that chooses and publishes the final
candidate.

Status: the competition runtime invokes this stage for every stop path and
persists `SelectionRecord`; unverified publication requires the explicit host
policy flag.

## Scope

Evaluate all immutable attempts and their observations, select the strongest
eligible result under explicit policy and publish it before the hard deadline.
If none is eligible, publish the required empty result and retain why.

Do not:

- generate, edit, repair or rerun a candidate;
- select the latest attempt merely because it is latest;
- select any candidate with a retained `failed` static or verification verdict;
- convert `unknown`, `unavailable`, missing evidence or unrun scope into passed;
- claim official acceptance, timing closure or hardware readiness without
  evidence that established it;
- expose testbenches, hidden evaluator material, credentials or internal logs in
  the official solution output;
- begin experience extraction before publication safety is established.

## Required Inputs

Require `SolveState`, the immutable original-source identity, all archived
`CandidateAttempt` records, every same-candidate static/Vivado observation,
current remaining hard-deadline budget, publication policy, archive integrity
capability and the official output boundary.

Selection may also receive no attempts after blocked initialization/problem
decomposition or repeated generation failure; that is a valid empty-result case.

## Selection Procedure

### 1. Freeze The Selection Inventory

Stop accepting new candidate/observation records. Enumerate attempts by immutable
attempt ID and canonical hash, associate only observations whose attempt/hash
matches and record the solve stop reason. Missing or conflicting associations are
internal evidence failures, not candidate passes.

### 2. Revalidate Archive Integrity

For each candidate under consideration, recompute source and manifest hashes and
verify required observation/artifact references. Exclude a candidate whose only
source or decisive evidence is missing, mutable or cross-attempt. Preserve the
integrity failure separately.

### 3. Determine Eligibility

Use these rules:

- any retained candidate-specific `StaticObservation.status = failed` rejects
  that candidate;
- any retained candidate-specific `VerificationObservation.outcome = failed`
  rejects that candidate, regardless of retryability;
- a complete configured verification plan with `outcome = passed` is verified
  only to its recorded scope;
- `unknown`, `unavailable`, skipped or absent verification never counts as
  passed;
- a structurally passing but incompletely verified candidate is eligible only
  when `publication_policy.allow_unverified = true` and its unverified scope is
  recorded explicitly;
- a candidate that did not pass required static gates is never eligible through
  the unverified path.

Selection eligibility and verification status are distinct fields. Unverified
publication is a policy exception, not a weakened definition of verification.

### 4. Rank Eligible Candidates

Rank deterministically by evidence, in this order:

1. completed required verification plan over unverified publication;
2. broader mapped coverage of mandatory requirements and configured stages;
3. fewer unknown/unavailable observations and unresolved evidence gaps;
4. stronger independent oracle provenance over model-proposed unreviewed tests;
5. fewer material warnings within the same established scope;
6. earlier attempt ID as a stable tie-break when evidence is otherwise equal.

Do not rank by code aesthetics, model confidence or unsupported claims. A newer
repair loses to an earlier candidate when its evidence is weaker.

### 5. Build The Publication Package

Copy the selected source from immutable archive storage into a staged publication
location and verify hashes again. Emit only the externally required solution
shape. Keep internal evidence, testbench and metadata in the run archive.

When no candidate is eligible, stage the exact empty-result representation
required by the output contract. Do not publish a known failing candidate merely
to avoid an empty answer.

### 6. Publish Atomically

Within the publication reserve, atomically commit the solution output and its
selection record through the output/archive boundary. Never report success from
a partially written package. If output publication succeeds but internal record
publication fails, retain a typed `publication_failed` condition and do not
claim the solve is safely complete until the boundary's recovery policy resolves
the state.

### 7. Record The Decision

Record selected attempt/hash or empty result, eligibility evidence, rejected
attempt reasons, actual verification scope, unverified status, stop reason,
knowledge snapshot, invoked Skill IDs, retrieved memory IDs and publication
hash/reference. Keep diagnostics bounded and point to archived evidence.

## SelectionRecord Handoff

Return one JSON-compatible object with this logical shape:

```json
{
  "schema_version": 1,
  "status": "published | published_empty | publication_failed",
  "selected_attempt_id": "attempt_001_or_null",
  "selected_candidate_hash": "sha256:..._or_null",
  "selection": {
    "eligible": true,
    "verification_status": "passed_recorded_scope | unverified | none",
    "required_plan_complete": true,
    "unverified_publication": false,
    "ranking_basis": [],
    "requirement_coverage": [],
    "verification_scope": [],
    "unverified_scope": []
  },
  "rejected_attempts": [
    {
      "attempt_id": "attempt_002",
      "reason_codes": []
    }
  ],
  "solve_stop_reason": "checks_passed | deadline | attempt_limit | repeated_candidate | blocked | nonretryable_failure | other",
  "knowledge_snapshot_id": "snapshot_id",
  "invoked_skill_ids": [],
  "retrieved_memory_ids": [],
  "publication": {
    "output_ref": "external_output_reference_or_null",
    "output_hash": "sha256:...",
    "archive_record_ref": "run_owned_reference_or_null"
  },
  "failure": null
}
```

For `published_empty`, `selected_attempt_id` and candidate hash are null,
`eligible` is false, `verification_status` is `none`, and the publication hash
covers the required empty representation. `publication_failed` must describe
which boundary failed without exposing secrets.

## Experience-Extraction Gate

Experience extraction may begin only for `published` or `published_empty` after
the output and `SelectionRecord` are safely retained. It must not begin after
`publication_failed`, and its later outcome cannot alter this selection.

## Completion Gate

Complete only when the final output and immutable selection record are safe or a
publication failure has been retained and reported. Never use remaining repair
budget after the selection inventory is frozen.
