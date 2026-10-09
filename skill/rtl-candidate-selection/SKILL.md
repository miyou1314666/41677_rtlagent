---
name: rtl-candidate-selection
description: Publish the first configured-plan pass, or the first policy-eligible static-pass fallback, using the current solver's deterministic attempt-order policy.
---

# RTL Candidate Selection and Publication

Audience: the competition RTL agent when verification passes or the solve stops.
The host performs this decision without another model or verification call.

## Current Selection Policy

The current solve loop stops at the first candidate whose complete configured
verification plan returns `passed`. That candidate is selected immediately; the
runtime does not continue generating alternatives and does not rank multiple
plan-passing candidates.

If no verified candidate was selected and `allow_unverified` is true, the host
examines attempts in creation order and selects the first attempt that:

1. was added to the fallback inventory after an overall static `passed` result;
2. still has a static `passed` observation; and
3. has no retained verification outcome equal to `failed`.

Thus an absent, `unknown` or `unavailable` verification result does not block the
explicit unverified fallback. A retained verification `failed` result does.
When `allow_unverified` is false, no fallback candidate is selected.

This is an attempt-order rule. The current host does not compare requirement
coverage, independent-oracle strength, warning counts, resource use or timing
results across eligible candidates. A repair has no special preference except
its position in the attempt sequence.

## Evidence and Archive Checks

Before publication, the archive revalidates the selected attempt. A verified
selection requires a successful matching retained Vivado result. An unverified
selection requires the explicit policy, a passing static observation and no
failed verification observation.

The selected source is reread from the attempt archive. The host copies the
selected attempt into the run's `final/` archive area and writes the externally
required RTL bytes to `solution.v`. If no attempt qualifies, it writes an empty
`solution.v`.

`Workspace.write` atomically replaces the individual external file. The final
archive export, external file and `SelectionRecord` are separate writes; the
current implementation does not provide one transaction spanning all of them.
A publication exception propagates rather than reliably producing a structured
`publication_failed` record.

## Current SelectionRecord

The host records `published` when a candidate was selected and
`published_empty` otherwise. It includes selected identity, rejected attempts,
solve stop reason, snapshot/Skill/memory provenance and the output hash.

For a verified selection:

- `verification_status = passed_recorded_scope`;
- `required_plan_complete = true`;
- `ranking_basis = ["configured plan passed"]`.

For an unverified fallback:

- `verification_status = unverified`;
- `required_plan_complete = false`;
- `unverified_publication = true`;
- `ranking_basis = ["explicit unverified publication policy"]`.

`verification_scope` and `unverified_scope` are copied from the selected
verification observation when it exists. `requirement_coverage` is currently
always empty; it must not be presented as a completed requirement-to-evidence
mapping.

Rejected-attempt reason codes are derived only from non-passing static or
verification statuses; an otherwise eligible but later attempt receives
`not_selected`.

The record's `publication.archive_record_ref` currently points to
`final/selection.json` only when a candidate is selected, while the stage record
itself is always written separately as `final/selection-record.json`. For an
empty publication the former field is null.

See the exact [SelectionRecord handoff](references/handoff.md). Experience
extraction runs only for `published` and is skipped for `published_empty`.
