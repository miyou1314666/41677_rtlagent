# Candidate Guidance

Audience: maintainers of the candidate-generation instructions. The runtime
loads `SKILL.md`, not this reference. This file introduces no new handoff fields,
retrieval stage, tool call or source dependency.

## Responsibilities

The model-facing checklist uses concise rules for constructs present in the task.
It asks for one focused review of the chosen implementation instead of a separate
example trace for every requirement and unrelated circuit family. This preserves
the required behavior and host verification gates; it does not limit correction
of a discovered inconsistency. Event qualification, retry accounting, sequence
prefixes and transformed operands remain explicit because archived failures
showed that generic instructions alone can miss them. Shorter instructions are
not evidence of faster inference or equal correctness; those require model runs.

The model writes a complete DUT and its helpers in one Verilog code fence, saved
by the host as a single `candidate.sv`. The host's call, identity and archive
responsibilities are described in the [handoff reference](handoff.md).
Verification and repair follow in their own stages.

Apply supplied guidance where its preconditions match the original problem and
its decision preserves behavior, reset, latency and parameter range. An empty
result permits generation directly from the task; unavailable retrieval follows
the coordinator's existing fallback decision.

## Experience Routing

The [design retrieval stage](../../rtl-design-memory-retrieval/SKILL.md) selects
promoted design patterns from the frozen experience snapshot before generation.
The [error retrieval stage](../../rtl-error-memory-retrieval/SKILL.md) selects
promoted error lessons after an actionable failure for the repair stage.
Neither stage loads an entire experience file into the model context. Candidate
generation consumes only the supplied bounded DesignGuidance; it does not scan
directories, retrieve error lessons or promote general advice into experience.

## Evidence and Output

Read all supplied truth-table rows and timing observations. Separate pre-edge
values, post-edge updates and intervals where outputs must hold. Examples do
not restrict the input domain unless the task says so. Record material ambiguity
through the existing upstream requirements path; a familiar circuit is not
evidence for an unstated reset, priority or latency.

Generation uses the supplied problem, interface and evidence. Development
evaluation compares behavior with the separate evaluation materials. Package
the DUT and all helpers in the same self-contained source for the current flow.

## Turning Requirements into RTL

Use these cases to review the generation instructions. They describe decisions,
not complete answers to benchmark tasks.

| Required behavior | Implementation decision | Source review |
| --- | --- | --- |
| Several combinational steps depend on the previous step's result | Use distinct stage nets or ordered blocking updates in one combinational process | Continuous assigns execute concurrently; check overlapping written bits, intermediate widths and intended resolved-net behavior |
| A priority encoder or arbiter selects one active input | Use a mutually exclusive descending/rotated search and encode the selected result in the required representation | Trace multiple simultaneous requests; a later low-priority test must not overwrite the winner, and a one-hot output must not receive a binary index |
| Capture a count and advance it at the same edge | Derive both updates from the specified sampled value | Check whether the captured result is the old or advanced count |
| A registered result must reflect a calculation on the current edge | Assign the result directly from sampled state/input, or calculate next state combinationally with blocking assignments | `next_x <= expression; x <= next_x;` in one clocked edge consumes the old `next_x` and adds a cycle |
| Reset overrides load, which overrides enable | Express that priority in the updates to each affected register | Trace all three active together and reset while disabled |
| A pulse follows an accepted terminal update | Derive it from the sampled pre-update value at the exact boundary, not from every update; for a 1-to-0 down-count pulse use the old `count == 1` predicate | Check old counts 2, 1 and 0, then the following held-zero edge |
| Several input state bits can be active | Combine all specified contributions | Check overlapping active bits rather than only individual states |
| Count ranges from zero through N | Represent N as well as zero | Check the width at N=1 and at powers of two |
| Pointer covers N entries | Wrap at the required terminal index | Check depth one and non-power-of-two depths |
| Signed data is carried by an unsigned port | Preserve the port and give the arithmetic operand its intended interpretation | Check negative values and mixed-sign expressions |
| Memory supports reads and writes at the same address | Implement the specified old-data, new-data or hold behavior | Check read latency and the collision event together |
| Exact two-entry FIFO accepts and produces on the same edge | Derive push/pop from current ready/valid and update ordered head/tail slots for all four combinations | Check full replacement, one-item replacement, full stall and drain order; use a representable value for capacity two |

