---
name: rtl-field-packing
description: Preserve field order and retained pieces across multi-step assembly, restart, abort and publication.
---

# rtl-field-packing

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Map every field and slice in the specified order and direction; verify both slice
endpoints and do not infer layout from convention.
Separate internal encoding width from each public output slot's width. For
packed values or indices, declare a slot-width temporary for EACH field, apply
the specified sign/zero extension there, then concatenate those temporaries.
Widening the whole concatenation only pads its outer edge; it cannot insert
padding between fields. Verify each slot's offset as well as the total width.
For multi-step assembly, trace distinct accepted pieces through every partial
update to their final positions. Use one consistent representation: either shift
the retained pieces before appending or write each piece to its destination slice.
Do not mix a left-aligned partial word with low-end appends that later discard a
previous piece. Preserve restart, abort, stall and publication timing from the task.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
