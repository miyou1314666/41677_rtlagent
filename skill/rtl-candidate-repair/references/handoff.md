# Current Repair Attempt Handoff

A successful repair is archived as another `CandidateAttempt` whose status is
`repaired`. The host may first use a bounded declaration repair or source-bound
negative-decimal-literal repair; otherwise it calls the model and accepts one
complete RTL fence or one strict unified diff that reconstructs a complete source
in memory.

Invalid/no-op patches, incomplete source, repeated source, model failure or
budget exhaustion create no repaired CandidateAttempt. Their available event,
call or host-repair probe evidence remains separate; the current runtime does
not serialize the larger typed no-repair result vocabulary from earlier designs.

## Preconditions

The runtime admits repair only for a failed observation whose cause is
candidate-owned, actionable and retryable, with a remaining round and positive
work budget. It matches the parent attempt/hash and observation reference before
use. Every accepted child returns through static checking and then its own
verification plan.

## Archived Record

```json
{
  "schema_version": 1,
  "status": "repaired",
  "attempt_id": "attempt_002",
  "parent_attempt_id": "attempt_001",
  "origin": "repair",
  "candidate_hash": "sha256:...",
  "sources": [],
  "generation_ref": "attempts/attempt_002/generation.json",
  "basis": {
    "source_hashes": [],
    "problem_definition_ref": "state/problem-definition.json",
    "assumption_ids": [],
    "guidance_ids": []
  },
  "repair": {
    "observation_ref": "run-relative observation reference",
    "repair_index": 1,
    "method": "model | declaration_tool | negative_literal_tool",
    "response_format": "full_rtl | unified_diff | tool_repair",
    "patch_hunks": 0,
    "affected_requirement_ids": [],
    "change_summary": "bounded unified diff text",
    "change_summary_truncated": false
  }
}
```

`sources` uses the same archived input entries as initial generation.
`affected_requirement_ids` contains only current ProblemDefinition IDs explicitly
carried by the parent failure diagnostic; it remains empty when that evidence is
absent or unknown and is not inferred from diff text. `change_summary` contains
at most 8000 characters inline rather than a separate diff reference.
`guidance_ids` carries the compact guidance IDs actually sent on that repair call.

`generation_ref` identifies either model-call metadata or host-tool metadata that
says the model was not invoked. The repaired child's source hash
and all later observations are independent of its parent. A parent pass or
failure is never transferred to changed source.
