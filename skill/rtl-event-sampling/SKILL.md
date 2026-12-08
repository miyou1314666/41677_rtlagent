---
name: rtl-event-sampling
description: Distinguish specified high-level acceptance from rising-edge qualification and preserve enabled input history.
---

# rtl-event-sampling

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

- Derive the event predicate from the specification, not stored history alone.
  "High" accepts `old=1,input=1`; add `!previous` only for a specified rise.
  History update is separate: preserve its sampling enable and old-value use.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
