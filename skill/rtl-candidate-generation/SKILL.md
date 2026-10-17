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
  Level acceptance permits `old=1,input=1`; rising-edge acceptance does not.
  Preserve sample enable; update history only on its stated edge.
- Give each retry counter one meaning. A public attempts-used count starts at one
  on initial issue, never at `1+R`, and increments per retry.
  A private retries-consumed count may start at zero and compare below latched R.
  Update only at the stated boundary. Without success/cancel, allow exactly
  `1+R` attempts, including `R=0`.
- For a required consecutive-token sequence, map states to reachable accepted prefixes and
  preserve mismatch, overlap and post-match policy. No skipped token may cause
  success; check missing, reordered and repeated tokens, stalls, completion
  reset/abort and required effects of the final token.

Use one clocked owner per state/output. Nonblocking right-hand sides see the
pre-edge value: never do `next_x <= expression; x <= next_x` on one edge; it adds
a cycle and may expose an uninitialized value. Assign the result directly, or
compute next state with blocking assignments in a combinational process. Never
clock a `next_state` register. Default pulses low before branches. Reuse one
next count for its register and boundary comparison.
Reset timing is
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
For a priority choice, make lower-priority tests unable to overwrite an earlier
higher-priority match: use an ordered `if/else if` chain or a found flag. If the
result is a one-hot vector, set the selected bit (`result[index] = 1'b1`) rather
than assigning the binary index to the whole vector. Update any round-robin start
pointer from the selected requester, not merely from the old start pointer. A
round-robin scan must actually derive every tested request index from the current
pointer, for example `(pointer + offset) % requester_count`; a loop over
`request[offset]` from zero is fixed priority even if the pointer update is right.

### packed_bcd_increment

For a combinational two-digit packed-BCD increment, keep each digit and next
digit at least four bits wide. Two-bit or three-bit digits silently truncate the
input and cannot represent invalid nibble values. Put procedural assignments and
all runtime `if/else` branches inside one `always_comb begin ... end`; bare
assignments in the module body are illegal, not implicit combinational logic.
Use blocking assignments and complete defaults, not a clock or retained state.

Start with output equal to the input and carry cleared. First handle invalid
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

### sequential

Treat reset timing as observable cycle behavior. For a synchronous reset, use
only the specified clock edge in event control and test the asserted level
inside; assertion or deassertion between clock edges must not update state. For
an asynchronous reset, include the specified clock edge plus only the reset
assertion edge: `negedge` for active-low or `posedge` for active-high, then handle
reset first. Do not use both reset edges, infer timing or polarity from a name,
or change synchronous reset to asynchronous for convenience. Keep one clocked
owner for related state and registered outputs. A nonblocking temporary written
and consumed on the same edge still supplies its old value; assign the public
register directly or use a genuinely combinational next-state calculation.
Assign every resettable state and output its exact specified reset value; never
substitute a conventional all-ones/all-zeros sentinel. Preserve the stated
reset/load/enable priority, and retain sampled-old-state semantics, stage boundaries, throughput,
pulse clearing and cycle latency.
When a valid flag marks whether an accumulator has data, the first valid sample
must initialize every tracked value directly; do not rely on reset-time extrema
as a substitute for that first-sample branch.
Capture any accepted payload and update its phase, data outputs and busy flag in
one clocked owner. A one-cycle event pulse must be cleared by default on every
other non-reset edge. When specified, ignore completion inputs while idle and
ignore a new start while busy. Trace the accepting edge, every full-cycle payload
phase and the completion edge so old state cannot delay the first item or pulse.
When two registered outputs must agree after the same edge, derive both from one
shared new-value expression, not the sampled-old primary. Never retain a captured
transaction payload only through incomplete `always_comb` assignment.

### arithmetic_signedness

Size and sign operands, intermediates, bounds and destinations deliberately.
Clamp or reduce before narrowing when specified; modulo-by-slicing requires the
matching power of two. For unsigned N-bit saturation, zero-extend both operands
and add into an explicit N+1-bit intermediate, then compare that full value or
its carry before assigning the N-bit result. For example, an 8-bit operation must
first compute `sum_wide = {1'b0, a} + {1'b0, b}` in a 9-bit signal and compare
`sum_wide` with `9'h0FF`. Adapt the names and width to the task. Never test an
N-bit self-determined `a + b` against the N-bit maximum: its carry may already be
discarded. Before returning saturated RTL, inspect every bound comparison and
confirm that no arithmetic result was narrowed first. For N-bit signed addition,
overflow follows operand and N-bit result signs, not carry bit N. Apply signed
interpretation to both operands of the affected comparison while preserving
unsigned consumers. Handle zero, -1 and the minimum two's-complement value where
relevant.
The unary minus precedes a sized literal: use a widened signed bound such as
`-9'sd128`, never invalid syntax such as `8'd-128`; ensure the positive bound and
sum use that same widened signed domain before narrowing.
For arithmetic right shift of an unsigned-declared vector, cast the shifted
operand itself, for example `y = $signed(data) >>> amount;`; bare
`data >>> amount` remains a logical zero-filling shift when `data` is unsigned,
but use `data >> amount` for the logical-right mode so the two modes are explicit.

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
For a transparent latch, use `always_latch` without an event control (or an
equivalent complete level-sensitive event list), put asynchronous reset first,
assign data only while the gate is asserted, and omit the final `else` to hold.
Never use `posedge` or `negedge` of the gate as the transparency condition.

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

