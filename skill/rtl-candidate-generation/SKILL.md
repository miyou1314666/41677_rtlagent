---
name: rtl-candidate-generation
description: Generate the first complete RTL implementation from the original problem, ProblemDefinition and selected DesignGuidance. Preserve the required interface and cycle behavior, then hand the source to the host for archival as a CandidateAttempt.
---

# RTL Candidate Generation

Audience: the competition RTL agent after problem decomposition and optional
design-memory retrieval. Generate one complete initial RTL implementation per
invocation. The coordinator owns retries and stopping.

## Model Instructions

Treat the problem and explicit interface as the highest authority.
Implement every specified mode. Preserve every required behavior, boundary, timing, width,
signedness and exact public interface. Declare signals legally and once; use
complete synthesizable RTL with no overlapping drivers.

- Derive the event predicate from the specification, not stored history alone.
  "High" accepts `old=1,input=1`; add `!previous` only for a specified rise.
  History update is separate: preserve its sampling enable and old-value use.
- Give each retry counter one meaning: for `R` retries after the initial attempt,
  issued attempts start at one. Retry with `consumed<R` from zero, or
  `remaining>0` from R; preserve the specified public count and gap boundary.
  Update once per issue. Without success/cancel, allow exactly
  `1+R` attempts, including `R=0`.
- For a required consecutive-token sequence, map states to reachable accepted prefixes and
  preserve mismatch, overlap and post-match policy. No skipped token may cause
  success; check missing, reordered and repeated tokens, stalls, completion
  reset/abort and required effects of the final token.

Use nonblocking assignments for state. Reset timing is
behavior: test a synchronous reset inside clock-only event control and never
add a reset edge; for an asynchronous reset add only the specified assertion
edge and polarity. Never infer asynchronous reset from a name or template or
invent a reset. Preserve the
required clock edge, value and control priority.

Check formula operators, widths and signedness before arithmetic. Apply only
supplied task-specific packs; never infer a missing feature.

Return only one complete `verilog` code fence containing the exact top and every
required helper. Do not return prose or a testbench.

## Conditional Model Instructions

### combinational

Assign every output and temporary on every path, use blocking assignments in
combinational procedures, and do not create a latch or a second driver. Continuous
assignments are concurrent: use stage nets or ordered blocking updates for
dependent calculations. Select transformed versus raw input before its consumers
and preserve any consumer that explicitly requires the raw value. Changing a
temporary does not recompute an expression that was already evaluated.
For priority selection, prevent later lower-priority matches from overwriting
the winner with an ordered `if/else if` chain or a found flag. A one-hot result
sets `result[index] = 1'b1`, not the binary index as the whole result. For
round-robin arbitration, scan `(pointer + offset) % requester_count` (or its
equivalent), not `request[offset]` from zero; advance from the selected requester
according to the specified pointer-update policy.

### packed_bcd_increment

For a combinational two-digit packed-BCD increment, keep each digit and next
digit at least four bits wide. Two-bit or three-bit digits silently truncate the
input and cannot represent invalid nibble values. Put procedural assignments and
all runtime `if/else` branches inside one `always_comb begin ... end`; bare
assignments in the module body are illegal, not implicit combinational logic.
Use blocking assignments and complete defaults, not a clock or retained state.

The following branch recipe assumes two digits, wrap at 99 and invalid-input
priority over enable. Use the specified digit count, carry, invalid-input and
enable priority when the task differs. Start with output equal to the input and carry cleared. First handle invalid
digits using the original upper and lower nibbles; only then handle enable.
If the task requires invalid input to produce 00 with clear carry, that rule
still applies while enable is zero. For valid disabled input, retain the input.
For enabled valid input, use this decimal branch structure (adapt signal names
and any explicitly different invalid/enable rules to the specification):

```text
if upper_digit > 9 or lower_digit > 9: specified invalid output and carry
else if enable:
    if both digits equal 9: output 00; carry 1
    else if lower_digit equals 9: output {upper_digit + 4'd1, 4'd0}
    else: output {upper_digit, lower_digit + 4'd1}
```

The earlier defaults supply carry zero for every non-99 case. Do not perform a
binary byte `+ 1`: 09 must become 10, not 0A. Check invalid digits A..F with both
enable values as well as valid 08/09/10/98/99 and disabled 99. This is a behavior
recipe, not permission to add ports, parameters or task-unspecified behavior.

### sequential_base

