# Runtime Experience Policy Design

Status: shared policy record retained for the dedicated
[design-pattern retrieval](../skill/rtl-design-memory-retrieval/SKILL.md),
[error retrieval](../skill/rtl-error-memory-retrieval/SKILL.md),
[experience extraction](../skill/rtl-experience-extraction/SKILL.md) and
[experience promotion](../skill/rtl-experience-promotion/SKILL.md) Skills. The
current solver does not execute those specifications or extract, validate or
promote runtime experience.

## Trust States

Every entry has one explicit trust state:

- `candidate`: extracted from a run and confined to that run's evidence. It is
  never returned by runtime retrieval.
- `verified`: its stated cause or pattern has fresh evidence and its source
  hashes are valid, but it has not passed curation and conflict review.
- `promoted`: it passed scope, evidence, deduplication and safety review and may
  be included in a versioned read-only runtime snapshot.

No model statement, keyword match, `success=true` field or model-origin test by
itself advances an entry. Promotion records who or what performed the review,
the policy version and the evidence used.

## Error Lessons

An error lesson contains:

- stable ID, kind, trust state and optional tool/version scope;
- stage, exact diagnostic codes, stable phrases and relevant design features;
- evidence-supported cause, not merely the symptom;
- ordered corrective actions that preserve requirements and checks;
- applicability, counterindications and limitations;
- failing and successful source/result hashes and verification scope.

Promote an error lesson only when the original failure is retained, the cause is
supported by its evidence, the correction is focused or other changes are
accounted for, and a fresh rerun verifies the claimed scope. Extend an existing
same-cause lesson instead of duplicating it. Keep different causes separate even
when their symptoms overlap.

At retrieval, rank exact codes and phrases before stage/feature matches and
semantic similarity. Broad words such as `error`, `failed` and `syntax` are not
sufficient. Return only entries whose trust state is `promoted`, and expose only
the minimum cause, actions, applicability and limitations needed for the repair.

## Design Patterns

A design pattern contains:

- stable ID, kind and trust state;
- normalized problem features and required preconditions;
- the reusable design decision and why it addresses those features;
- implementation invariants rather than a task's complete RTL;
- tradeoffs, alternatives, `avoid_when` conditions and known limitations;
- verification scope, source hashes and any resource/timing context.

Examples include reset/control priority organization, explicit signed-width
handling, parameterized boundary comparison, valid/data pipeline alignment and
default assignment strategies. Do not generalize a choice merely because it is
compact, aesthetically preferred or successful on one task.

Promote a design pattern only when it is separable from task-specific names and
constants, preserves the original interface and behavior, has evidence suitable
for the claim and states where it must not be applied. A model-origin self-test
can produce a candidate pattern, but it is not independent functional evidence.

At initial generation, retrieve by explicit problem features and hard
applicability filters before semantic similarity. The problem and interface
always override a pattern. Limit returned patterns so that memory cannot crowd
out the original specification.

## Extraction

Extraction runs only after solution publication is safe, or later against an
immutable archived run. Its input is the original problem and interface,
attempts, candidate hashes, structured diagnostics, retrieved lesson IDs,
candidate diffs and fresh verification evidence.

For an error candidate, identify a traceable failure, cause, focused change and
successful rerun. For a design candidate, identify the problem features,
decision, invariants, benefits, tradeoffs and exclusions. If evidence cannot
support the causal or quality claim, emit no entry rather than a speculative
lesson.

Remove complete answers, task identifiers, local paths, timestamps, user names,
credentials, raw logs and hidden evaluator material. Retain only evidence
references and hashes needed for later review. Schema or extraction failure is
run evidence; it never changes the selected solution.

## Promotion And Snapshots

Promotion runs outside the request's solving lifecycle. It must:

1. validate schema, trust transition and referenced evidence hashes;
2. confirm that the claim does not exceed its verification scope;
3. remove task-specific or sensitive material;
4. check duplicate, conflicting and obsolete entries;
5. record the promotion decision and catalog version;
6. publish a new catalog atomically without modifying snapshots held by active
   solves.

Concurrent solves use the snapshot captured at their start. New promoted content
is visible only to later solves. Catalog rollback remains possible by version or
content hash.

## Evaluation

Measure memory value on held-out tasks whose prompts and solutions did not
produce the evaluated catalog. Compare at least no memory, promoted error memory,
and promoted error plus design memory. Track first-candidate pass rate, final
pass rate, repair attempts, repeated-error frequency, false matches, token/tool
cost and regressions. Do not promote entries merely to improve the same tasks
from which they were extracted.
