# VerificationObservation Handoff

The host constructs this record from retained checker results. The fields and
status values preserve the existing stage contract. The model does not generate
hashes, tool outcomes or artifact references.

## Logical Record

```json
{
  "schema_version": 1,
  "attempt_id": "attempt_001",
  "candidate_hash": "sha256:...",
  "plan_id": "frozen_plan_id",
  "outcome": "passed | failed | unavailable | unknown",
  "producer": {
    "tool": "vivado",
    "version": "version-short or unknown",
    "language": "systemverilog"
  },
  "rtl_constructs": [],
  "cause": {
    "owner": "none | candidate | testbench | configuration | tool | environment | license | invocation | cancellation | internal",
    "kind": "stable_cause_code",
    "retryable": false,
    "actionable": false
  },
  "stages": [
    {
      "name": "preflight | compile | elaborate | simulate | synthesize",
      "outcome": "passed | failed | unavailable | unknown | not_run",
      "diagnostic_codes": [],
      "stable_phrases": [],
      "duration": null,
      "evidence_refs": []
    }
  ],
  "diagnostic": {
    "summary": "bounded evidence-based diagnostic",
    "source_ref": null,
    "location": null,
    "requirement_ids": [],
    "expected": null,
    "actual": null
  },
  "scope": {
    "established": [],
    "not_established": [],
    "testbench_origin": "provided | human | model | absent",
    "coverage_status": "independent | model_proposed_unreviewed | absent",
    "timing_closure": "verified | not_verified",
    "bitstream_ready": false
  },
  "artifact_manifest_ref": "run_owned_reference_or_null"
}
```

## Field Use

Use the same `attempt_id` and source-content `candidate_hash` as the candidate
and static observation. `plan_id` identifies the frozen verification plan.
`stages` describes the actual retained stage records. The schema permits
`not_run`, but the current mapper omits dependent stages that never received a
report record instead of synthesizing `not_run` entries.

`diagnostic` holds the first useful cause and observed context. Leave unavailable
locations, values and requirement mappings empty. Retain complete stage logs
through `evidence_refs` and the archived artifact manifest.

`producer` records only tool identity and version established by the retained
report. `rtl_constructs` contains normalized facts conservatively recognized in
the exact candidate source or diagnostic; absence means unknown, not a match.

`scope.established` records executed checks and supported requirement evidence.
`scope.not_established` includes untested behavior and unfinished physical stages.
Keep testbench origin separate from coverage review. A `passed` result applies
to this plan and has `cause.owner = none`; failures keep their actual owner.

The runtime appends archive references outside this logical record. Current
field mapping and verification limits are described in the
[project notes](../../../docs/skill-references/rtl-vivado-verification.md).
