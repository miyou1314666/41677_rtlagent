---
name: rtl-experience-promotion
description: Review completed-run RTL ExperienceCandidates, verify reusable claims and publish an authorized versioned knowledge snapshot for future runs, outside active solves.
---

# RTL Experience Promotion

Audience: an explicitly authorized runtime-knowledge curator or maintenance
process outside every active solve.

Review candidate lessons, retain useful evidence-supported knowledge and publish
a new snapshot for later solves. This is a separate curation operation after
[experience extraction](../rtl-experience-extraction/SKILL.md), with authority to
update the shared catalog. Active solves retain the snapshot captured at startup.

## Current Automation Boundary

This Skill describes work an authorized curator must perform; the runtime and
publication script do not automatically execute the evidence review, causal
judgment, duplicate/conflict analysis or held-out evaluation below.

The current `scripts.experience_catalog` boundary can inspect catalogs, publish
one entry that has already been reviewed, idempotently synchronize typed
repository-reviewed seed manifests, or narrow an existing design entry's
preconditions. It validates the supplied entry and metadata, checks the expected
parent hash under a lock, retains snapshots, atomically replaces affected catalog
files and rolls them back on failure. It does not convert an ordinary run-local
candidate into a catalog entry or decide that it deserves promotion.

## Inputs and Result

Read the hashed `ExperienceCandidates` collections, their immutable source and
verification evidence, the current catalog identity, the curation/evaluation
policy, and the reviewer identity and authority. The current publication process
also needs an expected parent hash, catalog-pair lock, history root and distinct
result path so it can retain snapshots and roll back partial multi-file updates.

Candidates may be selected from the project-local flat review catalog (or an
explicitly configured persistent directory) updated after each solve and
optionally rechecked after a batch. Treat that file as an index only: require
`trust_state = candidate`, use
`kind` to select the design or error review path, and resolve every provenance
link back to the immutable run collection and evidence before deciding. A
`review_status` of `pending` is not verification or promotion evidence.

The curator should retain review decisions outside the active solve. When an
already approved entry is handed to the current publisher, it returns the actual
committed snapshot and one `promoted` decision. Seed synchronization can return
multiple `promoted`/`existing` decisions. Use the current implementation notes in
the [handoff](references/handoff.md); do not infer automated review states from a
successful catalog write.

## Procedure

### 1. Resolve the Evidence

Check collection and evidence hashes against the completed runs. Follow source,
parent, diagnostic and verification references to the exact attempts under review.
Record unreadable or changed evidence as a candidate decision, and collection-wide
identity or authority problems as a blocked publication.

Keep the current catalog hash as the parent of the proposed update. It provides
the reference for duplicate review and the later concurrent-change check.

### 2. Verify Each Claim

For an `error_lesson`, establish the failing stage and diagnostic, the supported
cause, the corrective action and a fresh successful rerun under the same required
checks. Account for other material changes between attempts. Give different causes
separate entries even when their messages overlap.

For a `design_pattern`, establish the problem features, necessary preconditions,
design decision, preserved behavior and exact verification scope. Record useful
alternatives, tradeoffs and conditions that call for another choice. A design can
be reusable without being better than every alternative; performance comparisons
need matching requirements, targets and tool settings.

Judge each claim against its own evidence. Compilation, model-origin tests,
independent behavioral checks, synthesis and timing reports establish different
facts. Retain the test origin and the observed tool/target/clock conditions where
they matter. Keep uncertain cause or untested generality in `limitations`, or
defer the candidate when these are necessary to its conclusion.

### 3. Prepare a Useful Catalog Entry

Keep a stable identity, `kind`, applicable conditions, the decision or cause,
practical actions/invariants, exclusions and evidence scope. Use concise text
that can be retrieved without the complete historical task.

Preserve the established catalog vocabulary. Map extraction's combined fields
to the corresponding error or design fields using
[catalog review and mapping](references/review.md). Run-local attempt IDs remain
provenance; future retrieval binds guidance to the new problem's requirements.

Retain archive references for audit. Remove full task answers, original prompts,
identifying names, local machine paths, raw logs, credentials and evaluator
material from the retrievable content. Conditions required for correct reuse
remain explicit after this cleanup.

