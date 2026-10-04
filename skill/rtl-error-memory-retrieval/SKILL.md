---
name: rtl-error-memory-retrieval
description: Select applicable promoted error lessons for a candidate-owned static or Vivado failure. Produce bounded ErrorGuidance using the current diagnostic, requirements and frozen experience snapshot before RTL repair.
---

# RTL Error Memory Retrieval

Audience: the competition RTL agent after a static or Vivado observation identifies
an actionable candidate failure and the coordinator allows another attempt.

Select a few error lessons that help explain and correct the current failure.
Use the same frozen experience snapshot as design-memory retrieval. This stage
returns guidance; [candidate repair](../rtl-candidate-repair/SKILL.md) produces
the new RTL.

## Inputs and Output

Use the current archived CandidateAttempt, its StaticObservation or
VerificationObservation, ProblemDefinition, SolveState snapshot, and retrieval
limits. The observation must identify this candidate by attempt ID and hash.
Its cause is candidate-owned, actionable and retryable.
The coordinator owns the repair budget and routes other failure owners to their
appropriate stop or recovery policy.

The default source is [experiences/lessons.json](experiences/lessons.json).
Select only `kind = error_lesson`, `trust_state = promoted` entries from the
captured snapshot. Return ErrorGuidance with the original observation reference,
selected memory IDs, match reasons, useful actions and their limits.

## Retrieval Procedure

### 1. Read the Current Failure

Keep the tool, failing stage, diagnostic code, stable message, source location and
affected requirement IDs when supplied. For a mismatch, retain the stimulus,
expected value, observed value and sample cycle. Start with the earliest causal
diagnostic; later messages may be consequences of the same issue.

Use codes and phrases from the observation. Temporary paths, line numbers and
signal names help locate this candidate's source but usually make poor retrieval
keys. Keep distinguishing details such as the operator, reset form, array shape
or port direction.

Check the stage that produced the message. A compilation error, an elaboration
binding error and a simulation mismatch require different evidence even when
they mention the same signal. Treat a timeout as its recorded outcome until the
observation identifies a candidate-owned cause.

### 2. Check the Lesson's Conditions

For each promoted error lesson, compare:

| Condition | Match against |
| --- | --- |
| Tool and stage | Actual diagnostic producer and stage that ran |
| Diagnostic | Exact code or distinctive message plus its source context |
| Language and version | The supplied SystemVerilog and tool configuration |
| RTL construct | Relevant declaration, operation, state or connection |
| Design conditions | Current widths, reset, latency, parameter range and requirements |
| Evidence scope | What the historical correction actually established |

Require a supported cause, usable corrective actions and their verification
scope. The host validates snapshot content and evidence references before an
entry is considered for matching.

Every promoted error lesson has a required `match_conditions` object. Its
`stages`, `tools`, `languages` and `rtl_constructs` arrays contain one or more
normalized tokens. `tool_versions` is also present; an empty array explicitly
means that the lesson is portable across versions. A nonempty version list is
an exact allowlist. Retrieval rejects a lesson when any required token is not
established by the current observation; an unknown producer or construct never
satisfies a required condition.

A required condition may be supported, contradicted or unknown. Include a lesson
only when its required conditions are supported and its counterindications are
absent. Keep portable language lessons separate from device-, primitive- or
tool-version-specific advice. The run configuration supplies the actual target,
clock and tool version.

An identical diagnostic code narrows the search; the current source and conditions
determine whether the historical cause applies. Broad words such as `error`,
`failed` or `syntax` alone provide no useful match.

### 3. Rank and Combine Useful Matches

First hard-filter tool, version, language, failing stage and RTL constructs.
Among eligible lessons, rank an exact diagnostic-code match before a distinctive
phrase match. Then prefer more specific compatible construct/version conditions
and the longer distinctive phrase. Use the stable memory ID to break otherwise
equal matches. Catalog order is never a ranking signal.

Merge duplicate lessons only when cause, actions and conditions agree, retaining
all memory IDs. Keep unrelated causes separate. When the evidence cannot choose
between conflicting actions, leave those lessons out and let repair reason from
the current diagnostic. The existing handoff has no field for a confirmed choice
between unresolved alternative causes.

### 4. Write Guidance for This Candidate

Carry the lesson's historical cause into `supported_cause`; use `match_basis`
to describe the present evidence that makes it relevant. Historical success is
background evidence, while the current repair still needs a fresh check.

Make corrective actions specific enough to guide the change: identify the kind of
declaration, operation, assignment path or connection to inspect and the required
behavior to preserve. Map `preserve_requirement_ids` to this problem's IDs.
Retain reset semantics, priority, latency, legal inputs and parameter range when
they affect the proposed action.

Use `applicability` for required conditions, `counterindications` for conflicts,
`limitations` for remaining uncertainty, and `verification_scope` for the
historical evidence. Keep complete historical solutions and raw logs in their
source archives; ErrorGuidance needs only the reusable cause, action and scope.

### 5. Fit the Retrieval Budget

Keep the highest-value nonduplicate items within item, serialized-context and
time limits. Preserve each item's conditions and limits when shortening it.
Return fewer items when extra material would repeat the diagnostic or crowd out
the original task and current source. An empty match is a normal result.

Retrieval uses the frozen catalog without a new model or web call. The coordinator
retains the snapshot identity, query, selected IDs, rejection counts and any
retrieval failure.

## Stage Handoff

- `matched`: at least one applicable promoted lesson.
- `empty`: a valid snapshot was searched and yielded no useful eligible lesson.
- `skipped`: the current observation or remaining budget does not call for retrieval.
- `unavailable`: the configured snapshot cannot be used or its identity differs.

The last three states carry an empty guidance array. An explicit empty snapshot
is valid. Repair can use the original task and diagnostic when there is no match;
the coordinator applies the configured policy for skipped or unavailable memory.

The [ErrorGuidance record](references/handoff.md) preserves the existing fields
and status values. The current loader reads this main file only, so the matching
rules needed by the stage are included here.