For sequential logic, write down a short event sequence when the cycle relation
is easy to confuse. Start from a stated reset or known state, apply an accepted
operation, and follow the required outputs until completion. Use the sequence
to choose register updates; keep the model response in the existing RTL format.

## Reset Event Semantics

Reset synchrony is observable behavior, not an interchangeable coding style.
Classify it only from the original specification. A signal name such as `rst_n`
does not by itself establish reset polarity or synchrony. Do not add reset
behavior when the task specifies none. The following positive-edge examples
show the event-control distinction; use a different clock edge when the task
explicitly requires one.

| Required reset | Clocked event control | First branch | Between clock edges |
| --- | --- | --- | --- |
| active-high synchronous | `@(posedge clk)` | `if (rst)` | reset changes do not update state |
| active-low synchronous | `@(posedge clk)` | `if (!rst_n)` | reset changes do not update state |
| active-high asynchronous | `@(posedge clk or posedge rst)` | `if (rst)` | assertion updates resettable state immediately |
| active-low asynchronous | `@(posedge clk or negedge rst_n)` | `if (!rst_n)` | assertion updates resettable state immediately |
| no reset | the specified clock edge only | no invented reset branch | no reset behavior |

For a synchronous reset, putting the reset edge in the sensitivity list changes
the circuit and is incorrect even if values observed only at clock edges appear
the same. For an asynchronous reset, omitting its specified assertion edge delays
the reset until a clock and is likewise incorrect. Do not include both assertion
and deassertion edges merely to react to every level change; use only the event
control required by the task and supported by the intended sequential element.

Within the clocked procedure, make the stated priority explicit for every
affected register and output. A requirement such as reset over load over enable
must not reset the state correctly while leaving a pulse or valid flag stale.
Use the literal reset values from the contract. Conventional extrema used by
some min/max implementations are not interchangeable with a required zero reset;
when a valid flag exists, initialize both tracked values on the first valid
sample instead of hiding initialization in reset sentinels.
Check at least these distinctions from the specification before accepting a
candidate:

1. Assert reset between clock edges: synchronous state holds; asynchronous
   resettable state changes on the specified assertion edge.
2. Sample reset at the active clock edge and confirm every specified reset value.
3. Apply reset together with load or enable and confirm the stated priority.
4. Deassert reset between edges and confirm that no unrequested state transition
   occurs before the next accepted clock event.

For parameterized logic, reason over the allowed parameter domain. A width or
slice valid at the default can fail at the smallest value. Separate address
width from occupancy width, and use an elaboration-time branch when legal
parameter values need different declarations. Preserve the declared domain.

## Mixed Signed and Unsigned Consumers

Archived Set02 Skill-v1 Prob050 compares two's-complement operands with a
handwritten sign branch whose opposite-sign case is reversed: `~a[3]`.
The original prompt and final source identify the error; the retained evaluator
reports 128 mismatches in 256 samples. Set01 Skill-v1 Prob051 uses the unsigned
carry bit of a widened sum as the sign of the narrow signed result; its retained
evaluator reports 64 mismatches in 256 samples. These are functional failures
after compilation and synthesis, not model-transport failures.

The model rules therefore scope signedness to each operation. Do not redeclare
shared unsigned ports as signed to repair one signed comparison: other outputs
may intentionally use unsigned arithmetic. For equal-width two's-complement
operands, `$signed(a) <= $signed(b)` expresses the signed comparison directly;
different widths require the intended extension first. For N-bit signed addition,
overflow is equal operand signs with a different sign in the N-bit sum. Carry
bit N answers a different question. A subtraction requires its own overflow
condition; do not apply the addition rule unchanged.
Likewise, `>>>` takes its fill behavior from the left operand's signedness. An
unsigned-declared input needs an operand cast such as
`$signed(data) >>> amount`; choosing the arithmetic operator alone does not make
that operand signed.

