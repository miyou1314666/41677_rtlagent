# ErrorGuidance Handoff

This is the existing logical stage contract. The coordinator validates candidate
and observation identity, snapshot identity, evidence references and retrieval
limits, then retains the result with the run.

## Record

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
    "producer": {
      "tool": "fodex-static | vivado",
      "version": "normalized version or unknown",
      "language": "systemverilog"
    },
    "rtl_constructs": [],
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
    "stage_mismatch": 0,
    "tool_mismatch": 0,
    "version_mismatch": 0,
    "language_mismatch": 0,
    "rtl_construct_mismatch": 0,
    "diagnostic_mismatch": 0,
    "counterindicated_or_conflicting": 0,
    "outside_budget": 0
  },
  "failure": null
}
```

Use `matched` only with nonempty eligible guidance. Other statuses have an empty
guidance array. The snapshot ID and catalog hash refer to initialization's frozen
view; a catalog change becomes visible in a later run.

`supported_cause` names the historical evidence-supported cause. It is relevant
to the current candidate only through the facts listed in `match_basis`.
`preserve_requirement_ids` uses the current ProblemDefinition IDs, not IDs from
the lesson's source task.

Record the current observation in `observation_ref` even when no lesson matches.
The `query.stage` is the stage that produced the diagnostic, not the next
scheduled stage. Count rejected entries by their actual reason; budget limits
never turn an ineligible lesson into a match.

## Execution Boundary

The runtime freezes and reads the catalogs and records selected IDs. Retrieval
selects only promoted error lessons; it does not write experience entries or
revise the observation's failure ownership.

The implementation mapping and remaining limits are listed in the
[project notes](../../../docs/skill-references/rtl-error-memory-retrieval.md).
