---
name: rtl-symbol-sequence-window
description: Size temporal W-bit symbol windows and warmup counts in symbols rather than individual bits.
---

# rtl-symbol-sequence-window

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For W-bit symbols, retain `W*(L-1)` history bits for a length-L pattern and
compare the last L-1 whole symbols concatenated with the current W-bit symbol.
Count accepted symbols, not individual bits. For L=1 compare the current symbol
directly. For multiple lengths, select each pattern's own suffix width and
history-valid threshold. Bit-specific formulas apply only to W=1;
use the symbol widths above otherwise. No example overrides task-specific
acceptance, reset, clear, overlap, pulse or output-bit requirements.

Keep the same oldest-to-newest ordering during history fill, steady updates and
pattern comparison. Either end may hold the newest symbol, but every comparison
must use that representation consistently. Equivalent state-machine encodings
need not store an explicit shift window.


Count accepted symbols before the current edge; compare only when at least L-1
previous whole symbols are available. For longest pattern length M, a saturating
accepted-symbol count uses width (M < 2) ? 1 : $clog2(M+1), range 0..M, and
increments only on acceptance while below M. A one-bit validity flag cannot
represent a required count above one.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
