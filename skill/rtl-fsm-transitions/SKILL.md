---
name: rtl-fsm-transitions
description: Preserve required FSM states, transition priorities and Moore or Mealy timing without inventing a state machine.
---

# rtl-fsm-transitions

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Cover all states, transitions, priorities and Moore/Mealy timing. Do not substitute a generic FSM template for a simpler specified storage element.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
