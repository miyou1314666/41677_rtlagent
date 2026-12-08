---
name: rtl-ready-valid-handshake
description: Accept only specified ready/valid transfers and hold payload and state under backpressure.
---

# rtl-ready-valid-handshake

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Accept data only
under the specified valid-and-ready handshake and hold payload and state under
backpressure.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
