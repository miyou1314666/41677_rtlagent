# Promotion Review Target and Current Publication Result

The schema below is the broader review target. The current publisher does not
create `rejected`, `deferred`, `verified` or `merged` decisions and does not
automate review. `publish-reviewed` accepts one already approved entry and emits
one `promoted` decision; typed seed synchronization emits `promoted` or
`existing` decisions. Idempotent seed synchronization can return `no_change`.

```json
{
  "schema_version": 1,
  "status": "published | no_change | blocked | publication_failed",
  "parent_snapshot": {
    "snapshot_id": "previous_snapshot_id",
    "catalog_hash": "sha256:..."
  },
  "new_snapshot": {
    "snapshot_id": "new_snapshot_id_or_null",
    "catalog_hash": "sha256:..._or_null",
    "manifest_ref": "catalog_owned_reference_or_null",
    "rollback_snapshot_id": "previous_snapshot_id"
  },
  "decisions": [
    {
      "candidate_id": "run_local_experience_id",
      "kind": "error_lesson | design_pattern",
      "decision": "rejected | deferred | verified | promoted | merged",
      "catalog_entry_ids": [],
      "reason_codes": [],
      "evidence_refs": [],
      "reviewer": "authorized_reviewer_identity_or_process",
      "policy_version": "curation_policy_version"
    }
  ],
  "evaluation_ref": "authorized_evaluation_reference_or_null",
  "failure": null
}
```

## Field and Status Rules

- Keep a decision for every reviewed candidate. `catalog_entry_ids` identifies
  approved entries or merge targets, and `evidence_refs` identifies the records
  used for the decision.
- `verified` is a review state before all catalog/evaluation checks finish;
  `promoted` is the runtime-visible trust state. `merged` is a review action on
  an approved catalog entry, not a new retrievable trust state.
- `parent_snapshot` identifies the catalog reviewed before changes. Recheck this
  identity at publication to detect another curator's intervening update.
- Fill `new_snapshot` only with identities computed from the actual prepared or
  published artifacts. Use actual JSON `null` for absent values; `_or_null` above
  describes the logical shape.
- `published` requires a durable, consistent catalog, manifest and future-snapshot
  pointer. `no_change` is currently emitted only by idempotent seed synchronization
  when every reviewed entry already exists. CLI validation/publication errors
  print a small `status = blocked` error object and return nonzero; the current
  publisher rolls catalog/pointer writes back but does not persist the broader
  `publication_failed` record shown in this target schema.
- `rollback_snapshot_id` refers to a retained immutable version. A rollback
  changes the future-snapshot pointer while preserving both versions.

Store the review result outside active solves. A snapshot published here becomes
an input to later initialization and retrieval, not a modification to a completed
or currently running solve.
