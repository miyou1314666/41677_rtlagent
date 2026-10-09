# SelectionRecord Handoff

The coordinator constructs this record after applying selection policy to the
immutable attempt inventory. It is an internal record, separate from the public
RTL output.

## Record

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

For `published_empty`, set both selected identities to null, `eligible` to false,
`verification_status` to `none`, and `required_plan_complete` to false. Hash the
actual empty representation. An empty result is not an unverified candidate, so
`unverified_publication` is false.

For an unverified candidate, keep `eligible = true`,
`verification_status = unverified` and `unverified_publication = true`.
Record the explicit policy and missing scope. This path still requires passing
static gates and no retained failed verification verdict.

For a plan-passing candidate, `passed_recorded_scope` refers only to the stages
and checks actually established. The current host always writes
`requirement_coverage: []`; it does not yet map requirements to supporting
evidence. `unverified_scope` is copied from the selected verification observation.

## Publication and Failure

Use the archived source as the publication input and verify the resulting output
hash. Keep the archive's candidate identity, selected source and external output
consistent. A hash confirms byte identity, not behavior.

Output and SelectionRecord are separate files in the current implementation.
A successful write of one does not imply both completed. Although
`publication_failed` remains in the schema vocabulary, the current publication
function does not construct that record: an exception propagates to the outer
entry point, which preserves an already published selection when possible.

Experience extraction starts only after `published`. For `published_empty`, the
coordinator records extraction as skipped and completes because there is no
selected source. A later extraction error cannot change a published source or
its selection record.

## Implementation Mapping

The current solver selects the first passing configured plan and can fall back
to the first creation-order static-passing attempt with no failed verification
outcome under an explicit host flag. It does not perform a richer cross-candidate
comparison. The
[project notes](../../../docs/skill-references/rtl-candidate-selection.md)
explain the current implementation and remaining integration work.
