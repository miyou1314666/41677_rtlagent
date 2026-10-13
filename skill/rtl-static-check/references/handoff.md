# StaticObservation Handoff

The host constructs this record from retained checker results. The fields and
status values preserve the existing stage contract. The model does not generate
hashes, tool outcomes or artifact references.

## Logical Record

```json
{
  "schema_version": 1,
  "attempt_id": "attempt_001",
  "candidate_hash": "sha256:...",
  "status": "passed | failed | unavailable | unknown",
  "eligible_for_vivado": true,
  "producer": {
    "tool": "fodex-static",
    "version": "1",
    "language": "systemverilog"
  },
  "rtl_constructs": [],
  "cause": {
    "owner": "none | candidate | input | tool | internal",
    "kind": "stable_cause_code",
    "retryable": false,
    "actionable": false
  },
  "gates": [
    {
      "name": "source_support | interface | saturating_add_width | counter_transition_pulse | source_delimiters | reset_event_control | mixed_output_drivers | memory_read_write_exclusion | elastic_consume_first | two_entry_fifo_structure | retry_undriven_state | retry_public_state_ownership | retry_attempt_bound | retry_latched_limits | retry_idle_scope | retry_timeout_path | retry_terminal_wait_clear | retry_start_clears_result",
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

## Field Use

`attempt_id` and `candidate_hash` identify the exact archived source checked.
Use the single-source hash defined by candidate generation and repair.
`gates` contains the configured checks actually attempted. A finding that is
outside those gate names stays in referenced evidence.

`producer` identifies the deterministic host checker. `rtl_constructs` contains
normalized facts conservatively recognized in the exact candidate source or a
failed gate; absence means unknown, not a match.

`scope.established` names only completed gates. The current host always emits
`source_support` and `interface`, and emits only those semantic source-hazard
gates whose affirmed feature and narrow applicability requirements hold.
`mixed_output_drivers` runs whenever the supported top interface can be read.
A failed model-facing static projection contains every current failed gate
summary and diagnostic code, while its source location remains the first failed
gate's location. Vivado observations retain their single causal diagnostic rule.
A pass remains labelled as `source_support` plus
`public_interface`; optional gates prove only that their exact anti-pattern was
not found. For prompt-only lists, the interface label covers only
name/direction/bit-count comparison. It cannot establish behavior, complete
syntax or tool acceptance. Keep later tool stages in `not_established`.

`cause.retryable` and `cause.actionable` describe the repair disposition. The
coordinator checks its remaining budget before making the next call. Static
eligibility is a result for this candidate, independent of whether another
attempt remains possible.

The runtime appends archive references outside this logical record. Current
field mapping and checker limits are described in the
[project notes](../../../docs/skill-references/rtl-static-check.md).
