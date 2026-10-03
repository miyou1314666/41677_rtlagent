---
name: rtl-candidate-selection
description: Choose an eligible archived RTL candidate from its static and verification evidence and publish the final source or empty result under the configured policy. Record candidate identity, verification scope and the reason for selection.
---

# RTL Candidate Selection and Publication

Audience: the competition RTL agent when a verification plan passes or the
coordinator stops generation and repair.

Select the best supported eligible candidate from the completed attempts and
publish its archived source. This is a host decision based on records; selection
requires no further model generation or tool run.

## Inputs and Output

Use SolveState, all archived CandidateAttempt records, their StaticObservation
and VerificationObservation records, the frozen verification plan, publication
policy, current deadline and output location. No attempts is a valid inventory
after initialization, decomposition or generation stops.

Produce a SelectionRecord and the externally required solution. In the current
single-source flow, publish the selected RTL as `solution.v`; an empty result
is an empty file. Retain diagnostics and selection metadata in the run archive.

## Selection Procedure

### 1. Associate Each Candidate with Its Evidence

Close the attempt inventory and preserve the solve stop reason. Match observations
to attempt ID and source hash. Recheck archive contents and decisive evidence
references before using them.

Use each candidate's own results. A repair is a new source version, so a parent's
pass or failure remains with the parent. A matching source hash alone is
insufficient to transfer evidence from a different tool configuration, target,
constraints or verification plan.

Each attempt may have its own plan ID. Compare the required stages, frozen test
identity and common configuration when assessing comparable evidence across
attempts; candidate IDs and remaining time naturally differ.

When a record claims a check ran, confirm its referenced evidence exists and
matches the source. Missing claimed evidence or conflicting identities is an
integrity failure. A check recorded as unrun remains unverified and is considered
under the fallback policy below.

### 2. Determine Which Candidates Are Eligible

| Evidence | Selection consequence |
| --- | --- |
| A retained static `failed` result | Reject this candidate |
| A retained verification `failed` result | Reject this candidate, whatever its retryability |
| Required static gates and complete configured verification plan pass | Eligible with the recorded verification scope |
| Static gates pass, verification is incomplete, unknown, unavailable or absent | Eligible only when `publication_policy.allow_unverified` is true |
| Required static gates lack a pass | Ineligible, including the unverified path |
| Source or decisive evidence fails integrity checks | Ineligible |

A retained failed result stays decisive for that candidate. Retryability controls
whether the coordinator may create another attempt; it leaves this verdict intact.

Keep `eligible`, `verification_status` and `required_plan_complete` distinct.
A DUT-only compile/synthesis plan can be complete while functional behavior
remains unverified. Preserve that distinction in `verification_scope` and
`unverified_scope`.

### 3. Compare Eligible Candidates

Use the configured evidence order:

1. A completed required plan ahead of an unverified fallback.
2. Broader evidence mapped to mandatory requirements and configured stages.
3. Fewer unresolved gaps within otherwise comparable scopes.
4. Stronger independent expected results ahead of unreviewed model-origin tests.
5. Fewer material warnings within the same established scope.
6. Earlier attempt ID when the evidence is otherwise equal.

Compare coverage only when the records identify what was checked. A larger test
count, longer simulation or model confidence alone does not establish broader
coverage. Keep incomparable scopes explicit and use the stable tie-break when
the earlier criteria cannot distinguish candidates.

Use resource and timing results only for requirements the task or configured plan
actually imposes and only under comparable tool, device and clock settings.
Synthesis estimates establish their reported scope; post-route timing and board
operation require their own evidence.

The newest candidate has no preference merely because it is a repair. An earlier
eligible source remains available when a later attempt is rejected.

### 4. Publish the Archived Source

Copy the selected source from its archive and confirm that the output hash
matches the selected candidate. Publish the complete DUT and helpers in the
required source format. Keep testbenches, logs and internal JSON records in the
archive.

When no candidate is eligible, publish the configured empty representation and
retain the reason. Stage output through the existing atomic file boundary within
the publication reserve.

Write the SelectionRecord with the selected attempt and hash, rejected-attempt
reasons, actual verification scope, stop reason, snapshot and used skill/memory
IDs. Mark completion after both output and record are retained. If one write
fails, retain `publication_failed` and identify the incomplete boundary.

## Stage Handoff

The [SelectionRecord contract](references/handoff.md) preserves the existing
fields and statuses:

- `published`: the selected source and selection record are retained.
- `published_empty`: the empty result and reason are retained.
- `publication_failed`: the output or record could not be safely retained.

[Experience extraction](../rtl-experience-extraction/SKILL.md) follows successful
publication or reads a completed archive later. Its outcome leaves the published
answer unchanged. The current loader includes this main file only; essential
selection rules remain here.
