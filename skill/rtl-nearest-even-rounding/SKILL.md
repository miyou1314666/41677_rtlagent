---
name: rtl-nearest-even-rounding
description: Apply explicitly requested nearest-even rounding with a floor quotient and nonnegative remainder.
---

# rtl-nearest-even-rounding

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Apply this rule when nearest-even rounding is specified. For a positive divisor
D, derive mathematical floor quotient q and remainder `r = S-q*D`, so
`0 <= r < D`, including negative S. Increment q iff `2*r > D`, or
`2*r == D` and q is odd. Widen the remainder before doubling it.
For D=2**F with F>0, signed S uses a signed arithmetic shift for q; unsigned S
uses its unsigned shift. Compute r from that same full-width S and q.
For F=0, the scaling is the identity. Apply any specified output clamp or wrap
after rounding. Use the required updated producer value when the current
accepted input contributes before finalization.
For division by four, -6 rounds to -2 and -2 rounds to 0. Preserve other rounding
modes in tasks that select them.

## Maintainer Reference

[The domain catalog](../domain-skills.json) routes affirmative nearest-even or
ties-to-even descriptions here. This body was separated from general signed
arithmetic so a floor-only shift or ordinary signed sum does not load it.
Numeric modes and intermediate widths remain independently scoped.
