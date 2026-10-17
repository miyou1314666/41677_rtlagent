---
name: rtl-solving-workflow
description: Coordinate one RTL solve through initialization, problem decomposition, experience retrieval, generation, checks, repair and publication. Track stage handoffs and deadlines, then arrange experience extraction after publication.
---

# RTL Solving Workflow

Audience: the competition RTL agent. This skill defines stage order and handoffs;
each stage defines its own decisions and result.

The host selects stages and enforces transitions, budgets and evidence identity.
Model instructions apply within the selected generation or repair call. Loading
a skill records the intended stage; its actual execution is performed by the
host and the configured model or tool capability.

## Coordinator Responsibilities

The coordinator owns:

- the ordered stage sequence and current phase;
- immutable problem inputs and the run-owned state passed between stages;
- the monotonic deadline, publication reserve and configured attempt limits;
- stage entry conditions, handoff validation, transition and stop decisions;
- candidate eligibility, final selection, publication and completion reporting;
- one immutable runtime-knowledge snapshot for the duration of the solve.

Load the skill selected for the current stage. Keep original task inputs and
the required handoffs available, while using only the selected experience and
current diagnostic. Stage names and input/output fields are shared identifiers
across this workflow and the stage documents.

## Workflow

| Phase | Stage Skill | Required input | Required handoff |
| --- | --- | --- | --- |
| 0. Initialize | [`rtl-run-initialization`](../rtl-run-initialization/SKILL.md) | Problem, optional interface, validated limits, injected model/verifier configuration, run storage and promoted knowledge selection | Current `SolveState` with source hashes, deadlines, mapped round limits, configured identities, knowledge snapshot and empty histories |
| 1. Decompose problem | [`rtl-problem-decomposition`](../rtl-problem-decomposition/SKILL.md) | Immutable problem and optional explicit interface | Deterministic `ProblemDefinition` with a simple inferred interface, at most 100 line-based requirements, lexical retrieval features and mirrored obligations; structured behavioral evidence is currently empty |
| 2. Retrieve design experience | [`rtl-design-memory-retrieval`](../rtl-design-memory-retrieval/SKILL.md) | Ready `SolveState`, `ProblemDefinition`, immutable promoted-memory snapshot and retrieval limits | Bounded `DesignGuidance` with snapshot provenance, IDs, applicability, exclusions and limitations |
| 3. Generate candidate | [`rtl-candidate-generation`](../rtl-candidate-generation/SKILL.md) | Ready `SolveState`, original inputs, compact `ProblemDefinition`/`DesignGuidance`, model configuration, prior hashes and generation budget | One complete, hashed and archived `CandidateAttempt`; failures create no attempt handoff and remain in calls/events plus stop reason |
| 4. Run static gates | [`rtl-static-check`](../rtl-static-check/SKILL.md) | Archive-validated candidate, original problem/interface and required top | `StaticObservation` with source/interface gates plus applicable narrow arithmetic/counter anti-pattern gates, ownership and Vivado eligibility |
| 5. Verify with Vivado | [`rtl-vivado-verification`](../rtl-vivado-verification/SKILL.md) | Statically eligible archived candidate, host-built attempt plan, frozen self-test if configured, isolated storage and remaining budget | Structured `VerificationObservation` with separate outcome/cause, retryability and actual reported scope |
| 6. Retrieve error experience | [`rtl-error-memory-retrieval`](../rtl-error-memory-retrieval/SKILL.md) | Ready `SolveState`, current candidate-owned actionable observation, `ProblemDefinition`, immutable promoted-memory snapshot and retrieval limits | Bounded `ErrorGuidance` with diagnostic provenance, IDs, actions, applicability, counterindications and limitations |
| 7. Repair candidate | [`rtl-candidate-repair`](../rtl-candidate-repair/SKILL.md) | Ready `SolveState`, original inputs, failed archived candidate, same-candidate actionable observation, compact problem/error guidance, prior hashes and repair budget | New complete `CandidateAttempt` with `status = repaired`; failures create no repaired-attempt handoff |
| 8. Select and publish | [`rtl-candidate-selection`](../rtl-candidate-selection/SKILL.md) | Attempt inventory, same-candidate observations, archive integrity, stop reason and publication policy | First configured-plan pass, first policy-eligible static-pass fallback, or empty output; the archive export, external file and `SelectionRecord` are separate writes |
| 9. Extract experience | [`rtl-experience-extraction`](../rtl-experience-extraction/SKILL.md) | Safely published output/`SelectionRecord`, immutable run graph and evidence, retrieved-memory provenance, extraction policy and post-publication budget | Hashed run-local untrusted `ExperienceCandidates`, or explicit empty/skipped/failed disposition |
| 10. Curate and promote | [`rtl-experience-promotion`](../rtl-experience-promotion/SKILL.md), explicitly authorized and outside the solve | Already reviewed entry or repository-reviewed seed manifest, expected parent hash, reviewer/evaluation metadata, lock/history/result locations | Locked rollback-capable catalog update for future snapshots; review and evaluation are not automated by the publisher |

