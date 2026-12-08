---
name: rtl-integer-division
description: Bind quotient, remainder and exceptional results to the declared integer numeric mode.
---

# rtl-integer-division

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Resolve the numeric domain BEFORE writing an exception branch:

| Declared operation | Applicable checks |
| --- | --- |
| Fixed unsigned | Stated divide-by-zero policy; no signed-minimum/-1 test |
| Fixed signed | Stated zero-divisor and signed overflow policies |
| Runtime signed/unsigned modes | Guard each signed-only test by the actual signed mode |

An explicitly prescribed raw-bit special case still applies as specified; a
conditional note about another numeric mode does not create that mode.
For unsigned W-bit inputs and b>0, `0 <= q = floor(a/b) <= a <= 2**W-1`:
the ordinary quotient fits W bits, so high input bits cannot imply signed
overflow. Narrower quotient outputs require their own specified range policy.
Compute `r = a-q*b`, `0 <= r < b`; a<b gives q=0, r=a. Check `a = q*b+r`
at full mathematical width, including operands whose high bits are set.
For signed division use the stated rounding; truncation toward zero gives the
same identity and a nonzero remainder with a's sign. Encode errors exactly.
Use captured operands for a captured transaction and publish the final quotient,
remainder and error together on the specified completion edge.

## Maintainer Reference

[The domain catalog](../domain-skills.json) selects explicit integer division
engines or quotient/remainder requirements. Frequency/clock division and fixed
power-of-two scaling do not by themselves select this body. Widths, declared
signed arithmetic and nearest-even scaling have independent rules.
