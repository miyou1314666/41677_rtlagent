---
name: rtl-packed-bcd-increment
description: Implement a combinational packed two-digit BCD increment under its specified invalid-input and enable priorities.
---

# rtl-packed-bcd-increment

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

For a combinational two-digit packed-BCD increment, keep each digit and next
digit at least four bits wide. Two-bit or three-bit digits silently truncate the
input and cannot represent invalid nibble values. Put procedural assignments and
all runtime `if/else` branches inside one `always_comb begin ... end`; bare
assignments in the module body are illegal, not implicit combinational logic.
Use blocking assignments and complete defaults, not a clock or retained state.

The following branch recipe assumes two digits, wrap at 99 and invalid-input
priority over enable. Use the specified digit count, carry, invalid-input and
enable priority when the task differs. Start with output equal to the input and carry cleared. First handle invalid
digits using the original upper and lower nibbles; only then handle enable.
If the task requires invalid input to produce 00 with clear carry, that rule
still applies while enable is zero. For valid disabled input, retain the input.
For enabled valid input, use this decimal branch structure (adapt signal names
and any explicitly different invalid/enable rules to the specification):

```text
if upper_digit > 9 or lower_digit > 9: specified invalid output and carry
else if enable:
    if both digits equal 9: output 00; carry 1
    else if lower_digit equals 9: output {upper_digit + 4'd1, 4'd0}
    else: output {upper_digit, lower_digit + 4'd1}
```

The earlier defaults supply carry zero for every non-99 case. Do not perform a
binary byte `+ 1`: 09 must become 10, not 0A. Check invalid digits A..F with both
enable values as well as valid 08/09/10/98/99 and disabled 99. This is a behavior
recipe, not permission to add ports, parameters or task-unspecified behavior.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
