---
name: rtl-signed-arithmetic
description: Preserve signed overflow, negative literal syntax and arithmetic versus logical shift semantics.
---

# rtl-signed-arithmetic

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Use the task's declared numeric type and preserve unsigned consumers. Choose
calculation width C sufficient for the exact product/sum. For signed N-bit x
with C>=N, a legal widening example is
`wire signed [C-1:0] x_wide = $signed(x);`.
An explicit full-width alternative is
`wire signed [C-1:0] x_wide = {{(C-N){x[N-1]}}, x};`.
Here C and N are constant widths with C>=N. Count all C bits, including EVERY
replicated sign bit. A concatenation is unsigned and self-sized: if it contains
fewer than C bits, a signed destination does not repeat its sign into the gap.
Use the complete-width expression or the signed alias above, not a short prefix.
Widen each signed operand before combining it with other terms. Use signed
calculation temporaries and compatible signed comparison bounds; apply the
specified wrap, clamp or output encoding at its required step.
Detect signed range overflow by comparing the exact wide result with the
specified signed bounds before narrowing.
An N-bit signed register spans -2**(N-1) through 2**(N-1)-1; check the numerical
value of BOTH encoded limits. A positive power-of-two bit pattern is not a
negative bound unless its sign bit and width actually encode that bound.
For a wrapped bit vector representing a signed value, first form
`wire signed [C-1:0] wrapped_s = $signed(wrapped_bits);`, then
`wire signed [C-1:0] scaled = wrapped_s >>> SHIFT;`.
The left operand's type controls sign filling at the shift operator; a receiving
signed declaration does not perform this conversion. Preserve unsigned logical
shifts for unsigned modes: unsigned `data >> amount`; a signed interpretation
can be made explicit with `$signed(data) >>> amount` at the operation.
Unary minus precedes a sized literal, as in `-12'sd23`; use a wide enough positive
literal before negating a boundary magnitude. Check zero, -1, extrema, opposite
signs and full-width intermediate values against the requested mathematics.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. Integer-division exception policy and nearest-even rounding
have their own catalog entries. Prior malformed literal/concatenation examples
are intentionally excluded from the model-facing section; it contains legal
positive examples. This section is excluded from model context.