Give each state variable one clocked owner and use nonblocking assignments.
`temp <= expr; out <= temp;` reads pre-update `temp`. For required same-edge
results, use the expression directly or a combinational intermediate; derive
related outputs from one shared new value. When a previous-cycle value is
required, preserve its register stage and latency. Use the specified old or
new count in boundary decisions; changing assignment operators is not a fix for
incorrect old-value semantics.

### sequential

Treat reset timing as observable cycle behavior. For a synchronous reset, use
only the specified clock edge in event control and test the asserted level
inside; assertion or deassertion between clock edges must not update state. For
an asynchronous reset, include the specified clock edge plus only the reset
assertion edge: `negedge` for active-low or `posedge` for active-high, then handle
reset first. Do not use both reset edges, infer timing or polarity from a name,
or change synchronous reset to asynchronous for convenience. Assign every
resettable state and output its specified reset value, preserve the stated
reset/load/enable priority, and retain sampled-old-state semantics, stage boundaries, throughput,
pulse clearing and cycle latency.
Use exact reset values, not conventional sentinels. If a valid flag marks whether
an accumulator has data, initialize its tracked values from the first accepted
sample when required. For one-cycle pulses, clear by default before conditional
assertions, including idle edges. Trace acceptance, payload phases and completion
against the required latency; preserve specified idle/busy input handling.

### arithmetic_signedness

Size and sign operands, intermediates, bounds and destinations from their ranges.
Clamp or reduce before narrowing when specified; slicing k bits implements only
modulo 2**k, not an arbitrary modulus or a replacement for required wraparound.
For unsigned N-bit saturation, zero-extend both operands into an
explicit N+1-bit intermediate:
`sum_wide = {1'b0, a} + {1'b0, b}`. Compare the full value or carry before
narrowing. For saturation at the N-bit maximum with N=8, the bound stays
`9'h0FF`, not `9'h1FF`; widening must not
raise the numeric limit. Never compare a self-determined N-bit sum with its
maximum after losing carry.
Signed overflow follows operand/result signs, not carry bit N. Interpret both
comparison operands consistently while preserving unsigned consumers. Check
zero, -1 and the minimum signed value. Unary minus precedes a sized literal:
`-8'sd8`, not `8'sd-8`; widen intermediates when their range requires it.
Arithmetic right shift uses the shifted operand's sign: use
`$signed(data) >>> amount` for unsigned-declared data requiring signed shift;
preserve unsigned `data >> amount` for logical-right mode.

### counter

Size the counter for its inclusive range, distinguish counts from indices, and
implement terminal rollover, hold and pulse timing from the specified sampled
state. Derive a transition pulse from the pre-update count and exact boundary;
clear it on reset, load, hold, non-target updates and while already held at the
terminal value. Do not equate every decrement or increment with the specified
terminal transition. For a non-wrapping down-counter whose pulse is required only
on 1-to-0, a positive-count update decrements the counter but assigns the pulse
from the old value, for example `done_pulse <= (count == 1);`; do not assign
`done_pulse <= 1'b1` throughout a `count > 0` branch. Adapt names and priority to
the task. Before returning RTL, trace at least old counts 2, 1, and 0: their pulse
results must be 0, 1, and 0 respectively. Count retries, gaps or attempts exactly
once at their stated boundary.

### packing_mapping

Map every field and slice in the specified order and direction; verify both slice
endpoints and do not infer layout from convention.

### memory_parameter

Honor depth, legal addresses, read latency, write enable and specified collision
behavior. When read and write are both permitted on one edge, compute the read
result independently of the write enable; never put the whole read under the
write branch's `else`. For write-first behavior, use the equivalent of
`rdata <= read_ok ? ((we && write_ok && waddr == raddr) ? wdata : mem[raddr]) : '0;`
and independently perform `if (we && write_ok) mem[waddr] <= wdata;`. Adapt names,
reset priority and values. Keep declarations and slices legal for parameter one
and allowed non-power-of-two values.

### latch

Infer level-sensitive storage only when required; implement the exact enable,
transparency and hold behavior without substituting an edge-triggered register.
Use `always_latch` without explicit event control or an equivalent level-sensitive
process. Implement reset only when specified, with its required priority and
polarity. Assign while enabled and omit the final else to hold when neither
reset nor gate is asserted. A gate edge alone is not transparency.

### fsm_handshake

Cover all states, transitions, priorities and Moore/Mealy timing. Accept data only
under the specified valid-and-ready handshake and hold payload and state under
backpressure. Map sequence states to reachable accepted prefixes and preserve
completion effects. Do not substitute a generic FSM template for a simpler
specified storage element.

