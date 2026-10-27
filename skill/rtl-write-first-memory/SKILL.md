---
name: rtl-write-first-memory
description: Forward write data only for a specified write-first read/write collision contract.
---

# rtl-write-first-memory

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For write-first behavior, use the equivalent of
`rdata <= read_ok ? ((we && write_ok && waddr == raddr) ? wdata : mem[raddr]) : '0;`
and independently perform `if (we && write_ok) mem[waddr] <= wdata;`. Adapt names,
reset priority and values.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
