# Catalog Review and Mapping

Use this reference when turning a reviewed extraction candidate into an entry
consumed by design or error retrieval. Preserve the current entry vocabulary and
the shared [experience policy](../../../docs/runtime-experience-policy.md).

## Map Fields by Kind

The extraction schema combines fields used by both experience kinds. Review
separates those fields into the existing retrieval vocabulary:

| Candidate content | `error_lesson` catalog field | `design_pattern` catalog field |
| --- | --- | --- |
| Reviewed identity | Stable catalog `id` | Stable catalog `id` |
| Kind | `kind = error_lesson` | `kind = design_pattern` |
| Approved trust state | `trust_state = promoted` | `trust_state = promoted` |
| Cause/decision in `claim` | `cause` | `design_decision` and `rationale` |
| Stable diagnostic in evidence | `diagnostic_codes` and `stable_phrases` | Applicable `features` from requirements |
| Failed observation producer, stage and RTL facts | `match_conditions` | Not applicable |
| `applicability` | `applicability` | `applicability` |
| `preconditions` | Retain relevant conditions with applicability | `preconditions` |
| `invariants_or_actions` | `actions` | `invariants` |
| `counterindications_or_avoid_when` | `counterindications` | `avoid_when` |
| Tradeoffs and alternatives in the claim/limits | Relevant `limitations` | `tradeoffs` and `alternatives` |
| Evidence scope and limits | `verification_scope`, `limitations` | `verification_scope`, `limitations` |

This table describes meaning and existing field names; it is not a second JSON
schema or an instruction to copy a candidate into a catalog unchanged. Preserve
the source hashes and review/evaluation references through the catalog's retained
provenance. Supply exact diagnostic codes from observations and concrete feature
terms from the problem, rather than reconstructing them from a vague summary.

Catalog IDs must be unique across design and error sources. A run-local
`candidate_id` identifies an extraction record; a catalog `id` identifies the
reviewed lesson through future use and review.

## Write Conditions Retrieval Can Use

Keep the same feature vocabulary used in `ProblemDefinition.retrieval_features`.
Record necessary behavior in the guidance as well as in matching fields. A broad
feature such as `counter` or `sequential` does not establish reset semantics,
rollover behavior or latency.

The current design matcher requires its `preconditions` strings to occur in the
feature set. The error matcher requires normalized `stages`, `tools`, `languages`
and `rtl_constructs` arrays in `match_conditions`; `tool_versions` must also be
present and uses an empty array to state version portability. Populate these
fields only from retained observations and source facts. These implementations
do not evaluate arbitrary English conditions. When a lesson needs conditions the
matcher cannot yet check, keep it out of the runtime-visible catalog until the
retrieval contract can enforce those conditions. Preserve the needed condition
rather than deleting it to obtain a match.

Use historical requirement IDs as provenance. Retrieval must bind an applicable
lesson to the current problem's requirement IDs before generation or repair uses
it. A stored `R1` from another task is not a link to the new task's `R1`.

Keep guidance useful within the retrieval budget: decision/cause, conditions,
actions or invariants, and important limits come first. Full source, original task
text, transcripts and implementation logs remain in the evidence archive.

## Review Duplicates and Scope Extensions

Compare entries by their cause or design decision and applicable conditions,
not by text similarity alone. Additional evidence with the same conditions can
strengthen an entry. A wider supported domain can extend it after review. Keep
conflicting advice separate until its conditions distinguish when each applies.

Check source hashes and retrieved memory IDs when counting evidence. Repeated
reports of one run, reruns of the same inputs and summaries of a previously
retrieved entry may be useful observations but are not independent task coverage.

A merge records both the run-local candidate ID and affected catalog IDs. It
preserves prior provenance and scope restrictions. The publication decision
`merged` leaves the resulting runtime entry at `trust_state = promoted`.

## Review the Published Collection

Evaluate the collection as retrieved by the actual matcher: valid entries can
still make an unsuitable pair, displace a more relevant entry or consume too much
context. Compare the configured no-memory, error-only and combined conditions
using the same model, prompts, attempts, verification plan and budgets.

Keep source runs separate from held-out evaluation tasks. Record false matches,
first/final pass rates, repair attempts and time/context/tool cost alongside the
evaluation reference. Any evidence from model fine-tuning should be identified
when defining the held-out set.

Current error retrieval hard-filters its structured conditions and ranks exact
diagnostic codes before stable phrases, using condition specificity and stable ID
as deterministic tie breakers. Catalog order must not affect which error lesson
the solver receives. Design retrieval has its own documented feature ranking.

For a catalog split across files, publication must make the approved version
available as a coherent set. Initialization must not observe one new source and
one old source. The publication implementation owns that boundary and retains
the parent version for rollback.