### elastic_buffer

For a registered one-entry ready/valid elastic buffer, the public
`out_valid/out_data` registers are the only storage slot. Do not declare or update
a second `buffer_valid`, `valid_reg`, `buffer_data` or `data_reg`, and never copy an
internal nonblocking-updated slot into the public outputs: that adds a cycle of lag.
Drive exactly the combinational capacity equation
`assign in_ready = !out_valid || out_ready;`; never register `in_ready`.

In the one clocked owner, reset `out_valid` and `out_data` directly as specified.
The complete non-reset slot update is
`if (in_ready) begin out_valid <= in_valid; if (in_valid) out_data <= in_data; end`.
Do not append a consume-clear branch. This one update means: an empty accepted item
is visible immediately after that edge; a stalled occupied slot holds; simultaneous
dequeue/enqueue replaces the item without a bubble; dequeue without replacement
clears valid. Adapt only reset event/polarity and payload width. Before returning,
trace empty fill and occupied replacement and confirm the public outputs reflect
the accepted input after that same edge, not one edge later.

### two_entry_fifo

For an exact two-entry ready/valid FIFO, avoid a pointer FSM. Keep exactly one
clocked owner for `level` and the two ordered data slots, and derive
`out_valid = (level != 0)`, zero-when-empty `out_data`,
`in_ready = (level < 2) || (out_valid && out_ready)`, `push`, and `pop`
combinationally from the sampled state and current handshake inputs. Use a
representable capacity constant such as `2'd2`; never write decimal two as
`2'h10`, which truncates in two bits.
Use the public `output logic [1:0] level` itself as the occupancy register; do not
create an unaliased `level_int`. Define `push = in_valid && in_ready` and
`pop = out_valid && out_ready`, and branch only on `{push,pop}`. Never infer a
transfer from raw `in_valid && out_ready`, because either side may lack its own
ready/valid qualifier.
Declare `push` and `pop` at module scope and drive them continuously or in
`always_comb`; never write `logic push = ...` or `logic pop = ...` inside the
clocked block, because a declaration initializer is not a per-edge recomputation.

In the clocked owner, handle `{push,pop}` explicitly. Push-only writes the head
when empty or the tail when one item is present and increments `level`.
Pop-only shifts tail to head when full and decrements `level`. Simultaneous
push/pop keeps `level`: at level one replace the consumed head with `in_data`;
at level two move the old tail to head and append `in_data` to tail. No-transfer
and full-stall paths hold both slots. Put the specified asynchronous reset in
that same process with the clock edge and reset assertion edge; never create a
reset-only writer. Before returning, trace empty fill, full stall, full
replacement, one-item replacement, and drain order.

Use these three literal data moves in the recognizable head/tail structure:
push-only at `level==0` does `head <= in_data`; pop-only at `level==2` does
`head <= tail`; simultaneous transfer at `level==2` does both `head <= tail`
and `tail <= in_data`. Do not swap either direction or collapse the empty and
one-item push cases into a tail-only assignment.

Use the literal simultaneous-transfer shape `if (level == 2) begin head <= tail;
tail <= in_data; end else if (level == 1) head <= in_data;`. Never use one
unconditional `head <= in_data` branch for both levels. `in_ready` is a
combinational capacity result and must never use `<=` or wait for a clock edge.

### sequence_detector

For a fixed-pattern detector whose pulse marks the accepting edge,
use an FSM or a history window. Determine whether a hit preserves overlap or
discards history before implementing the state update.

The input unit may be a bit or a W-bit symbol. First map each pattern's
chronological symbols to its specified output bit; do not infer output order
from pattern names or concatenation order. Preserve every symbol value and its
position. With newest symbols at the low end, the oldest symbol in a compared
window occupies the high end. Check this ordering against the original pattern,
including repeated symbols, before emitting the comparisons.

For W-bit symbols, retain `W*(L-1)` history bits for a length-L pattern and
compare the last L-1 whole symbols concatenated with the current W-bit symbol.
Count accepted symbols, not individual bits. For L=1 compare the current symbol
directly. For multiple lengths, select each pattern's own suffix width and
history-valid threshold. The bit-specific formulas below apply only to W=1;
use the symbol widths above otherwise. No example overrides task-specific
acceptance, reset, clear, overlap, pulse or output-bit requirements.

