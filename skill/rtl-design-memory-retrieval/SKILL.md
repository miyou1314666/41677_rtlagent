---
name: rtl-design-memory-retrieval
description: Retrieve a small, traceable set of promoted RTL design patterns from the immutable knowledge snapshot for a ready ProblemDefinition, producing bounded DesignGuidance before candidate generation. Do not retrieve error lessons, copy prior solutions, generate RTL, or modify memory.
---

# RTL Design Memory Retrieval

Audience: the competition RTL agent after problem decomposition and before the
first candidate-generation stage. This is runtime task knowledge, not a
repository-development or catalog-curation procedure.

Status: the competition runtime invokes this stage against its frozen catalog
hash and persists `DesignGuidance`; only explicitly promoted typed entries are
eligible.

## Scope

Use the `ProblemDefinition` to select only applicable, promoted design patterns
from the immutable knowledge snapshot captured in `SolveState`. Return concise
guidance that improves initial RTL generation without displacing the original
requirements or deciding an unresolved observable behavior by popularity.

Do not:

- read coding-agent Skills, developer incident records or a different snapshot;
- retrieve error/repair lessons, run-local candidates or merely verified entries;
- search for a prior task's complete answer or copy complete historical RTL;
- invent a missing requirement, interface field, reset, priority or timing rule;
- generate RTL, a testbench, tool commands, diagnostics or repairs;
- mutate, promote, deduplicate or otherwise maintain the knowledge catalog;
- exceed the current run's deadline or configured retrieval/context limits.

## Required Inputs

Require:

- a `SolveState` whose status is `ready`, whose work deadline has not passed and
  whose knowledge snapshot ID and catalog hash are fixed;
- a valid `ProblemDefinition` with status `ready` or
  `ready_with_assumptions`;
- read-only access to that exact promoted-memory snapshot;
- configured maximum item, context-size and retrieval-time limits.

Do not invoke this stage for `ProblemDefinition.status = blocked`. Treat an
explicit empty snapshot as a valid input that produces empty guidance.

## Retrieval Procedure

### 1. Validate The Handoff

Confirm schema compatibility, positive remaining work budget and exact snapshot
identity/hash agreement with `SolveState`. Verify that the retrieval limits are
finite and fit within the remaining work budget. Never switch to a newer catalog
or silently use mutable global memory.

When the snapshot is empty, return `empty` immediately. When the configured
snapshot is missing, corrupt or mismatched, return `unavailable` with no guidance
instead of falling back to untracked memory.

### 2. Build A Requirement-Derived Query

Construct the query from normalized, traceable fields in `ProblemDefinition`:

- classification and `retrieval_features`;
- explicit interface roles, widths, signedness and parameters when relevant;
- timing/control, data, boundary and interaction requirements;
- recorded assumptions, ambiguities and behavioral-evidence inferences;
- requirement and evidence IDs that a pattern would affect.

Prefer semantic roles and normalized features over task-specific module, port or
signal names. Do not use hidden evaluator data. An `ambiguous` or `missing` fact
cannot satisfy a pattern's hard precondition. A recorded assumption may satisfy
a precondition only when the assumption is nonblocking and the pattern does not
strengthen it into a public requirement.

### 3. Apply Hard Eligibility Filters

An entry is eligible only when all of these conditions hold:

1. it belongs to the captured snapshot and passes its recorded content hash;
2. `kind` is `design_pattern` and `trust_state` is `promoted`;
3. its stable ID, schema, evidence basis, applicability, preconditions,
   invariants, limitations and `avoid_when` conditions are present;
4. every required precondition is supported by the `ProblemDefinition`;
5. no `avoid_when` condition, stated limitation or problem ambiguity makes the
   pattern unsafe or misleading;
6. its claimed benefit does not exceed its recorded verification scope;
7. it contains reusable design knowledge rather than a complete task answer,
   sensitive data, local paths or task-specific identifiers.

Reject error lessons even when their keywords overlap the problem. Reject
`candidate` and `verified` design entries: only separately curated `promoted`
patterns are runtime-retrievable.

### 4. Rank Applicable Patterns

Rank only the eligible set. Use this order:

1. exact required-feature and precondition coverage;
2. coverage of interacting requirements or stated boundary cases;
3. specificity to the relevant control/data semantics;
4. strength and scope of retained verification evidence;
5. semantic similarity as a final secondary signal.

