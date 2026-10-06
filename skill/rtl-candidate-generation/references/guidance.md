# Candidate Guidance

Audience: maintainers of the candidate-generation instructions. The runtime
loads `SKILL.md`, not this reference. This file introduces no new handoff fields,
retrieval stage, tool call or source dependency.

## Responsibilities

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
| Capture a count and advance it at the same edge | Derive both updates from the specified sampled value | Check whether the captured result is the old or advanced count |
| Reset overrides load, which overrides enable | Express that priority in the updates to each affected register | Trace all three active together and reset while disabled |
| A pulse follows an accepted terminal update | Relate the pulse to that update event | Check the preceding edge, terminal edge and following edge |
| Several input state bits can be active | Combine all specified contributions | Check overlapping active bits rather than only individual states |
| Count ranges from zero through N | Represent N as well as zero | Check the width at N=1 and at powers of two |
| Pointer covers N entries | Wrap at the required terminal index | Check depth one and non-power-of-two depths |
| Signed data is carried by an unsigned port | Preserve the port and give the arithmetic operand its intended interpretation | Check negative values and mixed-sign expressions |
| Memory supports reads and writes at the same address | Implement the specified old-data, new-data or hold behavior | Check read latency and the collision event together |

For sequential logic, write down a short event sequence when the cycle relation
is easy to confuse. Start from a stated reset or known state, apply an accepted
operation, and follow the required outputs until completion. Use the sequence
to choose register updates; keep the model response in the existing RTL format.

For parameterized logic, reason over the allowed parameter domain. A width or
slice valid at the default can fail at the smallest value. Separate address
width from occupancy width, and use an elaboration-time branch when legal
parameter values need different declarations. Preserve the declared domain.

## Saturating Add/Subtract

Apply this decision when the current task explicitly requires a saturated
arithmetic result. Derive the operation's mathematical range from its operands,
extend them before arithmetic, and give the result and comparison bounds
compatible widths and signedness. Compare that operation's result with the
specified lower and upper limits, select a bound when exceeded, then assign back
at the public width. Checking the previous state or an already truncated result
loses the overflow/underflow evidence.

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

The conditional rule lives in generation's `Model Instructions`, so the existing
stage projection sends it in the same model call. This reference is maintenance
material and is not loaded into model context. The edit adds no retrieved entry:
catalog promotion still requires the separate evidence review and held-out
evaluation in the [experience policy](../../../docs/runtime-experience-policy.md).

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
