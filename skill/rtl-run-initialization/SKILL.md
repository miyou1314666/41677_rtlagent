---
name: rtl-run-initialization
description: Initialize one competition RTL solve from immutable task inputs, bounded execution policy, injected model/verifier configuration, run storage and a read-only knowledge snapshot, producing a validated SolveState before problem decomposition. Do not analyze requirements, call the model or verifier, retrieve lessons, or mutate shared knowledge.
---

# RTL Run Initialization

Audience: the competition RTL agent at the first stage of one solve.
This is runtime task knowledge, not a repository-development procedure.

Status: this file specifies the intended initialization behavior and handoff. The
current runtime does not yet invoke it or persist its `SolveState` output.

## Scope

Create one run-owned, bounded and reproducible `SolveState` before any problem
interpretation or candidate work begins. Capture what later stages may use,
where evidence belongs, when work must stop and which immutable knowledge view
applies to the entire solve.

Do not:

- decompose the problem or infer RTL behavior;
- retrieve design/error lessons or include lesson contents in the state;
- call a model, compiler, simulator, synthesizer or Vivado;
- generate, repair, verify, select or publish a candidate;
- probe changing global configuration after injected configuration is captured;
- place credentials, tokens or complete environment dumps in run evidence;
- mutate a shared knowledge catalog, Skill or developer incident store.

## Required Inputs

Require these values from the host or solve entry point:

- a nonempty problem source and any separately supplied interface or behavioral
  evidence;
- a bounded execution policy containing a host deadline or total solve duration,
  a publication reserve and candidate/repair limits;
- injected model configuration sufficient for a later generation stage;
- injected verifier configuration or an explicit policy that verification is
  unavailable and unverified publication may be considered;
- a run-storage capability rooted outside source directories;
- a promoted runtime-knowledge snapshot selection, or an explicit policy to use
  an empty read-only snapshot.

Treat external task IDs, request IDs and nonces as metadata. They are not trusted
directory names. Optional interface or behavioral evidence may be absent; record
absence explicitly rather than inventing a value.

## Initialization Procedure

### 1. Validate The Envelope

Check required fields, types and policy relationships without invoking the model
or verifier. Reject empty problem input, missing model configuration, unusable
storage, an unbounded run, invalid attempt limits or a publication reserve that
leaves no positive work budget.

Validate configuration shape and declared capabilities only. Initialization
does not prove that a remote model, license or Vivado process will be available
later; those outcomes belong to the stage that actually uses the dependency.

### 2. Allocate An Internal Run Identity

Obtain a unique internal `run_id` from the host. Create a new run-owned storage
root from that identity through the supplied storage boundary. Refuse a
collision or nonempty destination; never overwrite or clean a previous run.
Keep external identifiers as escaped metadata and never interpolate them into a
filesystem path.

### 3. Freeze The Source Bundle

Archive or reference the original problem, optional explicit interface and each
supplied evidence item. For every source record its kind, presence, content hash
and immutable archive reference. Use a stable cryptographic content hash. Do not
normalize away whitespace, unknown values or table rows before hashing.

Later stages receive both these original sources and their derived handoffs. A
derived object never replaces the source bundle.

### 4. Establish The Time Budget

Use the host's monotonic clock for all stop decisions. Record wall-clock time
only for audit display. Resolve:

- `hard_deadline`: the host deadline, or start plus the configured duration;
- `publication_reserve`: time reserved for selection, archiving, required output
  and cleanup;
- `work_deadline`: `hard_deadline - publication_reserve`;
- `remaining_work_budget`: the nonnegative time until `work_deadline`.

The hard deadline takes precedence over configured stage budgets. Do not extend
it after initialization. If the work deadline has already been reached, return a
blocked handoff instead of entering problem decomposition.

### 5. Normalize Limits And Publication Policy

Record configured generation, repair and total-candidate limits without silently
increasing them. Require nonnegative repair limits and at least one permitted
generation attempt for a runnable solve. Later stage budgets are capped by the
remaining work budget; unused budget from one stage does not extend the hard
deadline.