Broad words such as `sequential`, `counter`, `state` or `pipeline` are not enough
on their own. Record the matched features and requirement IDs so every selected
entry has an explainable selection basis.

### 5. Resolve Duplication And Conflict

Collapse entries that describe the same decision under the same applicability
conditions, retaining provenance IDs when multiple entries support the result.
Do not combine patterns whose preconditions, priorities or externally observable
behavior conflict.

When two equally supported patterns are valid implementation alternatives,
return them as alternatives without declaring one a requirement. When a conflict
cannot be resolved from `ProblemDefinition`, exclude the conflicting guidance
and record the reason. The original problem and interface always override memory.

### 6. Bound The Result

Select no more than the configured item limit and never exceed the retrieval-time
or context-size budget. Prefer a smaller set that covers distinct high-value
requirements over several near-duplicate entries. Stop retrieval at its stage
deadline and return only fully validated items selected before the cutoff.

Returning zero items is valid. Do not lower eligibility rules merely to fill the
limit, and do not treat absence of guidance as a solve failure.

### 7. Produce Generation Guidance

For each selected pattern expose only:

- stable memory ID and run-local guidance ID;
- affected requirement IDs and matched normalized features;
- applicability and required preconditions;
- the reusable design decision, rationale and implementation invariants;
- alternatives, tradeoffs, `avoid_when` conditions and known limitations;
- verification-evidence scope and the reason this pattern was selected.

Do not expose complete historical RTL, unrelated catalog metadata or raw source
artifacts. Generic pseudocode or a small idiom is allowed only when the promoted
entry explicitly contains it and it cannot reconstruct a prior task answer.

### 8. Record Retrieval Provenance

Return the captured snapshot identity/hash, applied limits, normalized query
features, selected memory IDs, bounded rejection counts and any retrieval
failure. The coordinator records the selected memory IDs in run state. Do not
rewrite `ProblemDefinition` or the snapshot.

## DesignGuidance Handoff

Return one JSON-compatible object with this logical shape:

```json
{
  "schema_version": 1,
  "status": "matched | empty | skipped | unavailable",
  "snapshot": {
    "snapshot_id": "same_id_as_SolveState",
    "catalog_hash": "sha256:..."
  },
  "query": {
    "features": [],
    "requirement_ids": [],
    "ambiguity_ids": []
  },
  "limits": {
    "max_items": 0,
    "max_context": {
      "value": 0,
      "unit": "tokens | characters"
    },
    "max_duration": {
      "value": 0,
      "unit": "SolveState_clock_unit"
    }
  },
  "guidance": [
    {
      "guidance_id": "DG1",
      "memory_ids": ["promoted-pattern-id"],
      "applies_to_requirement_ids": ["R1"],
      "matched_features": [],
      "applicability": [],
      "preconditions": [],
      "design_decision": "reusable implementation-neutral decision",
      "rationale": "why it addresses the matched requirements",
      "invariants": [],
      "alternatives": [],
      "tradeoffs": [],
      "avoid_when": [],
      "limitations": [],
      "verification_scope": [],
      "selection_basis": []
    }
  ],
  "rejection_summary": {
    "wrong_kind_or_trust": 0,
    "precondition_mismatch": 0,
    "excluded_or_conflicting": 0,
    "outside_budget": 0
  },
  "failure": null
}
```

Use `matched` only when `guidance` contains at least one fully eligible item. Use
`empty` for a valid empty snapshot or a completed search with no eligible match.
Use `skipped` when the coordinator's bounded policy intentionally spends no time
on retrieval. Use `unavailable` for snapshot integrity, schema or retrieval
failure. The last three states have an empty `guidance` array.

## Downstream Rules

Candidate generation receives the immutable original inputs, the unchanged
`ProblemDefinition` and this `DesignGuidance`. It must treat guidance as advice,
not specification: any conflict, unsupported assumption or reduced behavior is
discarded in favor of the original requirements.

`matched` and `empty` may proceed directly to candidate generation. `skipped` or
`unavailable` may proceed without memory only under the coordinator's configured
memory-failure policy; neither state may be represented as a successful match.

## Completion Gate

Complete only after every returned item passes trust, applicability, exclusion,
conflict and budget checks and the provenance record matches `SolveState`.
Return no speculative guidance when those checks cannot be established.
