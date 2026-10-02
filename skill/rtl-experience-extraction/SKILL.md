---
name: rtl-experience-extraction
description: Extract evidence-linked, sanitized candidate error lessons and design patterns from an immutable published RTL solve into run-local storage. Use only after publication is safe; do not alter the result, promote entries or write shared memory.
---

# RTL Experience Extraction

Audience: the competition RTL agent after final publication is safe, or an
authorized later process reading the same immutable archived run.

Status: the competition runtime invokes this optional stage only after safe
publication and persists a hashed run-local `ExperienceCandidates` disposition;
it emits `empty` when no claim meets the strict evidence-chain threshold.

## Scope

Identify reusable, evidence-supported lessons from the completed run and store
them as untrusted `candidate` entries inside that run. Extraction is optional and
strictly lower priority than selection/publication.

Do not:

- run before `SelectionRecord` and final output are safely retained;
- change the selected solution, stop reason or verification record;
- write the shared runtime catalog, coding-agent memory or incident store;
- mark an entry `verified` or `promoted`;
- infer causality from model explanation, success flags or keyword matches alone;
- include complete task answers, raw logs, local paths, secrets, hidden evaluator
  material or task/user identifiers;
- spend publication reserve or exceed the configured post-publication budget.

## Required Inputs

Require:

- `SelectionRecord.status = published` or `published_empty` and matching final
  output/archive hashes;
- immutable original problem/interface references and `ProblemDefinition`;
- all archived attempts, candidate hashes, parent links and bounded diffs;
- all static/Vivado observations, diagnostics and evidence manifests;
- retrieved design/error memory IDs and their recorded influence;
- extraction policy, schema version, run-local destination and remaining budget.

A publication failure blocks extraction. An empty publication may still be
reviewed, but it usually lacks the successful comparison required for reusable
repair or design claims.

## Extraction Procedure

### 1. Revalidate The Completed Run

Verify final-output, selection, attempt, observation and evidence hashes. Ensure
the attempt graph is acyclic and parent/child identities agree. Reject mutable,
missing or cross-run evidence. Extraction failure is run evidence only; it never
changes publication status.

### 2. Build Evidence Chains

Construct candidate chains from structured records, not raw-log similarity:

- error chain: retained failure -> supported cause -> focused child change ->
  fresh rerun that passes the claimed scope;
- design chain: explicit problem features -> reusable design decision/invariants
  -> retained candidate -> verification evidence supporting the stated benefit.

Keep retrieved memory IDs visible so the extractor does not present recalled
guidance as a newly discovered independent lesson.

### 3. Extract Error-Lesson Candidates

Emit an error candidate only when the original failure, diagnostic, relevant
source hashes, focused change and successful rerun are all retained. Record:

- failing stage, exact diagnostic codes and stable phrases;
- relevant design features and applicability;
- evidence-supported cause and ordered corrective actions;
- counterindications and limitations;
- failing/successful candidate hashes and verification scope;
- whether an existing retrieved lesson influenced the repair.

When multiple material changes prevent causal attribution, narrow the claim and
state the limitation or emit no candidate. A repeated failure without a verified
correction is not a repair lesson.

### 4. Extract Design-Pattern Candidates

Emit a design candidate only when a decision is separable from task-specific
names/constants and its claim fits retained verification evidence. Record:

- normalized problem features and hard preconditions;
- the reusable design decision and implementation invariants;
- why it addresses those features;
- alternatives, tradeoffs, `avoid_when` conditions and limitations;
- candidate/source hashes and exact verification scope;
- relationship to any design guidance retrieved before generation.

Do not claim that code is optimal, efficient or generally superior without
comparative evidence. Compactness and aesthetics alone are not reusable success
evidence. Preserve ambiguity when multiple implementations were observationally
equivalent.

### 5. Sanitize And Generalize

Remove complete RTL, task text, module/signal names that identify the task,
external IDs, timestamps, user/machine names, local paths, credentials, prompts,
raw logs and hidden tests. Replace task constants with semantic relationships
only when the evidence supports that generalization.

Retain stable run-owned evidence references and content hashes needed for later
review. Sanitization must not broaden a claim beyond its evidence.

### 6. Deduplicate Within The Run

Merge same-kind candidates only when they have the same cause/decision and
compatible applicability. Keep different causes separate even when symptoms
match. Keep conflicting design decisions separate and mark the conflict; do not
choose a winner during extraction.

### 7. Validate Candidate Schemas

Set every emitted entry to `trust_state = candidate` and bind it to the
extraction-policy/schema versions. Validate required fields, evidence hashes,
bounded text/list sizes and absence of prohibited content. A model-assisted
extractor may propose wording, but its statement is not evidence and must be
recorded as extractor provenance.

### 8. Store Run-Locally

Atomically write the bounded candidate collection under the immutable run's
experience area without modifying attempts, selection or final output. Record a
content hash and extraction disposition. Return `empty` rather than speculative
entries when evidence supports no reusable claim.

## ExperienceCandidates Handoff

Return one JSON-compatible object with this logical shape:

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

Use `extracted` only with at least one schema-valid candidate, `empty` when no
claim meets the evidence threshold, `skipped` when policy/budget declines the
optional stage and `failed` for extraction or storage failure.

## Completion Gate

Complete after a hashed run-local candidate collection or explicit empty/skipped
disposition is retained. End the solve regardless of extraction outcome.
Promotion, shared-catalog mutation and visibility to future solves require the
separate out-of-band curation stage.
