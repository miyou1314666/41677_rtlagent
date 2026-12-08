# Matching Design Experience

Use the current ProblemDefinition to establish applicability. This table gives
selection questions, not experience entries or default RTL implementations.
It is curator/model review guidance: the current host matcher enforces only the
feature, lexical requirement-binding and literal exclusion rules in the parent
`SKILL.md`; it does not answer all semantic questions in this table.

| Required behavior | Conditions to compare with a pattern |
| --- | --- |
| Counter | Legal range, wrap/saturation/reload, accepted increment, reset/load priority and flag timing |
| Decimal cascade | Digit encoding, carry conditions, visible enables and simultaneous digit updates |
| Arithmetic | Operand representation, full versus truncated result, signed overflow versus carry, latency |
| Population count | Numeric count versus reduction, result range and combinational versus clocked interface |
| State logic | External versus internal state, visible encoding, simultaneous active bits, output observation time |
| Sequence detector | Input acceptance, overlapping matches, detection event and restart behavior |
| Serial framing | Payload order/length, marker interpretation, completion validity and recovery |
| Memory or FIFO | Read latency, collisions, full/empty acceptance, initialization and parameter domain |
| Pipeline | Specified latency, throughput, stalls, reset and data/control alignment |
| Feedback shift | Direction, topology, tap numbering and seed |

## Fit and Non-Fit Examples

- A terminal-count pattern can help a wrapping counter when the range and event
  timing match. The word counter alone does not make it suitable for saturation.
- A registered FSM template does not fit a task requesting only combinational
  equations with current state supplied as an input.
- A complete-assignment pattern applies to combinational outputs. Its latch
  avoidance rationale does not apply to explicitly requested transparent storage.
- A latency-alignment pattern can help preserve an already required pipeline.
  It does not authorize adding a cycle to an immediate combinational result.
- An asynchronous-read memory requirement does not match an experience whose
  invariant requires registered reads, even if both infer the same RAM family.
- A sync-reset idiom cannot settle an unspecified reset or replace a required
  async reset. Extract only a separately applicable decision if the experience
  explicitly supports that use; otherwise omit the item.

## Tool and Target Conditions

General reasoning about priority, ranges or signed values can be portable when
the pattern declares that scope. Primitive inference and measured implementation
quality are more specific. Check required primitives, target family, synthesis
version and timing context only when the experience depends on them.

Use the run's actual configuration, not repository-example defaults. A timing
result measured for a different device, width or clock period is contextual
evidence, not a prediction for this task. Missing evidence for a claimed speed
or area benefit cannot be replaced by source popularity or short RTL.

## Selection Cases

Assume each example entry has already passed the existing promotion checks.
These cases exercise selection, not the correctness of a stored implementation.

| Current task | Available advice | Result and reason |
| --- | --- | --- |
| Enabled wrapping counter | Compare against the stated terminal value before an accepted increment | Select when reset, priority and flag timing also fit |
| Saturating counter | Wrap to zero at the terminal value | Exclude: the required terminal behavior differs |
| Combinational arithmetic | Add an output register to shorten the path | Exclude: the register changes required latency |
| Required asynchronous reset | A pattern that only supports synchronous reset | Exclude: reset behavior differs |
| Parameter allows depths 1 through 12 | Pointer wrap based only on binary overflow | Exclude: the full allowed depth range is unsupported |
| One requirement already covered by selected advice | A second entry gives the same decision under the same conditions | Merge supporting IDs if evidence and limitations agree |
| Only a simple direct connection is needed | General advice to use clear RTL names | Return no item: it adds no useful design decision |
| Pattern requires a fixed read latency that the task leaves unresolved | Advice depends on that latency | Omit the item; generation still uses the original task and recorded ambiguity |

For competing valid approaches, choose the one best supported for the current
requirements. Keep both only when describing the choice helps generation; do
not combine their incompatible implementation steps.

## Interpret Features in Context

For each hard condition, distinguish three outcomes:

| Outcome | Example | Selection effect |
| --- | --- | --- |
| Supported | Task and pattern both require synchronous active-high reset | Continue checking the remaining conditions |
| Contradicted | Pattern requires registered output; task requires combinational output | Exclude this pattern |
| Unknown | Pattern requires power-of-two depth; the legal depth domain is unspecified | The hard condition is not satisfied |

Check parameter domains, not just current defaults. A pattern valid for depth
eight does not establish support for all legal depths. Conversely, a portable
pattern need not use the same signal names or constants as its recorded example.
Judge that portability from its declared scope and evidence.

Treat retrieval features as summaries of requirements. A feature must be
supported by current evidence, including relevant negation: "avoid latches"
does not establish a latch requirement, and "no pipeline" does not satisfy a
pipeline prerequisite. Compare the complete condition rather than substrings.

Use the existing feature vocabulary for machine-facing queries. Retain details
such as reset polarity or a valid window in requirement-backed matching rather
than inventing feature names that the catalog and consumer do not understand.
