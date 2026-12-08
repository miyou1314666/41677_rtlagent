# Constructing DesignGuidance

Each item communicates one useful implementation decision with its conditions.
Use the existing fields; the original problem remains available to generation.
The current host copies these fields from matched promoted entries and applies
the deterministic merge/budget rules in the parent `SKILL.md`; this reference
does not imply a separate semantic rewrite pass.

| Field | Content |
| --- | --- |
| `guidance_id` | Identifier assigned within this result |
| `memory_ids` | Stable IDs of the actual supporting promoted entries |
| `applies_to_requirement_ids` | IDs resolved against the current ProblemDefinition |
| `matched_features` | Current features that contributed to the match |
| `applicability`, `preconditions` | The conditions under which the decision applies |
| `design_decision`, `rationale` | What to preserve or organize and why it addresses this task |
| `invariants` | Relationships the implementation must preserve while using the pattern |
| `alternatives`, `tradeoffs` | Compatible options and their relevant consequences |
| `avoid_when`, `limitations` | Exclusions that remain important when applying the decision |
| `verification_scope` | What the retained evidence actually established |
| `selection_basis` | Concise connection between current requirements and entry conditions |

## Conditions: Which Field to Use

| Field | Question it answers | Example for a counter pattern |
| --- | --- | --- |
| `applicability` | What kind of problem does this help solve? | Enabled counters with an explicit wrap limit |
| `preconditions` | What must be true to use it? | The required counter wraps rather than saturates |
| `invariants` | What must remain true in the implementation? | Hold when disabled; wrap only on an accepted update |
| `avoid_when` | Which task requirement rules it out? | Saturation at the terminal value |
| `limitations` | What does this experience leave unaddressed? | Does not establish crossing between clock domains |

These are field examples, not a new catalog entry. Use each field for its own
purpose rather than repeating the same sentence across all five fields.

## Binding and Compression Examples

Suppose a promoted entry describes preserving reset priority while holding a
register when disabled. If this task calls those obligations R4 and R7, refer to
R4 and R7, regardless of the entry's historical labels. Explain which current
condition establishes the priority and the hold case. This example illustrates
binding only; it does not supply a promoted entry or a verified implementation.

Combine supporting IDs only when their decisions and applicability agree. Keep
each source's relevant limitations; merging must not broaden the verified scope.
When two patterns address different parts of one requirement, describe their
distinct contribution rather than repeating the entire requirement twice.

Remove repeated background, long example traces and source prose. Keep the
decision and the conditions necessary to use it correctly. Count the serialized
result in the configured unit; a character limit is not a token limit. Do not
replace unknown limits with invented numbers in the handoff.

## Final Consistency Check

Before keeping an item, answer: what concrete decision would generation gain
from this guidance? Repeating "reset has priority" adds little when the prompt
already states it. An applicable promoted decision explaining how to preserve
that priority across interacting updates can add value. Keep that decision and
its conditions rather than a second copy of the specification.

Treat correctness, resource use and timing as separate benefits. A successful
functional result supports only its tested scope; area or timing improvements
require their own retained measurements and applicable target configuration.
Describe the supported benefit in existing rationale, tradeoffs and evidence
fields rather than adding a score or predicting a speedup.

Every selected ID is in the captured snapshot, every referenced requirement is
in the current task, and each invariant is compatible with that task. Claims
about measured behavior remain tied to their evidence scope. The result has
at least one item only when status is `matched`; other statuses return no items.
An empty result lets generation work directly from the task's requirements.
