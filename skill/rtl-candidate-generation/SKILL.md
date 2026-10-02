---
name: rtl-candidate-generation
description: Generate one complete, immutable RTL candidate for a competition problem from original inputs, a ready ProblemDefinition and bounded DesignGuidance, then hash and archive it as a CandidateAttempt. Do not verify, repair, select or publish the candidate.
---

# RTL Candidate Generation

Audience: the competition RTL agent after problem decomposition and optional
design-memory retrieval. This Skill creates one initial candidate attempt per
invocation; the coordinator owns retries and stopping.

Status: the competition runtime invokes this stage, includes these instructions
in the bounded model context, and archives each new `CandidateAttempt` before
checks run.

## Scope

Ask the configured model for one complete RTL source set that preserves the
original problem and explicit interface. Extract, validate for completeness,
hash and archive the result before any static or Vivado check runs.

Do not:

- change, summarize away or weaken an original requirement;
- treat `DesignGuidance` as specification or copy historical complete RTL;
- generate or modify a testbench, checker, constraint or verification result;
- diagnose a previous failure or perform repair in an initial-generation call;
- claim functional correctness, candidate eligibility or verification success;
- overwrite an earlier attempt or reuse an unverified mutable source path;
- make more than one model call in one invocation.

## Required Inputs

Require:

- a ready `SolveState`, positive work budget and an unused generation-attempt
  allowance;
- immutable original problem/interface/evidence sources from the run;
- a valid `ProblemDefinition` with status `ready` or
  `ready_with_assumptions`;
- `DesignGuidance` in `matched`, `empty`, or coordinator-approved memoryless
  fallback state;
- injected model identity/configuration and a bounded generation budget;
- run-owned archive storage and all prior candidate hashes.

Do not generate when the problem definition is blocked, the publication reserve
has begun or the candidate limit is exhausted.

## Generation Procedure

### 1. Validate Precedence And Budget

Confirm source hashes, handoff schemas, model identity, remaining time, output
limit and attempt allowance. Preserve this authority order:

1. explicit interface for module and port contract;
2. original problem and supplied behavioral evidence for observable behavior;
3. `ProblemDefinition` for traceable normalization;
4. eligible `DesignGuidance` as optional implementation advice.

Discard a guidance item that conflicts with, narrows or invents any requirement.
Do not resolve a recorded behavioral ambiguity merely because a remembered
pattern is common.

### 2. Build A Bounded Generation Context

Include the original problem and explicit interface, relevant evidence, complete
traceable requirements, recorded assumptions/ambiguities and only the selected
guidance fields. Preserve requirement IDs so later evidence can be mapped back.

Tell the model to return a complete supported RTL source set with the exact top
and public interface, no testbench and no prose presented as source. Require all
helper modules needed by the candidate. Do not request unsupported includes,
external memories, IP or libraries unless the injected verifier capability
explicitly supports and receives their dependency manifest.

Keep context within the configured size limit. Failure to fit the authoritative
problem and interface is a generation stop; do not truncate them to preserve
optional memory guidance.

### 3. Invoke The Model Once

Cap the model timeout by the generation-stage deadline and current work deadline.
Record the sanitized request reference, configured model, generation parameters,
finish reason, reported usage and elapsed time. Do not store credentials or
provider headers.

A transport/protocol failure, timeout or incomplete finish reason produces no
candidate. It is not a candidate rejection because no complete source exists.

### 4. Extract A Complete Source Set

Extract only clearly delimited RTL source content from the response. Require:

- at least one nonempty supported RTL file;
- exactly one required top-module definition;
- balanced module boundaries and no unfinished placeholder or ellipsis;
- every referenced helper module to be present or declared as a supported
  dependency;
- no testbench substituted for the DUT and no surrounding explanation embedded
  as source.

These are completeness checks, not syntax or behavioral proof. Detailed parsing,
interface validation and tool compilation belong to later stages.

### 5. Create A Canonical Candidate Identity

Assign the next run-local attempt ID. Preserve source-file boundaries and compute
SHA-256 for every file plus a canonical manifest hash over ordered role, filename
and content-hash records. Compare the manifest hash with every prior attempt.

Return `repeated` without creating a new attempt when the source set is identical
to an archived candidate. Cosmetic model prose outside the extracted sources does
not make a repeated candidate new.

### 6. Archive Before Checking

Write the complete source snapshot into a new run-owned attempt directory that
does not exist. Atomically retain:

- attempt and parent identifiers (`parent_attempt_id` is null for initial
  generation);
- each source role, archive reference and hash;
- canonical candidate hash;
- model identity, parameters, finish reason and bounded usage;
- prompt/context reference and original-source hashes;
- `ProblemDefinition` identity, recorded assumption IDs and used guidance IDs;
- generation timing and status.

Never point a `CandidateAttempt` at the mutable working file as its only source.
If archival integrity cannot be established, return `archive_failed`; downstream
checks must not run against an unarchived candidate.

### 7. Return The Attempt Handoff

Return `generated` only after re-reading the archived source files and confirming
their hashes and manifest hash. Append the attempt identity to run state through
the coordinator; do not modify an earlier attempt.

## CandidateAttempt Handoff

Return one JSON-compatible object with this logical shape:

```json
{
  "schema_version": 1,
  "status": "generated | incomplete | repeated | model_unavailable | deadline | archive_failed",
  "attempt_id": "attempt_001_or_null",
  "parent_attempt_id": null,
  "origin": "initial_generation",
  "candidate_hash": "sha256:..._or_null",
  "sources": [
    {
      "role": "rtl",
      "filename": "candidate.sv",
      "content_hash": "sha256:...",
      "archive_ref": "run_owned_reference"
    }
  ],
  "generation": {
    "model_identity": "configured_model",
    "parameters": {},
    "finish_reason": "provider_finish_reason",
    "usage": {
      "input": null,
      "output": null,
      "unit": "tokens"
    },
    "request_ref": "sanitized_run_owned_reference"
  },
  "basis": {
    "source_hashes": [],
    "problem_definition_ref": "run_owned_reference",
    "assumption_ids": [],
    "design_guidance_ids": []
  },
  "failure": null
}
```

For any status other than `generated`, do not emit an attempt ID or claim an
archived candidate. Include a bounded typed failure without raw secrets.

## Completion Gate

Complete with `generated` only when a new, complete source set has been archived
immutably and its hashes revalidated. The next stage receives the archived
`CandidateAttempt`, never the mutable model response. All correctness and
eligibility fields remain undecided until later checks run.
