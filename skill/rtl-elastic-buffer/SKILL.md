---
name: rtl-elastic-buffer
description: Implement the specified registered one-entry ready/valid elastic-buffer capacity and direct slot update.
---

# rtl-elastic-buffer

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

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

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
