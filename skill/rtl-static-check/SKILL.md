---
name: rtl-static-check
description: Apply bounded, non-mutating static gates to an archived RTL CandidateAttempt, checking source integrity, supported dependencies, top-module structure and explicit interface compatibility before Vivado. Do not infer functional correctness, repair code or run the full Vivado flow.
---

# RTL Static Check

Audience: the competition RTL agent after each initial or repaired candidate is
archived and before any dependent Vivado verification.

Status: this file specifies intended static-gate behavior and handoff. The current
runtime does not yet invoke it or persist its `StaticObservation` output.

## Scope

Reject malformed or structurally incompatible candidates cheaply, before the
full verifier consumes time. Read only the immutable archived source set and
produce a structured observation; never edit the candidate in place.

Do not:

- claim that syntax/interface checks prove required behavior;
- add ports, change widths or rewrite source to make a gate pass;
- apply style preferences as acceptance requirements;
- run behavioral simulation, synthesis or the complete Vivado flow;
- diagnose from a different attempt's files or mutable working source;
- turn an unavailable/unsupported check into a passing result;
- invoke repair or another model call.

## Required Inputs

Require a `CandidateAttempt.status = generated`, its archived source manifest and
hashes, the authoritative design top and explicit interface from
`ProblemDefinition`, the verifier's supported source/dependency capabilities and
a bounded static-stage deadline.

Run this stage again for every repaired candidate. A previous candidate's static
result cannot be inherited even when the change appears small.

## Static Gate Procedure

### 1. Verify Candidate Integrity

Resolve every source through its run-owned archive reference. Recompute per-file
and canonical manifest hashes and compare them with `CandidateAttempt`. A missing,
changed or cross-attempt file is an archive/internal failure, not evidence that
the RTL itself is wrong. Stop without checking mutable substitutes.

### 2. Check Source-Set Support

Confirm supported extensions, encoding, source roles and dependency manifest.
Reject an undeclared include, external memory, IP, custom library or file
reference when the configured verifier cannot receive it. Reject prose,
placeholder text or a testbench presented as the DUT.

Unsupported but valid language syntax produces `unknown` when the checker cannot
establish a verdict. It does not produce `passed` or a fabricated syntax error.

### 3. Check Module Structure

Using a deterministic parser/checker when available, confirm:

- the required top module is defined exactly once;
- module/endmodule structure and declarations are complete;
- helper-module definitions do not collide;
- referenced helper modules are present or explicitly supported dependencies;
- no separate testbench top replaces or duplicates the design top.

A parser-reported candidate syntax error is candidate-owned. Parser crashes,
unsupported constructs and malformed checker output are tool/internal outcomes.

### 4. Check The Public Interface

Compare the required top declaration against the authoritative interface:

- port names and declaration order when order is part of the contract;
- directions, widths, signedness and required parameter declarations;
- absence of missing or unauthorized public ports;
- exact top-module identity.

Use normalized expressions only when equivalence can be established safely. Do
not guess that two unresolved width expressions are equal. Inferred or ambiguous
interface fields from `ProblemDefinition` are reported separately from explicit
mismatches; memory guidance never changes the expected interface.

### 5. Classify Each Observation

For every gate record outcome, cause owner, diagnostic code, bounded message,
source reference and location when trustworthy. Cause ownership is one of:

- `candidate`: archived source violates a supported, authoritative gate;
- `input`: the expected interface/top handoff is missing or contradictory;
- `tool`: the configured checker is unavailable or cannot support the syntax;
- `internal`: archive integrity, schema or orchestration failure.

Set `retryable=true` only for a candidate-owned, localized and actionable failure
while repair budget and time remain. Retryability never makes a failed candidate
eligible.

### 6. Decide Eligibility

Return `passed` only when every required static gate ran and passed. A `failed`
candidate is rejected. `unavailable` or `unknown` is not a pass and may continue
only through an explicit coordinator policy that records the skipped scope;
ordinary transition to Vivado requires `passed`.

Static passage establishes structural eligibility only. It does not establish
behavioral correctness, synthesizability, timing, resource use or official
acceptance.

## StaticObservation Handoff

Return one JSON-compatible object with this logical shape:

```json
{
  "schema_version": 1,
  "attempt_id": "attempt_001",
  "candidate_hash": "sha256:...",
  "status": "passed | failed | unavailable | unknown",
  "eligible_for_vivado": true,
  "cause": {
    "owner": "none | candidate | input | tool | internal",
    "kind": "stable_cause_code",
    "retryable": false,
    "actionable": false
  },
  "gates": [
    {
      "name": "integrity | source_support | module_structure | interface",
      "status": "passed | failed | unavailable | unknown",
      "diagnostic_code": "stable_code_or_null",
      "summary": "bounded factual observation",
      "source_ref": "archive_reference_or_null",
      "location": null,
      "requirement_ids": []
    }
  ],
  "scope": {
    "established": [],
    "not_established": ["functional_behavior", "vivado_compile", "simulation", "synthesis"]
  },
  "evidence_refs": []
}
```

`eligible_for_vivado` is true only for `status = passed`, unless the coordinator
has a separately recorded degraded policy. Never mutate the observation later to
hide a failure; append a new observation for a new attempt.

## Completion Gate

Complete only after all attempted gate results and evidence are retained under
the same candidate identity. The coordinator may route a candidate-owned,
actionable failure to error-memory retrieval and repair; all other non-passing
outcomes stop candidate repair or follow an explicit degraded policy.
