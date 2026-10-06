---
name: rtl-design-memory-retrieval
description: Before initial RTL generation, select approved design experiences that fit the current ProblemDefinition. Return DesignGuidance with useful decisions, their conditions and the current requirements they address.
---

# RTL Design Memory Retrieval

Audience: the competition RTL agent after problem decomposition and before the
first candidate-generation stage.

Select a small set of applicable design experiences that helps produce a correct
first RTL candidate. Return concise DesignGuidance tied to the current problem's
requirements. The original interface and behavior remain the basis for generation.

## Inputs

Use the ready SolveState, a ProblemDefinition with status `ready` or
`ready_with_assumptions`, the frozen promoted experience snapshot, and configured
item, context and time limits. A snapshot is the fixed copy of the experience
catalog used for this solve. The design catalog is
[experiences/lessons.json](experiences/lessons.json); retrieval uses its captured
snapshot rather than rereading files during a solve.

## Retrieval Procedure

### 1. Establish the Available Experience

Confirm the snapshot identity and hash against SolveState. Consider entries of
kind `design_pattern` with trust state `promoted`, retained evidence and valid
source identity. Here, `promoted` means the entry has passed the project's review
for shared use. Read entries as they are; this step selects experience rather
than editing or approving it.

A valid empty catalog returns `empty` immediately. The first candidate can be
written from the problem without experience. Snapshot failures return
`unavailable`; deliberate omission under coordinator policy returns `skipped`.

### 2. Describe the Current Need

Build the query from requirement IDs, retrieval features, interface behavior,
control priorities, numeric behavior, timing and relevant boundaries. Describe
what a pattern would help implement, rather than matching module names or task
IDs. Use only the requirements affected by that decision.

For example, separate counter wrap from saturation, combinational state equations
from registered state, and signed arithmetic from unsigned magnitude operations.
Check whether the task establishes each condition the experience needs. If a
condition depends on a recorded assumption, keep that assumption visible and
use it only as stated. For examples, see [matching](references/matching.md).

### 3. Check Whether the Experience Fits

For every candidate entry:

- find the current requirement that supports each required condition;
- check `avoid_when`, limitations and interactions with other required behavior;
- preserve interface, reset, control priority, latency and supported input domain;
- check that the relationships the pattern must preserve fit this task and its evidence;
- check any language, tool, primitive, device or clock restrictions against the
  run's declared capabilities.

For each required condition, decide whether the task confirms it, contradicts it,
or leaves it unknown. Select an entry only when all required conditions are met.
Check that the task's widths and allowed parameter values fall within the range
supported by the experience.

The host enforces normalized feature tokens in preconditions. Each required token
also needs affirmative evidence in current requirement text; feature labels alone
and empty requirement bindings are insufficient. Decomposition and binding use the
same bounded patterns and negation context, including obvious wrapped clauses.
Natural-language avoid_when text is retained for model review; literal matching
does not establish that every paraphrased exclusion has been checked.

The current packing entry requires a combinational classification. Sequential,
mixed and ambiguous tasks do not receive that entry: the current matcher does not
establish a separate combinational output's applicability inside a mixed design.

A broad feature such as `counter` is a search hint, not sufficient applicability
proof. Empty preconditions do not make unrelated advice relevant. There must be
at least one concrete requirement that the design decision helps address.

Match portable behavioral patterns by their semantic conditions. For a
primitive-specific or timing-dependent pattern, also require the relevant target
and tool context. Keep measured resource/timing claims within their recorded
scope. Use the configured SystemVerilog capabilities; experience from a
Verilog-2005-only project does not restrict the task's language or public ports.

### 4. Select Useful, Compatible Decisions

Prefer patterns that match the required behavior, address control interactions
or boundary cases, and have evidence for that use. Similar wording can help find
entries, but the behavior checks decide whether they fit. State the decision the
entry adds beyond the prompt and the guidance already selected. Omit entries
that merely repeat requirements or offer generic advice such as "write correct RTL".

