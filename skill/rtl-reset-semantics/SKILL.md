---
name: rtl-reset-semantics
description: Preserve specified synchronous or asynchronous reset timing, values and priority for clocked state.
---

# rtl-reset-semantics

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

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
Use exact reset values, not conventional sentinels.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
