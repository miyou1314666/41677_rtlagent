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
| 0. Initialize | [`rtl-run-initialization`](../rtl-run-initialization/SKILL.md) | Problem, optional interface/evidence, limits, injected model/verifier configuration, run storage and promoted knowledge selection | Validated `SolveState` with immutable sources, deadline, reserve, limits, capability identities, knowledge snapshot and empty histories |
| 1. Decompose problem | [`rtl-problem-decomposition`](../rtl-problem-decomposition/SKILL.md) | Immutable problem, optional explicit interface and supplied behavioral evidence such as waveforms or tables | `ProblemDefinition` with status, interface, traceable requirements, normalized evidence, ambiguities, retrieval features and behavioral obligations |
| 2. Retrieve design experience | [`rtl-design-memory-retrieval`](../rtl-design-memory-retrieval/SKILL.md) | Ready `SolveState`, `ProblemDefinition`, immutable promoted-memory snapshot and retrieval limits | Bounded `DesignGuidance` with snapshot provenance, IDs, applicability, exclusions and limitations |
| 3. Generate candidate | [`rtl-candidate-generation`](../rtl-candidate-generation/SKILL.md) | Ready `SolveState`, original inputs, `ProblemDefinition`, `DesignGuidance`, model configuration, prior hashes and generation budget | One complete, hashed and archived `CandidateAttempt`, or a typed no-candidate result |
| 4. Run static gates | [`rtl-static-check`](../rtl-static-check/SKILL.md) | Archived `CandidateAttempt`, authoritative interface/top, supported dependency capabilities and stage budget | Structured `StaticObservation` with candidate integrity, gate outcomes, failure ownership and Vivado eligibility |
| 5. Verify with Vivado | [`rtl-vivado-verification`](../rtl-vivado-verification/SKILL.md) | Statically eligible archived candidate, verification obligations, injected verification plan, frozen self-test if configured, isolated storage and stage budget | Structured `VerificationObservation` with separate outcome/cause, retryability, actual scope and immutable evidence |
| 6. Retrieve error experience | [`rtl-error-memory-retrieval`](../rtl-error-memory-retrieval/SKILL.md) | Ready `SolveState`, current candidate-owned actionable observation, `ProblemDefinition`, immutable promoted-memory snapshot and retrieval limits | Bounded `ErrorGuidance` with diagnostic provenance, IDs, actions, applicability, counterindications and limitations |
| 7. Repair candidate | [`rtl-candidate-repair`](../rtl-candidate-repair/SKILL.md) | Ready `SolveState`, original inputs, `ProblemDefinition`, failed archived candidate, same-candidate actionable observation, `ErrorGuidance`, prior hashes and repair budget | `RepairAttempt` identifying a new complete archived child, or a typed no-repair result |
| 8. Select and publish | [`rtl-candidate-selection`](../rtl-candidate-selection/SKILL.md) | Frozen attempt inventory, all same-candidate observations, archive integrity, stop reason, remaining hard-deadline budget, publication policy and output boundary | Atomically published final solution or required empty result plus immutable `SelectionRecord` |
| 9. Extract experience | [`rtl-experience-extraction`](../rtl-experience-extraction/SKILL.md) | Safely published output/`SelectionRecord`, immutable run graph and evidence, retrieved-memory provenance, extraction policy and post-publication budget | Hashed run-local untrusted `ExperienceCandidates`, or explicit empty/skipped/failed disposition |
| 10. Curate and promote | [`rtl-experience-promotion`](../rtl-experience-promotion/SKILL.md), explicitly authorized and outside the solve | Hashed run-local candidates, immutable evidence, current catalog/hash, curation/evaluation policy, reviewer authority and atomic publication boundary | `PromotionResult` with decisions and any new immutable snapshot for future runs |

## Stage Sequence

1. Invoke run initialization to freeze the original sources, bounded limits,
   injected capabilities and knowledge snapshot, then reserve time for
   publication and cleanup. Stop before decomposition when initialization is
   `blocked`.
2. Invoke problem decomposition, including waveform/table evidence supplied in
   the problem. Stop before generation when its handoff is `blocked`; otherwise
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
   attempt budget is exhausted, a candidate repeats, or the failure is unknown,
   non-retryable or not candidate-owned.
8. Select and publish an eligible result before the hard deadline. Retain failed
   candidates in history and apply the configured unverified-publication policy
   only to candidates whose known results allow it.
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

`CandidateAttempt.status = generated` describes successful initial generation.
`RepairAttempt.status = repaired` describes successful repair. Both identify an
archived candidate that enters static checking. Keep these stage dispositions
separate from `StaticObservation.status` and `VerificationObservation.outcome`.
The repaired child's evidence starts with its own static observation.

Every diagnostic, selected guidance and verification result must identify its
source attempt or snapshot. Preserve current ProblemDefinition requirement IDs
when recording affected behavior. A historical lesson's IDs remain historical.

## Verification Plan and Budgets

The configured verification plan determines which checks are required. Self-test
mode `generate` prepares the testbench before RTL generation; `auto` prepares it
after the first static pass when tools are available. Both derive it from the task
and reuse the frozen bench across repairs. Mode `off` prepares no bench. This
preparation belongs to the existing verification capability; verification records
the bench's origin and coverage. Generation and repair produce DUT source.

Keep the plan, target, clocks and test expectations fixed across a repair chain.
A plan change needs a distinct recorded plan; selection then compares evidence
within its established scope. A DUT-only compile/elaborate/synthesis run and a
run with behavioral simulation report different scope even if both pass.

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
| `DesignGuidance.status = skipped` or `unavailable` | Apply the configured memory-failure policy and retain the retrieval disposition |
| Generation returns `incomplete` and policy permits another call | Retry initial generation within the remaining call and time limits; otherwise selection |
| Generation returns `repeated`, `deadline`, `archive_failed` or `model_unavailable` | Retain the cause and proceed to selection/publication under the configured policy |
| Static observation passes | Vivado verification |
| Static observation fails with candidate ownership, actionable evidence and retryable=true | Error-memory retrieval, then repair |
| Verification passes | Selection/publication |
| Verification fails with candidate ownership, actionable evidence and retryable=true | Error-memory retrieval, then repair |
| Failure is testbench-, verification-configuration-, tool-, environment-, license- or invocation-owned | Stop RTL repair and select/publish by policy |
| `ErrorGuidance.status = matched` or `empty` | Bounded candidate repair |
| `ErrorGuidance.status = skipped` or `unavailable` | Apply memory-failure policy; repair only from current evidence when allowed |
| RepairAttempt.status = repaired with a new archived child | Static gates for that child |
| Repair result has no complete distinct candidate | Selection/publication |
| Result is unknown or non-retryable | Preserve evidence and select/publish by policy |
| Deadline reserve or attempt limit is reached | Selection/publication |
| `SelectionRecord.status = published` | Optional experience extraction |
| `SelectionRecord.status = published_empty` | Record extraction as skipped and end the solve |
| `SelectionRecord.status = publication_failed` | Retain and report the publication failure |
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

The solve ends only after the required solution output and selection record are
safe, or after a publication failure is retained and reported. The completion
record includes the selected attempt or empty result, stop reason, actual
verification scope, unverified-publication status, knowledge snapshot, invoked
stage Skills, retrieved memory IDs and experience-extraction disposition.
