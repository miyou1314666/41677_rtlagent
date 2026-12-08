---
name: rtl-combinational-logic
description: Implement complete combinational assignments and ordered dependent calculations.
---

# rtl-combinational-logic

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Assign every output and temporary on every path, use blocking assignments in
combinational procedures, and do not create a latch or a second driver. Continuous
assignments are concurrent: use stage nets or ordered blocking updates for
dependent calculations. Select transformed versus raw input before its consumers
and preserve any consumer that explicitly requires the raw value. Changing a
temporary does not recompute an expression that was already evaluated.
Parenthesize mixed conditional and comparison expressions. If a comparison uses
a selected threshold, first compute that threshold or write `value == (cond ?
bound_a : bound_b)`; `value == cond ? bound_a : bound_b` selects a bound using
the comparison result and is not that comparison. Trace both conditional arms.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
