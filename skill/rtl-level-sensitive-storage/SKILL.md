---
name: rtl-level-sensitive-storage
description: Implement explicitly required level-sensitive transparency and hold behavior without replacing it with clocked storage.
---

# rtl-level-sensitive-storage

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Infer level-sensitive storage only when required; implement the exact enable,
transparency and hold behavior without substituting an edge-triggered register.
Use `always_latch` without explicit event control or an equivalent level-sensitive
process. Implement reset only when specified, with its required priority and
polarity. Assign while enabled and omit the final else to hold when neither
reset nor gate is asserted. A gate edge alone is not transparency.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