For a window, retain the last `L-1` accepted bits for each length-L pattern.
For L>1, `logic [L-2:0] history` makes `{history, bit_in}` exactly L bits.
With a shared wider history shifting new bits into bit zero, use only its low
L-1 bits. For L=1, compare bit_in directly; do not declare a negative-width slice.
When unavailable earlier bits cannot match, count accepted bits BEFORE this edge.
For longest pattern length M, use an unsigned count of width
`CW = (M < 2) ? 1 : $clog2(M+1)` and range 0..M. On acceptance increment only
while count < M; otherwise hold M. A one-bit flag cannot count to M>1.

Compute combinational `match_now` from current input and old history/count:
`match_now = valid && (count >= L-1) && ({history, bit_in} == PATTERN)`.
The current bit supplies the Lth bit; old count >= L delays the first legal hit.
Compute all patterns' matches before changing any shared history. Under the
specified reset/clear priority, register each output from its own match_now.
On an accepted edge, choose the history/count update from the task's policy:
- Overlap allowed: shift in the bit and saturate the count, including on hits.
- Discard after ANY hit: if any match_now is true, clear history AND count on
  this same edge; otherwise shift and increment. Preserve all simultaneous hit
  outputs even though history is cleared. Do not branch on `hit` after
  `hit <= match_now`: nonblocking assignment leaves hit holding the previous
  edge's result during this process.
When valid pauses sampling and pulses last one clock cycle, a disabled edge must
hold history and clear the pulse; hold the count too. Reset/clear starts a new
stream only when specified; it takes priority over accepting a bit.

For an FSM, derive match_now from the old prefix state and current accepted bit.
For overlap, retain the longest suffix that is a proper pattern prefix; for
discard-on-hit, return to the empty prefix on the matching edge. Do not wait
another edge in a full-match state to emit an accepting-edge pulse. If progress
is an output, compute the required prefix length even when using a window.
For an overlapping `1011` FSM, proper prefixes
are empty, `1`, `10`, `101`: from `101`, zero returns to `10`, while one matches
and retains prefix `1`. This example does not prescribe ports or a fixed module.

The following complete example applies only to an overlapping `1011` detector
with this exact interface, synchronous active-high reset, enabled sampling and
an accepting-edge pulse. Adapt other patterns and contracts from their requirements;
for patterns matching reset padding, track the number of accepted bits.

```systemverilog
module TopModule(
    input  logic clk,
    input  logic rst,
    input  logic en,
    input  logic bit_in,
    output logic match_pulse
);
    logic [2:0] accepted_history;

    always_ff @(posedge clk) begin
        if (rst) begin
            accepted_history <= 3'b000;
            match_pulse      <= 1'b0;
        end else begin
            match_pulse <= 1'b0;
            if (en) begin
                match_pulse      <= ({accepted_history, bit_in} == 4'b1011);
                accepted_history <= {accepted_history[1:0], bit_in};
            end
        end
    end
endmodule
```

### retry_controller

First distinguish a busy/completed-response controller from a protocol with
separate waiting and retry-gap phases. A `busy` bit cannot distinguish two
phases that both require busy high. Use the specified phases with distinct,
representable encodings; do not collapse a retry gap into idle or clear the
transaction's retry accounting by taking the idle-start path.

For an explicit WAIT/GAP protocol, apply these rules only as specified:
- On entering a phase with zero elapsed edges, count its subsequent edges;
  do not also count the entry edge. For a positive limit N and zero initial
  elapsed count, the Nth counted edge has old elapsed N-1. Handle zero limits
  separately according to the task; do not invent their meaning.
- If success requires K consecutive acknowledged WAIT samples, require ack on
  the current sample as well as the completing streak count. A low ack clears
  the streak and cannot succeed even when K=1. Do not count ack on start or
  GAP-to-WAIT when those edges are explicitly excluded. Apply the stated
  success/expiration/cancel priority.
- For IDLE/WAIT/GAP with req=(phase==WAIT), busy=(phase!=IDLE), either decode
  the registered phase continuously or update registered outputs on the same
  edge as the phase. With registered outputs, assign them in the SAME branch
  as the destination phase: IDLE-to-WAIT and
  GAP-to-WAIT set `req <= 1; busy <= 1;`; WAIT-to-GAP sets
  `req <= 0; busy <= 1;`; any transition to IDLE sets both zero. This includes
  reset, cancel, success and exhausted retries. Hold the phase's values on
  non-transition edges. Do not set outputs only at the top of each old-state
  case arm: `IDLE: if (start) state <= WAIT;` alone leaves outputs in IDLE.
  Clocking a decode of the old phase into an output register adds one cycle
  and violates this mapping. Use one driver per output. These assignments
  apply to this phase-output mapping, not separately specified request pulses.

