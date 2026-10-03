# PromotionResult Handoff

Use this contract for the separate curation result. The curator supplies each
review decision; the publication process supplies verified catalog identities,
manifest references and publication status.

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
  pointer. `no_change` means review produced no approved update. `blocked` leaves
  the published catalog intact. `publication_failed` retains the failure and
  whether a pointer update occurred.
- `rollback_snapshot_id` refers to a retained immutable version. A rollback
  changes the future-snapshot pointer while preserving both versions.

Store the review result outside active solves. A snapshot published here becomes
an input to later initialization and retrieval, not a modification to a completed
or currently running solve.
