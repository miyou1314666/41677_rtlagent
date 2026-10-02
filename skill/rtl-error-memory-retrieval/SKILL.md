---
name: rtl-error-memory-retrieval
description: Retrieve a small, traceable set of promoted RTL error lessons for one candidate-owned actionable StaticObservation or VerificationObservation, producing bounded ErrorGuidance before repair. Do not diagnose non-candidate failures, modify RTL, copy prior solutions or mutate memory.
---

# RTL Error Memory Retrieval

Audience: the competition RTL agent after a static or Vivado failure has already
been structured and classified as candidate-owned, actionable and retryable.

Status: the competition runtime invokes this stage only for candidate-owned,
actionable, retryable observations and persists strict promoted-only guidance.

## Scope

Use one current candidate diagnostic to select only applicable, promoted error
lessons from the immutable knowledge snapshot captured at run initialization.
Return concise repair guidance without replacing the current evidence-based
diagnosis.

Do not:

- retrieve when failure ownership is testbench, configuration, tool,
  environment, license, invocation, cancellation, input or internal;
- turn a broad keyword match into a cause claim;
- retrieve design patterns, run-local candidates or merely verified lessons;
- read developer incident memory or coding-agent Skills;
- generate a patch, complete RTL, tool command or retry decision;
- weaken requirements, tests or acceptance conditions;
- write, promote or otherwise mutate the knowledge snapshot.

## Required Inputs

Require:

- ready `SolveState`, positive repair-time budget and the captured snapshot;
- the current archived `CandidateAttempt` identity/hash;
- a `StaticObservation` or `VerificationObservation` for that same candidate,
  with candidate ownership, actionable evidence and `retryable=true`;
- relevant `ProblemDefinition` requirements/features;
- finite item, context-size and retrieval-time limits.

If the diagnostic is not candidate-owned and actionable, return `skipped` without
querying memory. Error memory cannot reclassify failure ownership merely to make
repair possible.

## Retrieval Procedure

### 1. Validate Diagnostic Provenance

Confirm the observation and candidate hashes agree, evidence references resolve,
the diagnostic comes from a stage that actually ran and the repair budget has
not expired. Preserve exact diagnostic codes, stable phrases, failing stage,
source location, requirement IDs and expected/actual values when available.

Reject raw-log-only input that has not been bounded and structured. A missing or
untrustworthy diagnostic produces no guidance.

### 2. Validate The Snapshot

Require exact snapshot ID/catalog-hash agreement with `SolveState`. An explicit
empty snapshot returns `empty`. A missing, corrupt or mismatched configured
snapshot returns `unavailable`; never switch to a mutable or newer catalog.

### 3. Apply Hard Eligibility Filters

An entry is eligible only when:

1. it belongs to the captured snapshot and its content hash is valid;
2. `kind` is `error_lesson` and `trust_state` is `promoted`;
3. it contains stable diagnostics, evidence-supported cause, ordered corrective
   actions, applicability, counterindications, limitations and evidence scope;
4. its stage, language/tool scope and design preconditions are compatible with
   the current observation and `ProblemDefinition`;
5. no counterindication or limitation conflicts with current evidence;
6. its actions preserve the public interface, requirements and frozen checks;
7. it contains reusable guidance rather than a complete historical answer,
   sensitive data, local paths or raw logs.

Reject `candidate` and `verified` entries. A historical correction that passed
only a model-origin test cannot claim independent functional evidence.

### 4. Rank Eligible Lessons

Rank eligible entries in this order:

1. exact diagnostic codes;
2. exact stable diagnostic phrases;
3. failing stage plus matching design/problem features;
4. matching source construct, requirement or expected/actual relationship;
5. semantic similarity only as a final secondary signal.

Words such as `error`, `failed`, `syntax`, `simulation` or `Vivado` are
insufficient alone. Every selected lesson records the concrete match basis.

### 5. Resolve Cause And Action Conflicts

Deduplicate lessons with the same supported cause and compatible actions while
retaining provenance IDs. Keep different causes separate even when symptoms
overlap. Do not combine mutually exclusive repairs.

When current evidence cannot choose between incompatible historical causes,
return them only as explicitly unresolved alternatives or exclude them when
their actions would be unsafe. A lesson remains guidance, not proof that its
historical cause is the current cause.

### 6. Bound The Result

Respect item, serialized-context and stage-time limits. Prefer a few exact,
nonduplicate lessons over broad suggestions. Stop at the retrieval deadline and
return only fully validated items. Returning no match is valid; never relax trust
or applicability filters to fill a quota.

### 7. Produce Repair Guidance

Expose only the stable memory IDs, current diagnostic match, historical
evidence-supported cause, ordered corrective actions, applicability,
counterindications, limitations and verification scope. State requirements and
checks that repair must preserve. Do not expose complete historical RTL.

### 8. Record Retrieval Provenance

Return snapshot identity/hash, observation reference, query fields, selected IDs,
bounded rejection counts and any failure. The coordinator records selected IDs
in run state. Do not rewrite the observation, candidate or knowledge snapshot.

## ErrorGuidance Handoff

Return one JSON-compatible object with this logical shape:

```json
{
  "schema_version": 1,
  "status": "matched | empty | skipped | unavailable",
  "attempt_id": "attempt_001",
  "observation_ref": "run_owned_reference",
  "snapshot": {
    "snapshot_id": "same_id_as_SolveState",
    "catalog_hash": "sha256:..."
  },
  "query": {
    "stage": "static | preflight | compile | elaborate | simulate | synthesize",
    "diagnostic_codes": [],
    "stable_phrases": [],
    "features": [],
    "requirement_ids": []
  },
  "limits": {
    "max_items": 0,
    "max_context": {"value": 0, "unit": "tokens | characters"},
    "max_duration": {"value": 0, "unit": "SolveState_clock_unit"}
  },
  "guidance": [
    {
      "guidance_id": "EG1",
      "memory_ids": ["promoted-error-lesson-id"],
      "match_basis": [],
      "supported_cause": "historical evidence-supported cause",
      "corrective_actions": [],
      "applicability": [],
      "counterindications": [],
      "preserve_requirement_ids": [],
      "limitations": [],
      "verification_scope": []
    }
  ],
  "rejection_summary": {
    "wrong_kind_or_trust": 0,
    "diagnostic_mismatch": 0,
    "counterindicated_or_conflicting": 0,
    "outside_budget": 0
  },
  "failure": null
}
```

Use `matched` only with at least one fully eligible item. `empty`, `skipped` and
`unavailable` have an empty guidance array and must not be represented as a
successful match.

## Downstream Rules

Repair receives the original problem, unchanged `ProblemDefinition`, previous
candidate, current diagnostic and this guidance. Current evidence and original
requirements override memory. `matched` and `empty` may proceed; `skipped` or
`unavailable` proceed without memory only under the coordinator's configured
memory-failure policy.

## Completion Gate

Complete only after every returned lesson passes trust, diagnostic,
applicability, counterindication, conflict and budget checks. Return no guidance
when evidence cannot support a safe match.
