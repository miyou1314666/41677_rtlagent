---
name: rtl-serial-capture
description: Preserve serial acceptance order and final published bit positions.
---

# rtl-serial-capture

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Map the first and last accepted serial bits to the output positions specified
by the task. For N>1 shift-based capture, MSB-first assembly uses
`next_word = {partial[N-2:0], serial_in}`; LSB-first uses
`next_word = {serial_in, partial[N-1:1]}`. Use the same next_word for an ordinary
accepted sample and final publication. Handle the one-bit case separately.
Indexed writes or reordering before publication are also valid if they preserve
that mapping. Trace a word with only its first accepted bit set through final
publication. Preserve specified restart, abort, stall and completion timing.

## Maintainer Reference

[The domain catalog](../domain-skills.json) selects this guidance for serial
capture, not parallel capture for transmission.