For a named fixed consecutive bit pattern of length `L`, unless the problem
explicitly requires an FSM, retain exactly the last `L-1` accepted bits. Compare
`{history, current_bit}` with the pattern on the same accepted edge (the literal
generic shape is `{history, bit_in} == PATTERN`), then shift
the current bit into history. Never compare an `L`-bit history alone on the next
edge, enumerate history values, add a full-match state, or add another pulse
driver. Never use pattern-looking values such as `4'b1001` as opaque state encodings.

If the task is the synchronous enabled overlapping `1011` detector with ports
`clk`, `rst`, `en`, `bit_in`, and `match_pulse`, emit this complete module as
written. Do not widen `accepted_history`, replace the equality with an `if` chain,
or introduce any additional state:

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

Nonblocking assignments make the equality use the previous three accepted bits
and the current accepted bit; shifting retains the overlap suffix. On a disabled
edge, hold history and clear the pulse. If an FSM is
explicitly required, every state must denote a reachable proper prefix. For
`1011` those meanings are empty, `1`, `10`, and `101`; from `101`, input zero
returns to `10`, while input one pulses and returns to
prefix `1`.

### retry_controller

Use exactly one clocked process for controller state and every public registered
output; do not add an output-maintenance process, continuous self-assignment or
mirror counter. Let a public `attempts_used` be the used-attempt counter itself.
On reset clear every public output. At the top of every non-reset edge, before
testing `busy`, `start` or any response, unconditionally clear every event pulse.

When the interface uses the names below, implement these literal nonblocking
updates in that same process; adapt only widths or names explicitly changed by
the task:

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

The start value is one because one attempt was issued; never assign the total
allowance to `attempts_used`. Declare the matching-width retained register above:
it is edge-triggered state, not a prohibited level-sensitive latch. While busy,
never compare the live limit input. The only equivalent retry-available forms are
`attempts_used <= max_retries_latched` and
`attempts_used < (3'd1 + max_retries_latched)`; never use `<= 1+R`, which issues
one extra attempt. Latch any other per-operation limit only when the task provides
it. For `R=0`, initial failure terminates with used==1; for `R=1`, it issues one
retry and changes used to two.

In idle, an accepted start also sets busy, clears the result, and pulses the
initial attempt. While busy, apply cancel before completed success before
completed failure. Retain only state the problem explicitly says to retain: a
requirement to retain `attempts_used` does not retain `wait_count`. On retry and
every terminal branch, assign `wait_count` and result state exactly as specified;
in particular, an explicit failed-bound reset to zero must not inherit the prior
waiting value. Ignore start while busy and ignore cancel/completion while idle.
Use the direct shape `always_ff @(posedge clk)` with synchronous reset. In its
single non-reset arm, the first two nonblocking assignments default both pulses
low; only after those statements branch on `!busy`: accepted start; else `cancel`;
else completed success; else completed failure. Never put the only pulse clears
inside the busy branch: after completion, the following idle no-start edge must
lower `done_pulse`. Assign the public registers directly in that one process. Do
not use `always_comb`, `next_state`, continuous output aliases or self-assignments
for this controller.
The outer non-reset branch must test `!busy` before cancel/response/timeout so idle
ignores all three. Give timeout the same retry-versus-bound decision and state
updates as a failed response; do not make every timeout immediately pulse done.
The ANSI `output logic` entries already declare the retained variables: never
redeclare `busy`, `attempts_used`, `wait_count`, or `success_out` in the module
body. Do not introduce `state_t`, `current_*` shadows, or trailing assignments
such as `wait_count <= current_wait_count` or `busy <= (state == BUSY)`; those
sample the old shadow state and can override the branch result on the same edge.

### serial_transmitter

For the captured, one-bit-per-clock LSB-first transmitter whose accepting start
immediately presents input bit zero, use one clocked owner for the public `tx`,
`busy`, `done_pulse`, captured word and a next-bit index. Do not create an FSM,
public-output mirrors or a second bit counter. Adapt signal names, widths and
reset timing to the specification. The index must represent the data width as
well as every bit index (four bits for an eight-bit word).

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
output. Inside the non-reset arm, first default `done_pulse <= 0`, then use:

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

Both the register and boundary decision use the same next value. This finishes
limit one on the first busy edge and limit N on its Nth non-ack edge. Idle ignores
ack and retains success/elapsed until accepted start or reset; busy ignores start.
Keep the input live unless the task explicitly requires capturing its limit.
In repair, remove the diagnosed shadow-counter/FSM progression completely before
using this branch structure; do not leave later assignments that override it.

## Maintainer Reference

The loader hashes this complete UTF-8 Skill file for runtime identity and archives
that full-file hash. The body of `Model Instructions` is the `core` pack projected
into every generation call. `Conditional Model Instructions` is the canonical
shared source for fifteen specialist packs. The host ranks positive
ProblemDefinition feature matches and injects at most two packs into generation
and later repair calls in the same candidate chain; it never expands them into
another full Skill. A one-entry ready/valid contract selects the generic
FSM/handshake pack followed by the dedicated elastic-buffer recipe; an exact
two-entry FIFO similarly selects the generic handshake pack followed by its
dedicated FIFO recipe. Neither consumes a third sequential pack. For memory,
handshake, elastic-buffer, two-entry FIFO, sequence and retry recipes, a selected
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
