# Current CandidateAttempt Handoff

The model returns text. Only after the host extracts one complete, distinct RTL
source and archives it does `candidate-attempt.json` exist. Model errors,
non-`stop` finish reasons, exhausted time and responses that never yield a valid
source do not create a typed CandidateAttempt file; their available call/event
evidence and the solve stop reason remain elsewhere in the run.

An invalid response format may consume another round as another initial
generation call while budget remains. A provider finish reason other than `stop`
currently ends generation instead of creating a candidate.

## Archived Record

```json
{
  "schema_version": 1,
  "status": "generated",
  "attempt_id": "attempt_001",
  "parent_attempt_id": null,
  "origin": "initial_generation",
  "candidate_hash": "sha256:...",
  "sources": [
    {
      "role": "rtl | tb | xdc",
      "path": "run-relative archived input",
      "source": "original host path",
      "sha256": "hex sha256",
      "origin": "provided | human | model | unknown"
    }
  ],
  "generation_ref": "attempts/attempt_001/generation.json",
  "basis": {
    "source_hashes": ["sha256:..."],
    "problem_definition_ref": "state/problem-definition.json",
    "assumption_ids": [],
    "guidance_ids": []
  },
  "repair": null
}
```

`origin` exists only on testbench source entries. The current candidate identity
is the hash of the sole RTL file; testbench or constraint inputs do not change
that identity. `generation_ref` points to separately retained model/method,
parameters, context and response metadata. The exact complete RTL is retained in
the source entry's archived path.

The host rereads the archived RTL and checks its identity before static gates.
Detailed syntax, interface and functional checks belong to later stages.
