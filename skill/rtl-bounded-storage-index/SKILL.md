---
name: rtl-bounded-storage-index
description: Keep circular storage indices within their actual capacity and occupancy within its declared range.
---

# rtl-bounded-storage-index

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For capacity D, each physical storage index stays in 0..D-1. Use exact wrap
`next_index = (index == D-1) ? 0 : index+1` when incrementing a circular index.
Natural binary overflow implements the required wrap only when its modulus is D.
For D=1 the index remains zero; keep any declared widths legal and unchanged.
Advance an index on its accepted storage event. Distinguish physical positions
from logical sample age or channel order. Occupancy ranges from zero through D
and needs enough bits to represent D itself. Check the last legal position,
wrap, and subsequent reuse with distinct stored values.

## Maintainer Reference

[The domain catalog](../domain-skills.json) routes retained sample windows here
and makes this the shared index dependency of the general FIFO rule. It owns
index bounds, not FIFO acceptance or a sample transform's arithmetic. The
maintenance section is excluded from model context.