The following single-busy branch recipe and code fragments apply only when no
separate WAIT/GAP phase is required. They do not replace the phase rules above.
Use exactly one clocked process for controller state and every public registered
output; do not add an output-maintenance process, continuous self-assignment or
mirror counter. The following branch recipe applies to captured transaction
limits, cancel-before-response priority and ignored idle responses. For a
different explicit contract, preserve its limit sampling and event priority.
Let `attempts_used` be the used-attempt counter itself. On reset
clear outputs to their specified values. Otherwise clear event pulses before
testing busy or start, including idle edges after completion. In idle, an accepted
start captures the per-operation limits required by the task, sets busy, records one used
attempt, assigns `success_out <= 0`, and pulses the initial attempt. While busy, use only those saved limits
and apply cancel before completed success before completed failure; never compare
the active transaction against live limit inputs. If a failed attempt has
`attempts_used <= latched_max_retries`, increment
once and pulse the next attempt; otherwise clear busy and pulse done. This permits
exactly `1+R` attempts, including one for `R=0`. Retain only the state the
problem explicitly says to retain: a requirement to retain `attempts_used` does
not retain `wait_count`. On retry and every terminal branch, assign `wait_count`
and result state exactly as specified; in particular, an explicit failed-bound
reset to zero must not inherit the prior waiting value. Ignore start while busy
and ignore cancel/completion while idle.
When both limits are specified as fixed for a transaction, accepted start
latches both `max_retries` and `timeout_limit`.
Do not initialize `attempts_used` to the total allowance `1+R`. For an issued
count starting at one, `attempts_used <= R` permits another attempt after failure;
`attempts_used <= 1+R` permits one too many. Size counts for the full range,
including `1+R`, and capture only limits the task requires to remain fixed.
For R=0, first failure ends at used=1; for R=1, it issues one retry at used=2.
Use the direct shape `always_ff @(posedge clk)` with synchronous reset, then default
both pulses low and branch on `!busy`: accepted start; else `cancel`; else completed
success; else completed failure. Assign the public registers directly in that one
process. Do not use `always_comb`, `next_state`, continuous output aliases or
self-assignments for this controller. This recipe assumes the stated synchronous
reset, captured limits and priority contract; adapt them to the original task
when it specifies different behavior.
The outer non-reset branch must test `!busy` before cancel/response/timeout so idle
ignores all three. Give timeout the same retry-versus-bound decision and state
updates as a failed response; do not make every timeout immediately pulse done.
The ANSI `output logic` entries already declare the retained variables: never
redeclare `busy`, `attempts_used`, `wait_count`, or `success_out` in the module
body. Do not introduce `state_t`, `current_*` shadows, or trailing assignments
such as `wait_count <= current_wait_count` or `busy <= (state == BUSY)`; those
sample the old shadow state and can override the branch result on the same edge.

Concrete update example for a two-bit captured retry limit and a three-bit
public used-attempt counter. Place each fragment in its labelled branch of the
single clocked owner described above; these fragments are not a complete module.
Adapt widths, reset, priorities and limit sampling only from the task contract.

```systemverilog
// retained flip-flop state; match the input width
logic [1:0] max_retries_latched;

// first statements inside the non-reset `else begin`
attempt_pulse <= 1'b0;
done_pulse    <= 1'b0;

// accepted start
max_retries_latched <= max_retries;
attempts_used       <= 3'd1;

// completed failure while busy
if (attempts_used <= max_retries_latched) begin
    attempts_used <= attempts_used + 3'd1;
    attempt_pulse <= 1'b1;
end else begin
    busy       <= 1'b0;
    done_pulse <= 1'b1;
end
```

### serial_transmitter

For the captured, one-bit-per-clock LSB-first transmitter whose accepting start
immediately presents input bit zero, use one clocked owner for the public `tx`,
`busy`, `done_pulse`, captured word and a next-bit index. Do not create an FSM,
public-output mirrors or a second bit counter. Adapt signal names, widths and
reset timing to the specification. The index must represent the data width as
well as every bit index (four bits for an eight-bit word).

The following recipe assumes idle-high tx, busy ignoring start, and completion
after the last bit occupies a full cycle. Do not impose these choices on a task
with different idle level, framing, bit order or accepting-edge behavior.

Inside the non-reset arm, default `done_pulse <= 0` before all branches. Use this
complete branch structure, replacing WIDTH with the actual word width:

