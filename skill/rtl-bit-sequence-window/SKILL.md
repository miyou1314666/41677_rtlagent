---
name: rtl-bit-sequence-window
description: Size a one-bit temporal pattern window and its accepted-bit warmup counter; apply these formulas only to bit inputs.
---

# rtl-bit-sequence-window

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Apply these window formulas only when one accepted input unit is one bit.
For a window, retain the last `L-1` accepted bits for each length-L pattern.
For L>1, `logic [L-2:0] history` makes `{history, bit_in}` exactly L bits.
With a shared wider history shifting new bits into bit zero, use only its low
L-1 bits. For L=1, compare bit_in directly; do not declare a negative-width slice.
When unavailable earlier bits cannot match, count accepted bits BEFORE this edge.
For longest pattern length M, use an unsigned count of width
`CW = (M < 2) ? 1 : $clog2(M+1)` and range 0..M. On acceptance increment only
while count < M; otherwise hold M. A one-bit flag cannot count to M>1.

Compute combinational `match_now` from current input and old history/count:
`match_now = valid && (count >= L-1) && ({history, bit_in} == PATTERN)`.
The current bit supplies the Lth bit; old count >= L delays the first legal hit.
Compute all patterns' matches before changing any shared history. Under the
specified reset/clear priority, register each output from its own match_now.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
