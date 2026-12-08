---
name: rtl-two-entry-fifo-template
description: Apply the literal two-slot FIFO template only with a public two-bit level port, asynchronous reset and explicitly unchanged in_data.
---

# rtl-two-entry-fifo-template

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

This literal template applies only when the original task explicitly exposes
output logic [1:0] level, uses the named ready/valid ports below, specifies
asynchronous reset and stores in_data unchanged. It is not a template for
synchronous-reset FIFOs, transformed payloads or interfaces without level.
Original interface and behavior remain authoritative.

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

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads only relevant bodies and records their full-file identities.
This section is excluded from model context.
