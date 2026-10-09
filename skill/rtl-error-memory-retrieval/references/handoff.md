# ErrorGuidance Handoff

This is the current retained stage shape. The runtime validates the parent
attempt/observation relationship before repair and attaches the observation
archive reference after matching.

## Record

```json
{
  "schema_version": 1,
  "status": "matched | empty | skipped",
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
    "max_context": {"value": 0, "unit": "characters"}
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
      "applies_to_requirement_ids": [],
      "preservation_scope": "Preserve all other requirements.",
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

Use `matched` only with nonempty eligible guidance. `empty` and `skipped` have an
empty guidance array. The current matcher does not emit `unavailable`; catalog
failure is handled during initialization. The snapshot ID and catalog hash refer
to initialization's frozen view; a catalog change becomes visible in a later run.

`supported_cause` names the historical evidence-supported cause. It is relevant
to the current candidate only through the facts listed in `match_basis`.
`applies_to_requirement_ids` contains only IDs supplied by the current diagnostic
and present in the current ProblemDefinition. When it is nonempty,
`preservation_scope` is null. When no reliable mapping exists, the ID list stays
empty and `preservation_scope` carries the single sentence shown above. Historical
lesson IDs never become current requirement IDs. When the current diagnostic
explicitly lists every current requirement, retain those IDs as its affected
mapping; the prompt renderer separately avoids adding labels to every source line.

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
