---
name: rtl-experience-extraction
description: Extract only the current implementation's recognized design-pattern or focused-repair candidates from a verified selected attempt, then retain them as untrusted run-local experience.
---

# RTL Experience Extraction

Audience: the competition RTL agent after candidate publication. This optional
host stage never changes the selected RTL.

## Entry Conditions

The route enters extraction for any `published` selection when hard-deadline time
remains. The extractor itself returns no candidates unless:

- a selected attempt exists and its number is valid;
- the runtime selected it through a passed configured verification plan
  (`selected_verified = true`); and
- the required attempt and observation evidence described below is present.

Consequently, an unverified publication can invoke this stage but yields an
empty candidate list. `published_empty` skips the Skill entirely. Exhausted hard
deadline records `skipped` without calling the extractor.

## Current Design-Pattern Extraction

The selected source SHA-256 must match the archived selected attempt. Its
verification observation must be `passed`, have an archive reference and contain
at least one established stage.

The host then combines deterministic problem features with simple source regular
expressions and emits at most two recognized patterns, in this fixed check order:

1. vector bitwise operators separated from scalar logical operators;
2. explicit vector concatenation;
3. a clocked counter update;
4. stateless combinational dataflow;
5. single-event clocked state.

This is not general RTL design mining. It does not infer arbitrary algorithms,
interfaces, performance improvements or requirement coverage. If simulation was
not established, the candidate explicitly says functional behavior was not
established. Recorded problem assumptions are also carried as a limitation.

## Current Error-Lesson Extraction

At most one error lesson is considered, and only when the selected attempt is a
repair with a valid immediate parent. The parent must have a retained
candidate-owned actionable failure supported by:

- a failed Vivado observation with at least one diagnostic code or stable phrase;
  or
- a failed static gate whose code or recognized sanitized summary identifies a
  missing top, explicit-interface mismatch or forbidden external dependency.

The selected child must have a fresh passed verification observation with a
nonempty established scope and archive reference. Its retained diff must be
complete, contain one to twenty changed `+`/`-` lines, and not be truncated.

These gates support only the bounded claim that a focused RTL change followed a
recognized failure and preceded a fresh plan pass. They do not prove sole
causality. Static-summary candidates retain a curator-warning limitation.

## Candidate Shape and Retention

Every emitted item has:

- a stable `exp_` plus 16-hex ID derived from retained source identities and the
  recognized lesson/pattern;
- `kind = design_pattern | error_lesson`;
- `trust_state = candidate`;
- text lists for applicability, preconditions, actions/invariants,
  counterindications, limitations and retrieved memory IDs;
- nonempty source hashes, attempt IDs, observation references and verification
  scope.

The host validates those fields and writes `experience/candidates.json`. Its
`content_hash` covers only the `candidates` array serialized with sorted keys and
compact separators.

Current dispositions are:

- `extracted` when one or more validated candidates exist;
- `empty` when extraction ran but none met these exact recognizers;
- `skipped` when routing or remaining hard-deadline budget omitted extraction;
- `failed` when extraction raised, while preserving the already published RTL.

After the solve, `agent.main` invokes the separate review-catalog collector from
its cleanup path. That collector independently validates the run-local collection
and evidence references, deduplicates by content and updates the configured flat
review catalog. It does not promote entries or make them available to solving.

See the [ExperienceCandidates handoff](references/handoff.md) and
[evidence guidance](references/evidence.md). Their broader review questions are
for human curation and future extractors, not claims that this host implements
general semantic extraction.