Combine entries giving the same advice under the same conditions into one item,
retaining supporting memory IDs. Keep distinct complementary decisions only when
each adds useful information. Check their combined effect: individually suitable
patterns must still preserve the task's timing, priority and interface together.

Keep valid implementation alternatives clearly identified as alternatives, not
simultaneous obligations. If requirements cannot resolve incompatible advice,
omit that advice and continue with the remaining applicable set. Use stable
memory-ID order to break otherwise equivalent ties for reproducible selection.
When several patterns address the same need, prefer one well-supported decision;
include an alternative only when its tradeoff matters for the current task.

### 5. Fit the Generation Budget

Keep the number of entries, output length and retrieval time within the given
limits. Keep each decision's conditions, required relationships and limitations;
remove background first, then omit a lower-value item if needed. Return fewer
items, including zero, when they cover the useful decisions. At the deadline,
return only validated items. Use the supplied snapshot without another model
call or external search.

### 6. Write Guidance for This Task

Bind each selected decision to requirement IDs from this ProblemDefinition.
Historical requirement IDs belong to their original tasks and cannot be copied
as current references. Assign guidance IDs `DG1`, `DG2`, and so on in result order.

Return the reusable decision, why it applies, matched features, conditions,
invariants, tradeoffs, alternatives and evidence scope using the existing fields.
Use this task's width, reset value and period within the experience's supported
range. Retain the source memory's limitations even
when the current task uses different signal names.

Expose only the content needed to use the decision. Complete prior solutions,
raw logs and unrelated catalog metadata are outside DesignGuidance. A short
idiom is useful only when its promoted scope supports the present use. See
[guidance construction](references/guidance.md) for field mapping and compression.

### 7. Review the Result

Confirm that every returned memory belongs to the frozen snapshot, every
requirement ID resolves, and all selected decisions are mutually compatible.
Record query features, ambiguity IDs, limits, selection reasons and rejection
counts. Preserve ProblemDefinition and snapshot contents.

## DesignGuidance Handoff

```json
{
  "schema_version": 1,
  "status": "matched | empty | skipped | unavailable",
  "snapshot": {
    "snapshot_id": "same_id_as_SolveState",
    "catalog_hash": "sha256:..."
  },
  "query": {
    "features": [],
    "requirement_ids": [],
    "ambiguity_ids": []
  },
  "limits": {
    "max_items": 0,
    "max_context": {
      "value": 0,
      "unit": "tokens | characters"
    },
    "max_duration": {
      "value": 0,
      "unit": "SolveState_clock_unit"
    }
  },
  "guidance": [
    {
      "guidance_id": "DG1",
      "memory_ids": ["promoted-pattern-id"],
      "applies_to_requirement_ids": ["R1"],
      "matched_features": [],
      "applicability": [],
      "preconditions": [],
      "design_decision": "reusable implementation-neutral decision",
      "rationale": "why it addresses the matched requirements",
      "invariants": [],
      "alternatives": [],
      "tradeoffs": [],
      "avoid_when": [],
      "limitations": [],
      "verification_scope": [],
      "selection_basis": []
    }
  ],
  "rejection_summary": {
    "wrong_kind_or_trust": 0,
    "precondition_mismatch": 0,
    "excluded_or_conflicting": 0,
    "outside_budget": 0
  },
  "failure": null
}
```

Use the existing schema and enum values. `matched` requires at least one fully
eligible item. `empty` means a valid empty snapshot or no applicable result;
`skipped` means intentional omission; `unavailable` means retrieval could not
establish a valid result. The latter three statuses have an empty guidance array.

## Completion

Return bounded, traceable guidance whose conditions match the current task.
`matched` and `empty` can proceed to candidate generation. For `skipped` or
`unavailable`, follow the existing coordinator policy for proceeding without
experience. Generation receives the original inputs, unchanged ProblemDefinition
and this DesignGuidance.
