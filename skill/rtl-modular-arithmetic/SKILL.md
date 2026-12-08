---
name: rtl-modular-arithmetic
description: Preserve arbitrary modulus and required wraparound rather than replacing them with binary slicing.
---

# rtl-modular-arithmetic

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Slicing k bits implements only modulo 2**k, not an arbitrary modulus or a replacement for required wraparound.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
