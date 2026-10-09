---
name: rtl-error-memory-retrieval
description: Match promoted error lessons to the current candidate-owned observation using exact structured stage, producer, language, RTL-construct, version, and diagnostic rules.
---

# RTL Error Memory Retrieval

Audience: the competition RTL agent after a static or Vivado observation and
before a permitted repair. The host executes this stage without a model or web
search; candidate repair consumes its compact output.

## Inputs and Query

Use the current observation, `ProblemDefinition`, frozen catalog/snapshot and
item/character limits. The runtime later attaches the observation archive
reference to the returned record.

The host derives:

- the first reported failed verification stage, or `static` when gate records
  exist, otherwise `unknown`;
- diagnostic codes from failed stages/gates;
- a diagnostic summary from structured verification evidence or joined failed
  static summaries;
- normalized producer tool, version and language;
- conservatively recognized RTL constructs from the observation;
- all problem retrieval features and requirement IDs.

If the observation is not candidate-owned and actionable, retrieval returns
`skipped` with no guidance. Normal solver routing already prevents that call in
most cases.

## Current Hard Filters

Only `kind = error_lesson`, `trust_state = promoted` entries are considered.
Every surviving entry must satisfy all of these exact checks:

1. current stage is in `match_conditions.stages`;
2. current producer tool is in `match_conditions.tools`;
3. current language is in `match_conditions.languages`;
4. every required `rtl_constructs` token is present in the observation;
5. when `tool_versions` is nonempty, the current version is an exact member;
6. at least one lesson diagnostic code exactly matches case-insensitively, or a
   lesson stable phrase of at least eight characters occurs as a lowercase
   substring of the current diagnostic;
7. no counterindication equals a problem feature or occurs literally in the
   diagnostic text.

Unknown producer/version/language/construct values satisfy only conditions that
explicitly allow those literal values. An empty `tool_versions` list means the
matcher imposes no version filter.

The matcher does not independently compare widths, reset semantics, latency,
parameter ranges, device or clock settings. Such limits must remain in the
lesson text for repair/model review, but they are not enforced by the current
retrieval gate.

## Ranking, Merge, and Budget

Eligible lessons are sorted by:

1. exact diagnostic-code match before phrase-only match;
2. descending specificity, measured as required construct count plus a nonempty
   version requirement;
3. descending longest matched stable-phrase length;
4. ascending stable lesson ID.

Lessons merge only when supported cause, ordered corrective actions,
applicability, counterindications and normalized match conditions agree. The
merge retains memory IDs, match basis, diagnostic-owned affected requirement
IDs, limitations and verification scope. Result guidance IDs are `EG1`, `EG2`,
and so on.

The host selects the longest merged prefix within `max_items` (normally two) and
the configured serialized character budget. Omitted items increment
`outside_budget`.

## ErrorGuidance Result

Selected guidance copies the catalog's cause, actions, applicability,
counterindications, limitations and verification scope. `match_basis` records
the actual matching diagnostic, stage, tool, language, optional version and
required constructs.

`applies_to_requirement_ids` contains only diagnostic requirement IDs that exist
in the current ProblemDefinition, including every ID when the current diagnostic
explicitly affects every requirement. When the diagnostic supplies no valid
mapping, keep the list empty and set `preservation_scope` to
`Preserve all other requirements.`; never manufacture a full requirement list
for an unknown mapping. Prompt rendering may suppress whole-document line labels
without deleting the structured affected-requirement mapping.

The function returns:

- `matched` when at least one budgeted item remains;
- `empty` when an actionable observation yields no selected lesson;
- `skipped` for a noncandidate or nonactionable observation.

It does not emit `unavailable`; catalog failure is handled at initialization.
The rejection summary counts each hard-filter category plus exclusions and
budget omissions. `matched` and `empty` route to repair. When Skills are disabled,
the runtime bypasses this stage and repairs directly from the current observation.
