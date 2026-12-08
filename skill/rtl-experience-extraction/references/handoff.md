# ExperienceCandidates Handoff

Use this contract when serializing extraction results or reviewing their storage.
The extractor supplies the reusable claims and evidence links. The host supplies
run identity, selection/storage references, policy version and content hash.

```json
{
  "schema_version": 1,
  "status": "extracted | empty | skipped | failed",
  "run_id": "internal_run_id",
  "selection_ref": "run_owned_reference",
  "policy_version": "extraction_policy_version",
  "candidates": [
    {
      "candidate_id": "run_local_experience_id",
      "kind": "error_lesson | design_pattern",
      "trust_state": "candidate",
      "claim": "bounded reusable claim",
      "applicability": [],
      "preconditions": [],
      "invariants_or_actions": [],
      "counterindications_or_avoid_when": [],
      "limitations": [],
      "evidence": {
        "source_hashes": [],
        "attempt_ids": [],
        "observation_refs": [],
        "verification_scope": []
      },
      "retrieved_memory_ids": []
    }
  ],
  "storage_ref": "run_owned_reference_or_null",
  "content_hash": "sha256:..._or_null",
  "failure": null
}
```

## Field and Status Rules

- Use one stable `candidate_id` within the collection. `kind` is exactly
  `error_lesson` or `design_pattern`, and extraction always sets
  `trust_state` to `candidate`.
- Internal run and attempt references identify evidence. Reusable wording uses
  circuit roles and conditions rather than the original task's identity.
- Bind `selection_ref` to the completed `SelectionRecord`. Resolve
  `source_hashes` through archived candidate/source manifests and
  `observation_refs` through the corresponding retained observations.
- `retrieved_memory_ids` records prior experience that influenced the claim.
  Empty means no such influence was recorded.
- Use `extracted` for at least one retained valid candidate, `empty` when none
  qualifies, `skipped` when policy/budget omits extraction, and `failed` for an
  extraction, validation or storage failure. Record the actual reason in `failure`
  when applicable.
- Keep a stable definition of the hashed payload. The current host hashes the
  `candidates` array serialized with sorted keys and compact JSON separators;
  `content_hash` is not a hash of the record that contains that hash.
- `storage_ref` names the retained record. Use actual JSON `null` for absent
  optional values; the `_or_null` strings above describe the logical shape.

The collection is run-local and remains the authoritative extraction record. A
post-solve collector may place validated candidates in the project-local flat
review catalog (or an explicitly configured persistent directory), with
store-level keys, pending review status and provenance back to this collection.
That materialized view does not change this handoff, the candidate trust state
or the separate promotion result. A later batch recheck is idempotent.
