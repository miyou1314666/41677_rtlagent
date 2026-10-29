---
name: rtl-parameter-boundaries
description: Keep widths, declarations and slices legal at parameter one and allowed non-power-of-two values.
---

# rtl-parameter-boundaries

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Keep declarations and slices legal for parameter one
and allowed non-power-of-two values.
Preserve widths, signs and bounds for every allowed parameter value.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