## Stage Sequence

1. Invoke run initialization to freeze the original sources, bounded limits,
   injected capabilities and knowledge snapshot, then reserve time for
   publication and cleanup. Stop before decomposition when initialization is
   `blocked`.
2. Invoke the current deterministic decomposition. It retains line text and
   simple interface/features but does not semantically normalize waveform/table
   evidence. Stop before generation when its handoff is `blocked`; otherwise
   retain the original sources alongside the decomposition.
3. Invoke design-memory retrieval against the captured snapshot. A valid empty
   result continues without memory; selected guidance remains subordinate to the
   original requirements. Then generate and archive a complete candidate.
4. Run static gates. A candidate rejected here may enter repair only when the
   observation is candidate-owned, actionable and retryable.
5. Run the configured Vivado verification scope for a statically eligible
   candidate. Preserve outcome and failure cause as separate fields.
6. On a retryable candidate failure, retrieve applicable promoted error guidance
   and invoke bounded repair. Every new candidate returns to static gates before
   any dependent verification stage.
7. Stop new attempts when checks pass, the deadline reserve is reached, the
   attempt budget is exhausted, or the failure is unknown, non-retryable or not
   candidate-owned. A repeated model repair is rejected before archival and gets
   at most one feedback retry within that same call/round budget; a second repeat
   or an exhausted budget stops the solve. Tool repeats stop immediately.
8. Publish the first verification-plan pass. If none passed and policy permits,
   use the first creation-order static pass with no failed verification verdict.
   Otherwise publish the empty result. Retain failed candidates in history.
9. Only after publication is safe, extract run-local experience candidates when
   the remaining budget and policy allow it. Extraction never changes the result.
10. Curate and promote experience outside the solve. Later solves can observe a
    promoted entry only through a newly loaded immutable snapshot.

## Candidate and Evidence Identity

Initial generation supplies complete RTL and helpers in one `verilog` fence.
Repair supplies either the strict single-source `diff` defined by its stage Skill
or complete RTL. The host reconstructs complete source before saving
`candidate.sv` and calculating its SHA-256 identity. The attempt ID locates the
source in run history; a repair also records its parent.

`CandidateAttempt.status = generated` describes successful initial generation;
the same handoff uses `CandidateAttempt.status = repaired` for a successful
repair child. Both identify an archived candidate that enters static checking. Keep these stage dispositions
separate from `StaticObservation.status` and `VerificationObservation.outcome`.
The repaired child's evidence starts with its own static observation.

Every diagnostic, selected guidance and verification result uses its source
attempt or snapshot where the current handoff provides that field. Repair records
copy only current ProblemDefinition IDs explicitly carried by the parent failure
diagnostic into `affected_requirement_ids`; they leave it empty when no reliable
mapping exists. Selection still leaves `requirement_coverage` empty. Do not infer
either mapping from source differences, and keep historical lesson IDs historical.

## Verification Plan and Budgets

The configured verification plan determines which checks are required. Self-test
mode `generate` prepares the testbench before RTL generation; `auto` and `config`
prepare it after the first static pass when tools are available. These modes
derive it from the task and reuse the frozen bench across repairs. Mode `off`
prepares no bench. This
preparation belongs to the existing verification capability; verification records
the bench's origin and coverage. Generation and repair produce DUT source.

