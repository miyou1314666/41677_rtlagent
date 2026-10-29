---
name: rtl-saturating-arithmetic
description: Preserve unsigned saturation carry and the original numeric bound when widening.
---

# rtl-saturating-arithmetic

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For unsigned N-bit saturation, zero-extend both operands into an
explicit N+1-bit intermediate:
`sum_wide = {1'b0, a} + {1'b0, b}`. Compare the full value or carry before
narrowing. For saturation at the N-bit maximum with N=8, the bound stays
`9'h0FF`, not `9'h1FF`; widening must not
raise the numeric limit. Never compare a self-determined N-bit sum with its
maximum after losing carry.
For signed N-bit saturation, compare the full signed operation result against
-2**(N-1) and 2**(N-1)-1 in the SAME wider signed type. The constants must hold
their intended mathematical values before unary negation or extension. For a
five-bit destination, wider bounds can be `-7'sd16` and `7'sd15`; a hex literal
with too few sign bits or an out-of-range positive signed literal changes the
comparison. Choose the bound before narrowing. When accumulation saturates on
each accepted input, derive accumulator, overflow and terminal result from that
same newly saturated value, following the task's exact stage order. Check zero
and both sides of each bound; zero must not trigger a signed overflow test.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