Record whether unverified publication is forbidden or explicitly permitted.
This flag affects later selection only; it does not make an unavailable verifier
equivalent to a passing result.

### 6. Capture Injected Capabilities

Record stable, non-secret identities and declared capabilities for the selected
model and verifier, including the configured verification stages. Preserve an
explicit `unavailable_by_policy` verifier state when allowed. Do not copy API
keys, environment variables or authentication headers.

The captured configuration is the run configuration. Later repair iterations
must not reread changing global environment variables to replace it.

### 7. Freeze The Knowledge View

Select exactly one promoted runtime-knowledge snapshot and record its stable ID
and catalog hash. If memory is intentionally disabled or no promoted catalog is
configured, use an explicit versioned empty snapshot. Do not silently fall back
to empty when a required configured snapshot is missing or corrupt.

This stage records snapshot identity only. Design and error-memory stages decide
which entries, if any, apply. The snapshot remains read-only for the full solve;
experience extracted from this run cannot enter it.

### 8. Initialize Run State

Set the current phase to `initialized`. Create empty candidate-attempt,
observation, retrieval and selection fields. Record this stage's Skill identity
and any initialization observations. Do not create a placeholder candidate or a
synthetic passing observation.

### 9. Validate The Handoff

Before returning `ready`, confirm that source hashes resolve to the retained
sources, the storage root is unique and run-owned, time relationships are valid,
limits are bounded, injected capability descriptions are present, the knowledge
snapshot identity is stable and all histories are empty.

Return `blocked` with typed initialization failures when an invariant cannot be
established. A blocked initialization never proceeds to problem decomposition.

## SolveState Handoff

Return one JSON-compatible object with this logical shape:

```json
{
  "schema_version": 1,
  "status": "ready | blocked",
  "run": {
    "run_id": "host_generated_internal_id",
    "phase": "initialized",
    "external_metadata": {}
  },
  "sources": [
    {
      "kind": "problem | interface | behavioral_evidence",
      "present": true,
      "content_hash": "sha256:...",
      "archive_ref": "run_owned_reference"
    }
  ],
  "time_budget": {
    "clock": "monotonic",
    "started_at_audit": "wall_clock_timestamp",
    "hard_deadline": "host_monotonic_value",
    "publication_reserve": 0,
    "work_deadline": "host_monotonic_value",
    "remaining_work_budget": 0
  },
  "limits": {
    "max_generation_attempts": 1,
    "max_repair_attempts": 0,
    "max_total_candidates": 1
  },
  "publication_policy": {
    "allow_unverified": false
  },
  "capabilities": {
    "model": {
      "identity": "configured_non_secret_identity",
      "profile": "configured_generation_profile"
    },
    "verifier": {
      "identity": "configured_non_secret_identity_or_null",
      "availability": "configured | unavailable_by_policy",
      "stages": []
    }
  },
  "storage": {
    "run_root_ref": "run_owned_reference"
  },
  "knowledge": {
    "snapshot_id": "stable_snapshot_id",
    "catalog_hash": "sha256:...",
    "empty": false
  },
  "attempts": [],
  "observations": [],
  "retrieved_memory_ids": [],
  "invoked_skills": ["rtl-run-initialization"],
  "selection": null,
  "initialization_failures": []
}
```

Numeric time values use one host-defined unit recorded by the runtime contract;
do not mix units. Monotonic readings are scheduling data for the live run, not
portable wall-clock timestamps.

## Failure Classification

Classify an initialization failure as `input`, `configuration`, `storage`,
`knowledge`, `deadline` or `internal`. Include a bounded diagnostic and evidence
reference where available. Do not classify an initialization failure as a
candidate rejection because no candidate exists yet.

If storage fails before evidence can be retained, return the smallest in-memory
blocked result that identifies the failure; do not claim that the run was
archived.

## Completion Gate

Return `ready` only when all initialization invariants hold and positive work
budget remains. Return `blocked` otherwise, with empty attempt history and no
candidate result. The coordinator routes a ready state to problem decomposition
and routes a blocked state directly to selection/publication with an empty
candidate inventory, skipping decomposition, generation and verification.
