# RepairAttempt Handoff

This reference describes the host's repair result. A supported declaration tool
may propose a child without a model call. Otherwise the model follows the host's
complete-source or strict-patch preference; the host reconstructs a complete
source and supplies identity, provenance, hashes and the resulting source diff.

## Host Procedure

1. Match the failed candidate and observation by attempt ID and source hash.
   Admit a repair only for candidate-owned, actionable feedback with
   `retryable = true`, remaining attempt allowance and work time. Keep
   publication reserve available.
2. For bound compilation diagnostics VRFC 10-1280/10-9336, try the pure declaration
   tool. Supported proposals skip the model steps below, retain edit evidence,
   and use the same attempt budget, archival and fresh checks. Unsupported
   declarations fall through to model repair; they do not reject the candidate.
3. Assemble the original task, compact ProblemDefinition view, full parent source,
   compact model-facing observation and eligible ErrorGuidance. Keep the complete
   observation in the run archive. If the projection already carries a diagnostic,
   do not add a second free-text feedback copy. Preserve the original task and
   source when fitting optional guidance to the context limit.
4. Call the configured model once within the stage cap and remaining budget minus
   the verification reserve. Request complete RTL for small parents or retries
   after invalid formatting. Retain request, finish reason, actual usage
   and failure evidence. Incomplete output produces no child candidate.
5. Accept either one fenced single-file unified diff with canonical
   `previous.sv`/`revised.sv` headers, or one complete fenced RTL source. Apply a
   diff only in memory to the exact archived parent; reject path changes,
   overlapping/out-of-range hunks, count errors, context mismatches, no-op
   changes and incomplete reconstructed RTL. Never send a patch to tools.
6. Hash the reconstructed complete source. Compare it with every earlier source
   hash and return `repeated` for an exact repeat.
7. Retain the repair method, response format and a bounded diff against the parent,
   then create a fresh attempt directory.
   The original source and frozen verification inputs remain available.
8. Re-read the archived child and verify its hash. Route a `repaired` result to
   static checks and then the configured verification plan.

The child has its own observations. A passing stage on the parent does not
establish the same stage for changed source. A failed parent remains failed even
when the child later passes. Retry permission and publication eligibility are
separate decisions.

## Record

```json
{
  "schema_version": 1,
  "status": "repaired | unsupported | incomplete | repeated | model_unavailable | deadline | archive_failed",
  "attempt_id": "attempt_002_or_null",
  "parent_attempt_id": "attempt_001",
  "origin": "repair",
  "repair_index": 1,
  "method": "model | declaration_tool",
  "response_format": "unified_diff | full_rtl | tool_repair",
  "patch_hunks": 1,
  "candidate_hash": "sha256:..._or_null",
  "sources": [
    {
      "role": "rtl",
      "filename": "candidate.sv",
      "content_hash": "sha256:...",
      "archive_ref": "run_owned_reference"
    }
  ],
  "repair_basis": {
    "observation_ref": "run_owned_reference",
    "diagnostic_codes": [],
    "affected_requirement_ids": [],
    "preserved_requirement_ids": [],
    "error_guidance_ids": []
  },
  "change": {
    "changed_files": [],
    "diff_ref": "run_owned_reference_or_null",
    "summary": "bounded claimed intent, not a verification result"
  },
  "generation": {
    "model_identity": "configured_model",
    "finish_reason": "provider_finish_reason",
    "usage": {"input": null, "output": null, "unit": "tokens"},
    "request_ref": "sanitized_run_owned_reference"
  },
  "failure": null
}
```

For statuses other than `repaired`, the logical record has no new attempt
identity or archived-child claim. `unsupported` means the supplied evidence and
supported source format cannot support a complete repair; it does not authorize
changing requirements. Model, deadline and archive failures retain their own
status.

Use current ProblemDefinition IDs in `repair_basis`. `change.summary` describes
the intended source change and its extent. Fresh observations carry the result.
The record and diff are host metadata, separate from the model's RTL response.

## Implementation Mapping

The runtime currently stores the child CandidateAttempt, its repair subrecord and
model call in separate records. The logical shape above preserves the existing
stage contract. The [project notes](../../../docs/skill-references/rtl-candidate-repair.md)
list current fields and the mapping still needed.
