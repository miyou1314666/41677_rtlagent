---
name: rtl-first-sample-initialization
description: Initialize tracked accumulator values from the first accepted sample when the contract requires it.
---

# rtl-first-sample-initialization

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

If a valid flag marks whether
an accumulator has data, initialize its tracked values from the first accepted
sample when required.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