Independent four-bit review cases: `7+1` has signed overflow without unsigned
carry; bit patterns `15+1` have unsigned carry but represent `-1+1` without
signed overflow. Signed `-8 <= 0` is true while the same unsigned bit patterns
satisfy `8 <= 0` as false. These examples review the mathematical distinction;
they are not new RTL simulation or evidence that a model follows the rule.

## Saturating Add/Subtract

Apply this decision when the current task explicitly requires a saturated
arithmetic result. Derive the operation's mathematical range from its operands,
extend them before arithmetic, and give the result and comparison bounds
compatible widths and signedness. Compare that operation's result with the
specified lower and upper limits, select a bound when exceeded, then assign back
at the public width. Checking the previous state or an already truncated result
loses the overflow/underflow evidence.

For unsigned N-bit addition, form the sum from explicitly zero-extended operands
in an N+1-bit temporary. Compare that full temporary with the N-bit maximum (at a
compatible width), or use its carry, before assigning the narrow destination.
An expression such as `(acc + operand) > N'hFF` does not preserve evidence merely
because it appears in a comparison: when both operands are N bits, the addition
can be self-determined at N bits and discard the carry first.

For two unsigned N-bit operands, the combined add/subtract range is
`-(2**N-1)` through `2**(N+1)-2`; a signed temporary covering both needs N+2 bits.
Do not cast an N-bit unsigned operand directly to signed before extending it.
Other operand domains require their own range calculation; N+2 is not a universal
width rule. Keep any explicitly specified earlier wrap and each mode's arithmetic
semantics. State updates retain the original reset, hold and control priority.

Small independent review cases, with six-bit outputs:

| Current requirement | Mathematical operation | Required result |
| --- | --- | --- |
| Saturate unsigned addition to 0 through 63 | 62 + 3 = 65 | 63 |
| Saturate unsigned subtraction to 0 through 63 | 0 - 1 = -1 | 0 |
| Saturate signed addition to -32 through 31 | 31 + 1 = 32 | 31 |
| Saturate signed subtraction to -32 through 31 | -32 - 1 = -33 | -32 |
| Wrap an unsigned result modulo 64 | 62 + 3 = 65 | 1 |

The rules live in independent arithmetic-width, saturation, modular and signed
Skills registered in [the domain catalog](../../domain-skills.json). The host
retrieves affirmed feature matches, then loads their bodies and dependencies.
The whole-call context budget bounds projection without a fixed Skill-count cap.
This reference
is maintenance material and is not loaded into model context. The edit adds no retrieved entry:
catalog promotion still requires the separate evidence review and held-out
evaluation in the [experience policy](../../../docs/runtime-experience-policy.md).

## Transformed Operands and Sequence Transitions

These checks address two distinct causal mistakes: a downstream expression still
uses the raw input after a branch transforms a temporary, or a state transition
accepts a sequence without consuming every required token. Apply the corresponding
check only when the current specification requires that transform or sequence.
Generation traces the dependence or transition before emitting RTL; repair starts
from the mismatching output and the affected path. Both keep the existing output
format and model-call budget.

For a procedural calculation, selecting an effective value must precede computing
results that depend on it. Merely assigning the effective-value temporary later
does not update an earlier product. A separate continuous expression may be a
valid implementation; don't require one procedural layout or remove required
pipeline stages. Some consumers intentionally use raw data.

Independent arithmetic review example: a five-bit payload is XOR-decoded with 9
only when enabled, then multiplied by a position and reduced modulo 32.

| Raw payload | Decode enabled | Position | Effective payload | Required contribution | Contribution incorrectly using raw input |
| --- | --- | --- | --- | --- | --- |
| 10 | yes | 3 | 3 | 9 | 30 |
| 31 | yes | 5 | 22 | 14 | 27 |
| 10 | no | 3 | 10 | 30 | 30 |

