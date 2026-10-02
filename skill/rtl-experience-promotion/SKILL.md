---
name: rtl-experience-promotion
description: Curate run-local RTL ExperienceCandidates outside active solves, verify evidence and scope, resolve duplication/conflicts, and atomically publish an authorized immutable promoted knowledge snapshot for future runs. Do not auto-promote model claims or mutate snapshots held by active solves.
---

# RTL Experience Curation And Promotion

Audience: an explicitly authorized runtime-knowledge curator or maintenance
process outside every active solve. This Skill is never an automatic continuation
of candidate selection or experience extraction.

Status: this stage remains intentionally outside the competition solve and is
not auto-invoked. No catalog is modified merely because this Skill exists; an
explicitly authorized curator must implement and run promotion separately.

## Scope

Review run-local `candidate` error lessons and design patterns against immutable
evidence, policy and existing catalogs. Promote only safe, reusable claims, then
publish a new immutable versioned snapshot for later runs.

Do not:

- run without explicit authority to mutate the shared runtime-knowledge catalog;
- operate inside an active solve or change its captured snapshot;
- treat model wording, `success=true`, keyword match or one task as sufficient
  evidence for a general lesson;
- weaken verification requirements to make a candidate promotable;
- copy complete task answers, prompts, hidden tests, secrets, raw logs or local
  paths into the catalog;
- modify or delete a previously published snapshot;
- expose newly promoted content to a run that already captured a snapshot.

## Required Inputs

Require:

- one or more schema-valid, hashed run-local `ExperienceCandidates` collections;
- immutable archived source, diff, observation and verification evidence for
  every candidate under review;
- current promoted catalog/snapshot manifest and content hash;
- curation, trust-transition, conflict, evaluation and publication policies;
- reviewer identity/type, review authority and policy version;
- a writable staging area, atomic publication boundary and rollback mechanism.

Missing evidence, unclear authority or a changed current-catalog hash blocks
publication. It does not justify reconstructing evidence from memory.

## Curation Procedure

### 1. Validate Inputs And Isolation

Verify candidate-collection hashes, archived-run identities, referenced evidence
hashes and schema versions. Confirm no reviewed run is still being mutated and
that publication targets a new snapshot rather than an active or historical one.

Reject entries whose evidence cannot be resolved exactly. Record collection-level
failure separately from individual candidate rejection.

### 2. Review Error-Lesson Evidence

For an error lesson require:

- retained original failure and structured diagnostic;
- evidence supporting the stated cause rather than only the symptom;
- a focused corrective change, or an explicit accounting of other changes;
- a fresh rerun showing the claimed scope passes;
- applicability, counterindications, limitations and tool/language scope where
  relevant;
- failing and successful source/result hashes.

Do not promote repeated-error observations without a verified correction. Keep
different causes separate even when their visible diagnostics overlap.

### 3. Review Design-Pattern Evidence

For a design pattern require:

- normalized problem features and hard preconditions;
- a reusable decision and implementation invariants separable from task names,
  constants and complete source;
- evidence supporting the claimed behavior or benefit;
- alternatives, tradeoffs, `avoid_when` conditions and limitations;
- verification scope appropriate to the claim.

Do not promote claims of optimality, quality, efficiency or generality from code
style or a single successful example alone. A model-generated self-test is not
independent functional evidence.

### 4. Sanitize And Bound The Entry

Remove complete solutions, task/user identifiers, prompts, hidden evaluator
material, timestamps, machine/local paths, credentials and raw logs. Retain only
stable evidence hashes/references needed for audit. Ensure guidance is concise
enough for bounded runtime retrieval.

Sanitization cannot broaden the claim. If removing task-specific information
makes applicability unclear, reject or defer the entry.

### 5. Apply Trust Transitions

Record explicit decisions:

- `rejected`: evidence, scope or safety is insufficient;
- `deferred`: more evidence, review or evaluation is required;
- `verified`: evidence supports the bounded claim, but catalog conflict/safety
  review or evaluation is incomplete;
- `promoted`: evidence, scope, sanitization, deduplication, conflict, policy and
  publication gates all pass;
- `merged`: the claim extends an existing same-cause/same-decision entry without
  creating a duplicate.

Record reviewer identity/type, policy version, evidence used and decision reason.
No model statement can advance trust state by itself.

### 6. Deduplicate, Merge And Resolve Conflicts

Compare stable cause/decision, applicability, preconditions, exclusions and
evidence scope against the current catalog and other candidates. Extend an
existing compatible entry with additional evidence instead of duplicating it.

Keep distinct causes separate. Do not merge conflicting design choices into a
single recommendation. Mark obsolete/superseded relationships without deleting
historical snapshots. Unresolved conflicts are deferred or rejected, never
silently ordered by recency.

### 7. Evaluate For Regression And Leakage

Apply the configured held-out evaluation policy. Evaluated tasks must not be the
same prompts/solutions that produced the candidate catalog. Compare required
baselines such as no memory, error memory and error-plus-design memory, tracking
false matches, first/final pass rate, repair attempts, cost and regressions.

Reject data leakage and scope overclaim. A policy may allow evidence verification
before held-out evaluation, but promotion requires every evaluation gate declared
mandatory by the catalog policy.

### 8. Build A New Snapshot

Start from the exact current-catalog hash validated at review time. Add only
approved promoted entries/merges, validate the complete schema and cross-entry
references, sort deterministically, assign a new catalog version and compute
entry/catalog hashes.

Create a manifest containing parent snapshot, new snapshot ID/hash, policy
version, promoted/merged IDs, reviewer record, evaluation reference and rollback
target. Revalidate retrieval invariants: runtime-visible entries are promoted,
bounded, sanitized and correctly typed.

### 9. Publish Atomically

Write and validate the new catalog/manifest in staging. Before commit, compare
the current published hash again; abort on concurrent change. Atomically publish
the immutable snapshot and, only after it is durable, update the authorized
future-snapshot pointer.

Never rewrite old snapshots. Active runs continue using their captured IDs;
only later initialization may select the new snapshot. Preserve rollback by
restoring the pointer to a prior immutable snapshot, not by editing history.

## PromotionResult Handoff

Return one JSON-compatible object with this logical shape:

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

Use `published` only after catalog, manifest and future-snapshot pointer are
durable and consistent. Use `no_change` when review produces no promotable or
mergeable update. `blocked` performs no publication. A publication failure must
retain staging/commit evidence and whether the pointer changed.

## Completion Gate

Complete only after every candidate has an explicit decision and any new
snapshot is immutable, hashed, schema-valid, atomically published and rollback
capable. Report the new snapshot as available to future runs only; never claim an
active solve adopted it.
