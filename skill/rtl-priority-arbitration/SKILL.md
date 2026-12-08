---
name: rtl-priority-arbitration
description: Preserve priority, one-hot results and round-robin pointer semantics when selection or arbitration is required.
---

# rtl-priority-arbitration

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For priority selection, prevent later lower-priority matches from overwriting
the winner with an ordered `if/else if` chain or a found flag. A one-hot result
sets `result[index] = 1'b1`, not the binary index as the whole result. For
round-robin arbitration, scan `(pointer + offset) % requester_count` (or its
equivalent), not `request[offset]` from zero; advance from the selected requester
according to the specified pointer-update policy.
Keep relative scan offset, absolute slot in an ordering table and physical
requester ID distinct. With ordering table order and starting slot cursor,
slot=(cursor+offset)%N and requester=order[slot]. Remember the winning SLOT if
the policy advances within that table; do not store offset or requester as the
new cursor. Derive accepted transfer, occupancy and pointer updates from the
same winner. Check a nonzero cursor and a non-identity ordering table.
When arbitration requires an explicit transfer request, distinguish that request
from whether the search found a winner; available data alone cannot authorize a
transfer. Use the current selection for same-edge updates, not the previous
registered grant.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
