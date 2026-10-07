---
name: rtl-experience-extraction
description: Extract reusable RTL repair lessons and design patterns from completed solve evidence into run-local ExperienceCandidates after final publication.
---

# RTL Experience Extraction

Audience: the competition RTL agent after final publication is safe, or an
authorized later process reading the same immutable archived run.

Turn a completed run into a small set of reusable claims with evidence. Each
entry remains `candidate` until the separate promotion stage reviews it.
The selected solution is already final when this stage starts.

## Inputs and Result

| Input | Use |
| --- | --- |
| `SelectionRecord` with `published` | Identify the selected verified source and completed run |
| `ProblemDefinition` and original problem/interface references | Recover the requirements and assumptions behind each claim |
| Archived `CandidateAttempt` records, parents, hashes and diffs | Connect an implementation decision or repair to exact source |
| `StaticObservation` and `VerificationObservation` records | Establish the observed failure and the scope of fresh verification |
| Retrieved design/error memory IDs | Distinguish a new lesson from another application of an existing lesson |
| Extraction policy and remaining budget | Bound the number of claims, text size and work allowed after publication |

Return `ExperienceCandidates` using the existing
[handoff fields](references/handoff.md). The host checks archive identity, computes
the collection hash and stores the result inside the completed run. Extraction
leaves attempts, selection, final RTL and the captured knowledge snapshot intact.

## Procedure

### 1. Read the Completed Evidence

Start from the retained selection record and follow its attempt and observation
references. Confirm the source/result hashes and parent links before drawing a
conclusion. Review completed records from that run; keep a missing or changed
reference as an extraction failure with its reason.

Use the configured budget. When there is no time for the optional work, record
`skipped`. The runtime records extraction as skipped for `published_empty`, because
there is no selected source from which to form a verified design or repair claim;
an authorized later audit can still inspect that immutable run.

### 2. Identify a Reusable Decision

Choose the kind from the evidence:

- `error_lesson`: a candidate-owned failure, supported cause, focused source
  change and fresh rerun that passes the claimed scope.
- `design_pattern`: a requirement-driven design decision, the behavior it must
  preserve, applicable conditions and verification supporting the stated result.

Design extraction does not require an earlier failure. A first candidate can
produce a design candidate when its selected source identity matches the archive,
the configured verification plan passed, and the implementation exposes a small
recognized structure whose conditions are also present in ProblemDefinition.

Write one claim per cause or design decision. State what changes in a future
implementation when the lesson applies. A summary such as "check the code and
rerun" is a run note; a reusable lesson identifies the actual condition and action.

Keep known cause and observed sequence distinct. If several changes could explain
the result, describe the jointly supported change or leave the claim out. A small
diff and a later pass help locate evidence; they do not establish the cause by
themselves.

### 3. Fill the Candidate

Use the existing fields consistently:

- `claim`: the correction or design choice and the result supported by evidence.
- `applicability`: the relevant circuit behavior and problem features.
- `preconditions`: facts a future problem must satisfy before using the claim.
- `invariants_or_actions`: ordered repair actions for `error_lesson`, or required
  implementation behavior for `design_pattern`.
- `counterindications_or_avoid_when`: concrete conditions that require a different
  approach.
- `limitations`: untested conditions, unresolved assumptions and tradeoffs.
- `evidence`: source hashes, attempt IDs, observation references and the exact
  verification scope.
- `retrieved_memory_ids`: experience that informed the implementation or repair.

For error lessons, preserve the failing stage, diagnostic codes, cause and action
in the claim and its supporting fields. For design patterns, explain the choice
and its reason in `claim`; place necessary behavior in `invariants_or_actions`
and relevant alternatives or tradeoffs in `limitations`.

### 4. Match the Claim to Its Evidence

Report compilation, simulation, synthesis, resource results and timing results
at their own scopes. Successful DUT compilation and synthesis support tool
acceptance; behavioral claims need the corresponding behavioral evidence.
Keep the origin of a test visible when describing its coverage.

Attach the observed tool version, target, clock and parameter assumptions when
they affect the conclusion. Keep portable language or logic claims scoped to
their actual prerequisites. A resource or timing improvement needs a comparable
baseline with the same requirements, tool settings and constraints.

Use [evidence and wording guidance](references/evidence.md) when deciding how
far a claim can be generalized. Leave claims with insufficient support out of
the collection; `empty` is a valid result.

### 5. Prepare the Reusable Text

Write the lesson in terms of signal roles, conditions and behavior. Keep the
complete prompt, RTL and raw logs in the original archive. The reusable text
contains only the decision, conditions, action, limits and evidence references;
remove identifying names, machine paths, credentials and evaluator material.

Preserve behaviorally relevant values or relations. Replacing a tested constant
with an unrestricted parameter would change the claim. Keep the tested range
unless broader coverage exists.

Merge duplicate claims within the run when cause/decision and applicability agree.
Keep distinct causes or incompatible choices separate. Existing memory IDs let
the curator add evidence to the appropriate entry later.

### 6. Retain the Result

Set every emitted entry to `trust_state = candidate`. Validate the fields,
evidence references and configured size limits. The host writes the collection
under the run's experience area and records its hash and disposition.

| Status | Meaning |
| --- | --- |
| `extracted` | At least one supported, schema-valid candidate was retained |
| `empty` | The completed evidence yielded no supported reusable claim |
| `skipped` | Policy or budget omitted this optional stage |
| `failed` | Extraction, evidence validation or storage failed |

The solve ends after this disposition. Shared knowledge becomes available only
through [experience promotion](../rtl-experience-promotion/SKILL.md), performed
separately for later runs.

After each solve completes, a post-solve collector may validate the completed
collection hash and evidence references, then add the candidates to one
project-local flat review catalog (or an explicitly configured persistent
directory). Batch orchestration may idempotently recheck all completed runs.
That catalog is a convenience view: the run-local record remains authoritative,
the candidate trust state does not change, and the active solver never writes or
retrieves the review catalog.
