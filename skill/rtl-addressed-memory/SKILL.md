---
name: rtl-addressed-memory
description: Preserve addressed memory depth, legal reads and writes, read latency and collision semantics.
---

# rtl-addressed-memory

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Honor depth, legal addresses, read latency, write enable and specified collision
behavior. When read and write are both permitted on one edge, compute the read
result independently of the write enable; never put the whole read under the
write branch's `else`.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
