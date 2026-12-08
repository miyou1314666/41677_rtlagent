---
name: rtl-bit-rotation
description: Preserve the specified rotation direction and subsequent transform.
---

# rtl-bit-rotation

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For an N-bit word, rotate-left by one is `{x[N-2:0],x[N-1]}` and rotate-right is
`{x[0],x[N-1:1]}` (N>1). Check the mapping of a single set bit, especially bit 0
and bit N-1, rather than inferring direction from a variable name. Distinguish
rotation, reversal and logical shift; trace any subsequent transform from the
correctly permuted value. Handle separately any required one-bit parameter case.

## Maintainer Reference

[The domain catalog](../domain-skills.json) selects this guidance for rotation.
Field assembly and serial capture have separate feature matches.
