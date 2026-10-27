---
name: rtl-sequential-state
description: Preserve clocked ownership, old-value semantics and specified pipeline latency.
---

# rtl-sequential-state

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Give each state variable one clocked owner; use nonblocking assignments.
`temp <= expr; out <= temp;` reads pre-update `temp`. For same-edge
results, share the computed new value. When a previous-cycle value is required,
preserve its register stage. Use the specified old/new count in decisions.
Implement ordered operations as next-state phases. If removal precedes allocation
and permits reuse, clear the old object then let allocation write that slot;
an `if (remove) ... else if (allocate)` chain would discard the new object.
Keep old-object priority separate from later allocation. Scope enables/pauses
to specified states; active-work pause must not block idle acceptance unless required.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
