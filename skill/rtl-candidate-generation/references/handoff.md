# CandidateAttempt Handoff

This reference describes the host's stage result. The model returns complete RTL;
the host constructs this record after extraction and archival. The logical fields
and status values below are preserved from the existing stage contract.

## Host Responsibilities

The coordinator supplies original inputs, a ready ProblemDefinition, selected
DesignGuidance or an approved fallback, model configuration and generation limits.
It admits a call only while time and attempt allowances remain, preserving the
publication reserve. The original problem and interface stay complete in context;
optional guidance is reduced first if the context budget requires it.

For each generation invocation, the host calls the configured model once and
records the request, model parameters, finish reason, usage and elapsed time.
Transport failures and incomplete responses retain their failure evidence.

The current solver extracts one source and saves it as `candidate.sv`. It compares
the SHA-256 of the extracted UTF-8 source with earlier candidate hashes. For this
single-file flow, candidate identity is the source content hash. The host archives
a fresh attempt and checks its hash before handing its archived source to static
checks. Original input references, assumptions and selected guidance accompany
the attempt. Initial generation has no parent attempt.

Completeness includes the required top and all helpers in that source. Detailed
module, interface and compilation checks belong to the following stages.
The generated status identifies an archived candidate awaiting those checks.

## Logical Record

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

For statuses other than `generated`, this logical handoff carries no new attempt
identity and records the applicable failure. A repeated source refers to an
existing candidate rather than creating another attempt.

## Implementation Mapping

The current runtime stores call metadata and attempt records in separate files.
This logical shape is not a literal copy of those records. Field mapping and
remaining integration checks are listed in the
[project notes](../../../docs/skill-references/rtl-candidate-generation.md).
Use the existing host archive implementation for identity and storage.
