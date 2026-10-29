---
name: rtl-two-entry-fifo
description: Preserve occupancy, ordered accepted payloads and task-specific timing for a two-entry ready/valid FIFO.
---

# rtl-two-entry-fifo

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For a specified two-entry ready/valid FIFO, track occupancy in 0..2 and preserve
the order of the two stored items. Drive out_valid from nonempty occupancy and
in_ready from available capacity or a simultaneous accepted removal, according
to the task. Use a representable capacity constant such as 2'd2.

Derive push from in_valid && in_ready and pop from out_valid && out_ready.
Recompute those events combinationally each cycle; a declaration initializer
inside a clocked block is not a per-edge assignment. One clocked owner updates
occupancy and the ordered data slots. Preserve the specified reset event,
polarity, values and priority; a synchronous reset stays inside clock-only event
control. Use an internal occupancy register unless the exact interface exposes
one; never add a public level port.

Determine the accepted payload from the original task before storing it. If the
task transforms an input, store the required transformed value, preserving any
explicitly raw consumers; do not substitute the raw input in a storage template.
For a head/tail representation, push-only fills head when empty and tail when
one item is present. Pop-only moves the old tail to head when full. Simultaneous
push/pop holds occupancy: at level one replace the consumed head with the newly
accepted payload; at level two move old tail to head and put that new payload
in tail. No-transfer and full-stall paths hold both slots. Preserve task-specified
empty output, publication timing and full replacement policy. Trace empty fill,
full stall, one-item replacement, full replacement and drain order.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads only relevant bodies and records their full-file identities.
This section is excluded from model context.