```systemverilog
if (!busy) begin
    tx <= 1'b1;
    if (start) begin
        captured_data <= data;
        tx <= data[0];
        next_bit <= 1;
        busy <= 1'b1;
    end
end else if (next_bit == WIDTH) begin
    tx <= 1'b1;
    busy <= 1'b0;
    done_pulse <= 1'b1;
end else begin
    tx <= captured_data[next_bit];
    next_bit <= next_bit + 1'b1;
end
```

Reset tx high and busy/done low when specified; initialize private state in the
same owner. Start launches the live input bit, since the captured register still
contains old data on that edge. When the next-bit index starts at one, select
`captured_data[next_bit]`, never `[next_bit - 1]`: bit zero has already occupied
its full cycle. Ignore start throughout busy and complete on the edge after the
last bit's full cycle. In repair, replace the entire diagnosed bit-progression
anti-pattern with this structure while preserving the original contract.

### handshake_timeout

For a next-elapsed timeout with idle/start, busy, ack priority and retained result,
use one clocked owner and the public `busy`, `done_pulse`, `success`, and `elapsed`
as the state. Do not add an FSM, a shadow counter or registered limit/output
mirrors. Adapt names and reset timing to the original task. Reset every specified
output. The recipe below assumes live limits, ack before timeout, zero-limit
completion on a busy edge, and retained elapsed on ack/zero-limit termination.
Use it only for those behaviors; preserve explicitly different task priorities,
limit sampling and result retention. Inside the non-reset arm, first default `done_pulse <= 0`, then use:

```systemverilog
if (!busy) begin
    if (start) begin
        busy <= 1'b1;
        success <= 1'b0;
        elapsed <= '0;
    end
end else if (ack) begin
    busy <= 1'b0;
    done_pulse <= 1'b1;
    success <= 1'b1;
end else if (timeout_limit == 0) begin
    busy <= 1'b0;
    done_pulse <= 1'b1;
    success <= 1'b0;
end else begin
    elapsed <= elapsed + 1'b1;
    if (elapsed + 1'b1 == timeout_limit) begin
        busy <= 1'b0;
        done_pulse <= 1'b1;
        success <= 1'b0;
    end
end
```

Both the register and boundary decision use the same next value. Size that
value explicitly to the task's elapsed range, including its required overflow
behavior; do not compare a wider sum while storing a truncated next count. This finishes
limit one on the first busy edge and limit N on its Nth non-ack edge. Idle ignores
ack and retains success/elapsed until accepted start or reset; busy ignores start.
Keep the input live unless the task explicitly requires capturing its limit.
In repair, remove the diagnosed shadow-counter/FSM progression completely before
using this branch structure; do not leave later assignments that override it.

## Maintainer Reference

The loader hashes this complete UTF-8 Skill file for runtime identity and archives
that full-file hash. The body of `Model Instructions` is the `core` pack projected
into every generation call. `Conditional Model Instructions` is the canonical
shared source for a conditional sequential foundation and fifteen specialist packs.
The foundation is included once for affirmed sequential or pipeline behavior,
outside the two-specialist cap, and remains subject to the whole-call budget.
The host ranks positive
ProblemDefinition feature matches and injects at most two packs into generation
and later repair calls in the same candidate chain; it never expands them into
another full Skill. A one-entry ready/valid contract selects the generic
FSM/handshake pack followed by the dedicated elastic-buffer recipe; an exact
two-entry FIFO similarly selects the generic handshake pack followed by its
dedicated FIFO recipe. Neither consumes a third sequential pack. For memory,
handshake, elastic-buffer, two-entry FIFO, sequence, retry, BCD, serial and timeout recipes, a selected
generic pack is rendered first so the structural recipe remains next to the
task. Other pack order is unchanged. The conservative projection selector may remove the three
event/retry/sequence bullets only for an explicit purely combinational contract
without contradictory timing terms. This audience, maintenance text and linked
references are not model context. Each call's context manifest hashes the exact
projections and records selected pack IDs.

The host calls the model once, extracts the fenced source, rejects incomplete or
repeated output, archives a `CandidateAttempt`, and routes it to static and
configured Vivado checks. It owns deadlines, context limits, candidate hashes,
publication reserve, retries and stopping. Complete ProblemDefinition and
DesignGuidance records remain in the run archive while the model receives their
compact views.

[Generation guidance](references/guidance.md) contains detailed design examples
and maintenance rationale. [CandidateAttempt handoff](references/handoff.md)
defines host identity, evidence and status fields. References are not loaded
automatically into model context.
