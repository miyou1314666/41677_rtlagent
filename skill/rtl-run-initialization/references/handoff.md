# SolveState Handoff

The host creates this logical record during initialization and updates its
histories as the solve proceeds. Original inputs, limits and snapshot identity
continue to identify the same run.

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
      "kind": "problem | interface",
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
    "max_total_candidates": 1,
    "max_guidance_context_chars": 1,
    "max_estimated_context_tokens": 1000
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
      "identity": "configured_non_secret_identity",
      "availability": "configured",
      "stages": ["preflight", "compile", "elaborate", "simulate", "synthesize"]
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

Time values use one host-defined unit. Monotonic timestamps belong to the current
process clock and are not portable wall-clock timestamps. Refresh remaining work
time from the deadline at stage boundaries; a saved remaining-time value records
that instant.

Capabilities describe the supplied configuration. The stage list is a superset,
not a promise that every stage will run; the attempt-specific verification plan
chooses the actual path later. Actual probe and tool outcomes belong to later
observations. A source marked absent has no usable archive reference. The current
host records only problem and optional interface sources here, not separate
behavioral-evidence attachments. Attempt and observation references resolve
within this run.

Current Python mapping is documented in
[the integration notes](../../../docs/skill-references/rtl-run-initialization.md).
