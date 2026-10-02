# Evidence for Reusable RTL Experience

Use this reference to decide what a completed run supports and how to fill the
existing candidate fields. The original archive remains the source of detail.

## Identify the Claim

A repair claim explains the cause, the source change that addresses it, and the
conditions under which the change is appropriate. Compare the parent and child
against the same interface, requirements and verification plan. Check whether a
changed test, configuration or dependency also explains the result.

A design claim explains why a structure implements particular requirements and
which behavior it must preserve. Separate the decision from incidental names and
formatting. For timing-sensitive behavior, retain the edge, latency, control
priority and old-state/new-state relationship relevant to the decision.

Keep the result as a run observation when the cause or reusable choice remains
unclear. An extraction budget is a maximum, not a quota of lessons to produce.

## Read Verification at the Right Scope

| Retained evidence | Supported statement |
| --- | --- |
| Static source and interface checks | The checked source form and public interface satisfy those checks |
| DUT compilation or elaboration | The tool accepted the source or elaborated the selected hierarchy under the recorded settings |
| Completed simulation with recorded comparisons | The observed cases met the test's expectations; retain test origin and coverage |
| Synthesis report | The recorded RTL was synthesizable under the specified tool and target settings |
| Resource report | The observed implementation used the reported resources at that stage |
| Timing report with complete constraints | The reported paths met or missed the stated timing constraints at that implementation stage |

Keep model-generated test results identified as model-origin evidence. Independent
functional evidence establishes only the behavior and domain it actually checked.
Use the observation's `scope.established` and `scope.not_established` when writing
`evidence.verification_scope` and `limitations`.

For a comparative claim, retain both implementations and reports. Match behavior,
legal parameter values, latency, throughput, part, tool version, constraints and
implementation stage. Record a material difference as a limitation on the
comparison. A shorter source file by itself establishes source size only.

## Preserve Useful Conditions

Describe the circuit conditions that determine applicability:

- interface and legal parameter domain;
- reset type, polarity and precedence;
- accepted transfers, enable conditions and state updates;
- signedness, expression width and overflow behavior;
- combinational, registered or latched output behavior;
- clock domains and required cycle relationships.

Include only conditions relevant to the claim. Use the actual run's Vivado
version, part and constraints for tool-specific or physical observations. The
current project's configured defaults are not evidence that a lesson works on
every part, clock or language feature.

Use semantic roles for names. Keep a necessary parameter relation or tested
range explicit. A claim that held at one width or depth stays scoped to that
observation until more evidence supports a wider range.

## Populate the Existing Schema

The two kinds share one candidate schema. Fill it without adding a competing
format:

| Field | Error lesson | Design pattern |
| --- | --- | --- |
| `claim` | Cause, relevant diagnostic and corrective decision | Decision, reason and supported behavior or benefit |
| `applicability` | Failing stage, diagnostic context and relevant design features | Features and behavior that motivate the decision |
| `preconditions` | Conditions under which the cause and fix apply | Conditions necessary for the structure to preserve behavior |
| `invariants_or_actions` | Ordered actions and requirements to preserve | Behavior the implementation must maintain |
| `counterindications_or_avoid_when` | Similar symptoms with a different cause or unsafe fix | Conditions requiring a different structure |
| `limitations` | Unconfirmed cause details or untested scope | Tradeoffs, alternatives and untested scope |
| `evidence` | Failed and corrected source identities plus their observations | Source identity and observations supporting the design claim |

`attempt_ids` and `observation_refs` are internal archive references. Keep those
identities in the evidence envelope even when the reusable wording removes the
original task name. Include result, test and constraint identities through the
referenced evidence manifests rather than copying their contents into the claim.

Record relevant retrieved memory IDs. A repair that follows an existing lesson
can contribute another application and its evidence; it is not an independent
rediscovery of the same rule.

## Hand Off for Review

An entry with `trust_state = candidate` is a review input. The curator checks
causality, scope and compatibility before building a retrievable entry. Preserve
the claim's limits in the text so later review can accept, narrow or defer it
without reconstructing the full solve transcript.
