---
name: rtl-sequence-acceptance
description: Preserve accepted prefixes, symbol order, output mapping, overlap, warmup and accepting-edge pulses for temporal pattern detection.
---

# rtl-sequence-acceptance

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For a fixed-pattern detector whose pulse marks the accepting edge,
use an FSM or a history window. Determine whether a hit preserves overlap or
discards history before implementing the state update.

The input unit may be a bit or a W-bit symbol. First map each pattern's
chronological symbols to its specified output bit; do not infer output order
from pattern names or concatenation order. Preserve every symbol value and its
position. With newest symbols at the low end, the oldest symbol in a compared
window occupies the high end. Check this ordering against the original pattern,
including repeated symbols, before emitting the comparisons.

- For a required consecutive-token sequence, map states to reachable accepted prefixes and
  preserve mismatch, overlap and post-match policy. No skipped token may cause
  success; check missing, reordered and repeated tokens, stalls, completion
  reset/abort and required effects of the final token.

For a history window, count accepted input units before the current edge and
require at least L-1 earlier units for a length-L match. Compute all patterns'
matches from the current accepted input and old history before updating shared
state. Register each specified output from its own current match.
If a counter adds the number of matches, sum the individual match indicators;
their concatenated output mask is a weighted binary value, not a hit count.
Use weighted increments only when the specification requires those weights.
- Overlap allowed: retain the new unit and saturate the accepted-unit count,
  including on hits.
- Discard after ANY hit: if any match_now is true, clear history AND count on
  this same edge; otherwise shift and increment. Preserve all simultaneous hit
  outputs even though history is cleared. Do not branch on `hit` after
  `hit <= match_now`: nonblocking assignment leaves hit holding the previous
  edge's result during this process.
When valid pauses sampling and pulses last one clock cycle, a disabled edge must
hold history and clear the pulse; hold the count too. Reset/clear starts a new
stream only when specified; it takes priority over accepting an input unit.

For an FSM, derive match_now from the old prefix state and current accepted bit.
For overlap, retain the longest suffix that is a proper pattern prefix; for
discard-on-hit, return to the empty prefix on the matching edge. Do not wait
another edge in a full-match state to emit an accepting-edge pulse. If progress
is an output, compute the required prefix length even when using a window.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
