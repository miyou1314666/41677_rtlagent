---
name: rtl-design-memory-retrieval
description: Select promoted design patterns with the current deterministic feature, precondition, exclusion, requirement-binding, ranking, merge, and character-budget rules.
---

# RTL Design Memory Retrieval

Audience: the competition RTL agent after a nonblocked ProblemDefinition and
before initial candidate generation. The host executes this stage without a
model or external search.

## Inputs

Use the `ProblemDefinition`, the catalog contents frozen at initialization, its
snapshot metadata, and the configured maximum item/character limits. Catalog
validation and snapshot freezing occur before this function; retrieval does not
reread or modify catalog files.

Only entries with `kind = design_pattern` and `trust_state = promoted` are
eligible. Any other entry increments `wrong_kind_or_trust`.

## Current Matching Rules

The query feature set is the normalized
`ProblemDefinition.retrieval_features`. Current matching is deterministic and
feature-based:

1. every normalized lesson `preconditions` token must be present in the problem
   feature set;
2. at least one normalized lesson `features` token must intersect that set;
3. no normalized `avoid_when` item may equal a problem feature or appear as a
   literal lowercase substring in the joined requirement text;
4. each matched feature, and each required precondition, must bind to at least
   one current requirement through the same bounded lexical/negation patterns
   used by decomposition.

For feature names outside the built-in vocabulary, binding falls back to literal
token, space-separated and hyphen-separated spellings. Empty requirement binding
rejects the lesson.

These rules do not understand arbitrary semantic equivalence, numeric widths,
parameter domains, reset priority, local output timing, target devices or clock
constraints. Natural-language `avoid_when` handling is literal. A selected entry
therefore remains subordinate to the original problem and its retained
limitations.

## Ranking, Merge, and Budget

Eligible entries are sorted by:

1. descending number of matched features;
2. descending number of bound current requirement IDs;
3. ascending stable lesson ID.

Entries merge only when normalized design decision, preconditions,
applicability and `avoid_when` are equal. The merge retains unique memory IDs,
requirement bindings, matched features, invariants, alternatives, tradeoffs,
limitations, verification scope and selection basis. Result guidance IDs are
assigned `DG1`, `DG2`, and so on after merge.

The host then takes the longest prefix that fits both `max_items` (normally two)
and the configured serialized character budget. Omitted merged entries increment
`outside_budget`.

## DesignGuidance Result

Each selected item copies the catalog's design decision, rationale,
applicability, preconditions, invariants, alternatives, tradeoffs, exclusions,
limitations and verification scope. It adds current requirement IDs, matched
features, memory IDs and a selection basis stating promoted trust, satisfied
preconditions and matched features.

The current function returns only:

- `matched` when the budgeted prefix is nonempty;
- `empty` when no item survives matching/merge/budget.

`skipped` is represented by bypassing retrieval when Skills are disabled, not by
this function. An unreadable or malformed catalog normally blocks initialization
rather than producing `DesignGuidance.status = unavailable`.

The result records snapshot metadata, query features, every current requirement
and ambiguity ID, item/character limits and rejection counts for
`wrong_kind_or_trust`, `precondition_mismatch`, `excluded_or_conflicting` and
`outside_budget`. It does not record a retrieval duration limit.

`matched` and `empty` both route to candidate generation. The model receives a
compact projection of selected items; the complete DesignGuidance remains in the
run archive. The references in this Skill explain catalog authoring and review,
but do not add semantic matching beyond the rules above.