### 4. Resolve Duplicates and Conflicts

Compare kind, cause/decision, applicability, preconditions, exclusions and scope.
Add evidence to an existing compatible entry instead of creating a duplicate.
Repeated use of one archived run or a previously retrieved lesson counts as the
same evidence source when assessing independence.

Keep incompatible choices under their distinct conditions. When their applicable
conditions overlap and their advice conflicts, defer the disputed update until
evidence resolves it. Preserve previous snapshot versions when replacing obsolete
guidance so their decisions can be reproduced.

### 5. Record Review and Evaluation

| Decision | Use when |
| --- | --- |
| `rejected` | The claim is incorrect, unsupported or unsuitable for runtime retrieval |
| `deferred` | A specific missing observation, review or evaluation is needed |
| `verified` | Evidence supports the bounded claim; remaining catalog or evaluation review is incomplete |
| `promoted` | Evidence, scope, content, conflict and required evaluation checks are complete |
| `merged` | The approved claim adds compatible evidence or scope to an existing entry |

Record the reviewer, policy version, supporting evidence and reason for each
decision. Only approved `promoted` entries enter the runtime snapshot; `merged`
describes the review action on an entry whose published trust state is `promoted`.

For ordinary run-extracted candidates, apply the configured evaluation policy on
held-out tasks separate from the runs that supplied the entries. Compare no
memory, error memory, and error plus design memory under the same model and solve
settings. Track first/final pass rates, repair counts, false matches, time and
context/tool cost. Record regressions and complete the policy's required checks
before publication.

### 6. Synchronize Repository-reviewed Regression Seeds

An explicitly authorized repository maintenance flow may bootstrap bounded design
patterns and error lessons from separate source-controlled reviewed seed manifests
after the complete software regression and developer-incident audit pass. Treat
review of each manifest, its source fixtures, scope, limitations and evaluation
record as the approval boundary; the regression is a publication gate, not the
reviewer.

This path may claim only the extraction, matching and publication behavior that
its fixtures and regressions establish. It does not establish live Vivado or
model-quality improvement. Do not use it to consume run-local candidates,
incidents created by the current regression, inferred causes, or unreviewed log
text. A failing test or audit must leave the shared catalog unchanged.

For design seeds, require claim-specific applicability, necessary preconditions,
invariants, exclusions and held-out evaluation appropriate to the claimed scope.
For error seeds, require the retained failure/repair evidence and bounded hard-match
conditions. Recompute source hashes and validate every reference before syncing.
Preflight both typed manifests under the same catalog lock, then publish their
missing entries as one rollback-capable catalog transaction. Exact existing entries
make the operation idempotent; an existing ID with different content blocks the
whole publication instead of overwriting it. Store before/after snapshots and
results outside source directories. Broader claims and ordinary extracted
candidates continue through the held-out review path above.

### 7. Publish for Future Runs

Build the next catalog from the validated parent plus approved changes. Validate
entry identities, kinds, fields and references; preserve the catalog's meaningful
ordering. Compute the new version/hash and a manifest linking its parent, review
decisions, evaluation and rollback target.

The current publication process acquires one catalog-pair lock, compares the
expected parent hash, saves the parent snapshot, prevalidates the update, replaces
each affected typed catalog file atomically, validates the combined snapshot and
then atomically replaces the current-snapshot pointer. A two-catalog seed update
is rollback-capable but is not one filesystem-atomic replacement across both
catalog files. On failure it attempts to restore every changed catalog and the
pointer; an incomplete rollback is reported as an error. Active runs continue
with their previously captured snapshot.

| Status | Meaning |
| --- | --- |
| `published` | The catalog, manifest and future-snapshot pointer are durable and consistent |
| `no_change` | Typed seed synchronization found every reviewed entry already present |
| `blocked` | The CLI rejected input or publication and returned a small error object; it is not a full review result |
| `publication_failed` | Target vocabulary only; the current CLI raises/returns `blocked` after rollback instead of retaining this full record |

Report the new snapshot as available to future runs only. The existing active
solve's output and knowledge view remain those recorded in its archive.