Keep the frozen testbench and its expectations fixed across a repair chain. The
current attempt plan records stage names, top, testbench identity, latch policy
and timeout, but not target, Vivado version, clocks or XDC. Those settings must
be read from retained verifier evidence. A DUT-only compile/elaborate/synthesis
run and a run with behavioral simulation report different scope even if both pass.

Charge work to the existing run budget: self-test generation, retrieval, model
calls, tool execution and archive work all use elapsed time. Before starting a
new call, cap its timeout by the work deadline. Preserve the publication reserve
when a response is incomplete or a tool is unavailable. Retry decisions use
failure ownership, actionable evidence and remaining allowances together.

## Transition Rules

| Current result | Next phase |
| --- | --- |
| `SolveState.status = ready` | Problem decomposition |
| `SolveState.status = blocked` | Selection/publication with an empty candidate inventory |
| `ProblemDefinition.status = ready` | Design-memory retrieval |
| `ProblemDefinition.status = ready_with_assumptions` | Record assumptions, then design-memory retrieval |
| `ProblemDefinition.status = blocked` | Selection/publication with no generated candidate |
| `DesignGuidance.status = matched` | Candidate generation with bounded guidance |
| `DesignGuidance.status = empty` | Candidate generation without design guidance |
| Design retrieval is bypassed because Skills are disabled | Candidate generation without runtime guidance |
| Design retrieval does not return `matched`, `empty` or declared `skipped` | Routing fallback to selection/publication; catalog load failures normally block during initialization |
| Initial-generation response has invalid extractable formatting | Consume the round and make another initial-generation call while rounds and time remain |
| Generation returns a non-`stop` finish reason, model error, repeated source or exhausted time | Stop generation and proceed to selection/publication under the configured policy |
| First repeated model repair with an available round | Reject without a new attempt or tool call, retain the bound parent/observation, and retry once with rejection feedback |
| A repeated repair after that recovery or without an available round | Selection/publication with `repeated_candidate` |
| Static observation passes | Vivado verification |
| Static observation fails with candidate ownership, actionable evidence and retryable=true | Error-memory retrieval, then repair |
| Verification passes | Selection/publication |
| Verification fails with candidate ownership, actionable evidence and retryable=true | Error-memory retrieval, then repair |
| Failure is not candidate-owned/actionable/retryable | Stop RTL repair and select/publish by policy |
| `ErrorGuidance.status = matched` or `empty` | Bounded candidate repair |
| Error retrieval is bypassed because Skills are disabled | Candidate repair from the current observation without runtime memory |
| Error retrieval does not return `matched` or `empty` | Routing fallback to selection/publication |
| RepairAttempt.status = repaired with a new archived child | Static gates for that child |
| Repair result has no complete distinct candidate | Selection/publication |
| Result is unknown or non-retryable | Preserve evidence and select/publish by policy |
| Deadline reserve or attempt limit is reached | Selection/publication |
| `SelectionRecord.status = published` | Optional experience extraction |
| `SelectionRecord.status = published_empty` | Record extraction as skipped and end the solve |
| Experience extraction returns `extracted`, `empty`, `skipped` or `failed` | End solve; promotion remains outside the solve |

## Handoff Rules

- Validate the required stage fields and references before advancing. A missing
  or malformed handoff is an internal failure with its own retained evidence.
- Preserve original inputs, hashes, stage Skill identity, knowledge snapshot,
  observations and stop reasons in run evidence.
- A stage owns its result. Re-enter the owning stage when an upstream handoff
  needs revision and retain the previous result for tracing affected attempts.
- Use diagnostics and experience for their documented task scope, with the
  original requirements and configured policy governing decisions.
- Report the selected attempt together with the checks that ran and the scope
  they established. Keep an unverified publication explicitly identified.

## Completion

The normal solve ends after the required solution output and selection record
are written. These writes are not one cross-file transaction; a publication
exception is handled by the outer entry point and is not guaranteed to produce
`SelectionRecord.status = publication_failed`. The completion record includes
the selected attempt or empty result, stop reason, actual
verification scope, unverified-publication status, knowledge snapshot, invoked
stage Skills, retrieved memory IDs and experience-extraction disposition.
