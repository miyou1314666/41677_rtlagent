---
name: rtl-indexed-bit-roles
description: Preserve explicit bit-index roles for event and status vectors.
---

# rtl-indexed-bit-roles

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Map each explicitly indexed bit to its specified condition. Concatenation places
its leftmost item at the high end; do not infer bit order from event names or
the order in which conditions are computed. Check each condition alone against
its specified bit. Preserve the specified clear, hold and same-edge update rules.

## Maintainer Reference

[The domain catalog](../domain-skills.json) selects this rule for explicit
indexed role statements, independently of the storage or protocol domain.