For a consecutive sequence, derive the meaning of each prefix state from the
specification. A completion transition must correspond to consuming the entire
sequence; checking only that the next-state encoding equals a success value does
not establish that its incoming transitions are valid. Mismatch, overlap, stalls,
reset/abort and the post-match state need their specified policies.

The 2026-10-13 t10 replay demonstrated the stronger failure: the generated
detector asserted its pulse only in case label `4'b1001`, but no assignment ever
wrote that value. The model had received the sequence pack, so this was not a
routing miss. The pack now gives a complete enabled accepted-history module for
the common overlapping `1011` example and an explicit four-prefix transition
summary. It forbids widening the three-bit history or replacing the same-edge
comparison with an enumerated chain. The host rejects both a literal-unreachable
match state and the exact one-edge-late shape where history already equals the
complete literal before the pulse is raised. Other computed, enum, symbolic and
next-state encodings remain deferred; this is not a general FSM proof and does
not replace the independent sequence oracle.

Independent sequence review example: detect `A,B,A` on accepted tokens, allow
overlapping matches, ignore unaccepted tokens, and clear history on reset/abort.

| Accepted token stream | Required match positions (one-based) | What it distinguishes |
| --- | --- | --- |
| A,A | none | Missing the middle token cannot complete a match |
| A,A,B,A | 4 | A repeated first token restarts the prefix |
| A,B,A,B,A | 3 and 5 | This example explicitly permits overlap |
| A,B,B,A | none | Wrong order cannot preserve an unsupported partial match |

If an unaccepted C occurs between A and B, it does not enter the accepted stream.
Reset/abort coincident with a would-be final A suppresses the match and clears
history in this example. A task requiring a nonoverlapping detector or a locked
post-match state must retain that different behavior. These examples are review
oracles, not benchmark answers, simulated RTL, or evidence of model improvement.

The concise checks live in canonical combinational and sequence-domain Skills
used by both generation and repair.
This reference remains maintainer-only; no error-catalog entry is automatically
promoted, and no extra selftest, model call, or verification claim is introduced.

## Event Qualification, Retry Accounting and Repair Preservation

Set02 Skill-v2 retained failures motivate these checks. The model-facing rules
are in generation and repair; this section is maintenance context, not an
additional model prompt. No benchmark answer or testbench is injected.

| Evidence reviewed | Causal mistake | Required check and boundary |
| --- | --- | --- |
| Prob121/122/123: final RTL and independent logs, first pulse mismatch at sample 263 | Added an old-history-low condition to a high-level predicate | With enabled samples `1,1,1`, a high-level predicate accepts all three, whereas rising-edge detection starting from low accepts only the first. Select the predicate from the specification; retain explicitly required history updates and sample enables. |
| Prob147: final RTL and independent log, premature failure at sample 27 | Initialized a remaining-retries counter to zero and required it to be positive for retry | Used-count starts at zero and compares below the allowed number; remaining-count starts at the allowed number and compares above zero. Update on the specified retry-consumption edge, and keep the initial attempt separate. Zero allowed retries must still allow the initial attempt. |
| Prob147: first compilation log, parent candidate and second model response | Fixing declaration placement removed the idle cancel branch | Compare parent/child control priority against the original task. If cancel wins over start, asserting both in idle must stay idle. Do not preserve a parent branch that contradicts the specification. This particular idle combination was absent from the retained testbench; it is a source-level finding, not a measured test failure. |

Review retry boundaries with zero, one and multiple allowed retries, cancellation
in each state, and success coincident with expiration. These are conditional
design checks, not a mandate for a particular state encoding or counter layout.

Keep independent retry state contracts separate. A task may retain
`attempts_used` after completion while explicitly clearing `wait_count` at a
failed bound. Do not turn the retained-attempt rule into a blanket hold for every
counter; trace each terminal branch against the named output effects in the
current problem.

