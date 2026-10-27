---
name: rtl-arithmetic-widths
description: Size arithmetic operands, intermediates, bounds and destinations before narrowing.
---

# rtl-arithmetic-widths

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Size and sign operands, intermediates, bounds and destinations from their ranges.
Clamp or reduce before narrowing when specified.
Type intermediates explicitly: products need both operand widths, sums may need
carry bits. A wide destination cannot restore a truncated subexpression.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