The model-facing retry rule pairs initialization with its availability predicate:
for R retries *after* the initial attempt, used starts at zero and compares below
R, or remaining starts at R and compares above zero. Consume one retry at the
task's specified edge, not at both gap entry and exit. When every attempt expires
and no cancellation occurs, R=0,1,2 allow respectively 1,2,3 attempts. A new
transaction restores its budget. These relations do not apply unchanged to a
specification whose limit counts total attempts rather than additional retries.
This refines the existing rule in both model stages; it does not add a catalog
entry, require a separate reasoning response, or establish model improvement.

A 2026-10-13 frozen local retry-controller run exposed a different semantic
collision: the interface defined public `attempts_used` as attempts already
issued, but the candidate initialized an internal mirror from `max_retries + 1`,
the total allowance. The static gate correctly produced
`FODEX-STATIC-RETRY-COUNT-INIT-001`; the repair response changed the expression's
surface form without assigning one or removing the mirror. The conditional retry
pack therefore binds accepted-start initialization, latched-limit capture, bound
comparison and retry increment to the same public counter, with explicit R=0 and
R=1 traces. This remains a reusable counter invariant, not a benchmark answer or
testbench, and it does not change the host repair loop or verification contract.

The first from-zero rerun after that counter fix exposed an independent event
lifecycle error. The generated controller cleared both event pulses only inside
the busy arm. A terminal edge asserted `done_pulse` and cleared `busy`; on the
following idle edge with no new start, no assignment reached `done_pulse`, so it
remained high and failed the frozen oracle. The retry pack now places both zero
defaults literally at the top of the non-reset arm before the idle/busy split.
The narrow static check covers the proven no-start retention shape so the existing
repair round can recover if a model still relocates those defaults. This is the
task's explicit single-cycle pulse invariant, not oracle-specific stimulus.

A subsequent frozen rerun cleared the pulses correctly but used
`attempts_used <= (max_retries + 1)` against the live input. With used starting at
one, a non-strict comparison to the already adjusted total issues a second attempt
when R=0. The valid equivalent predicates are used `<= R` or used `< 1+R`, always
against the value retained on accepted start. The model-facing pack now includes
the matching-width retained register declaration and lists both legal predicates;
the source gates distinguish their operators and activate for an explicitly named
single limit as well as a two-limit contract.

The independent developer test
`tests.integration.test_event_qualification` checks sampled level and rising-edge
predicates with two equivalent correct implementations and three deliberate faults:
forcing edge qualification, forcing level qualification, and updating history
while sampling is disabled. Its oracle uses accepted sample history, enumerates
five-edge streams for both modes and checks reset priority. It requires an
explicit Windows `FODEX_TEST_VIVADO_ROOT` and an ASCII artifact directory outside
the source tree. It establishes the example's behavioral distinctions, not model
adherence, benchmark improvement, arbitrary X/Z behavior or synthesis quality.
The existing sequence-prefix rule already covers Prob156's missing intermediate
state; avoid appending another copy of that rule. Existing declaration and
complete-source output rules likewise remain the authority for those constructs.

Prob145's archived first response took about 593 seconds, including about
574 seconds before formal content; Skill/context preparation took about 0.118
seconds. These timings locate the wait but do not establish that the Skill
caused it. Prompt changes require later model evaluation for accuracy and latency;
software regression alone cannot establish either improvement. No deadline,
model setting, tool invocation, scoring policy or shared experience catalog is
changed by these instructions.

## Keep the First Candidate Direct

Use the simplest structure that implements the whole task. Combinational tasks
need no scheduling state; a small clocked update often needs no separate FSM.
Use shared helpers when they make required behavior clearer and include their
definitions in the same source. Follow explicitly requested hierarchy or coding
constructs when the task specifies them.

Keep device and clock values in the supplied configuration. A tighter clock
target does not authorize extra interface latency. Resource mapping and timing
closure remain questions for the later tool results. Generation speed comes
from one focused response with complete RTL, rather than extra proposals,
alternative implementations or repeated model calls within this stage.
