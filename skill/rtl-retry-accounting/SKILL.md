---
name: rtl-retry-accounting
description: Preserve one counter meaning and exactly one initial attempt plus R retries, while distinguishing WAIT/GAP from completed-response protocols.
---

# rtl-retry-accounting

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

First distinguish a busy/completed-response controller from a protocol with
separate waiting and retry-gap phases. A `busy` bit cannot distinguish two
phases that both require busy high. Use the specified phases with distinct,
representable encodings; do not collapse a retry gap into idle or clear the
transaction's retry accounting by taking the idle-start path.

- Give each retry counter one meaning: for `R` retries after the initial attempt,
  issued attempts start at one. Retry with `consumed<R` from zero, or
  `remaining>0` from R; preserve the specified public count and gap boundary.
  Update once per issue. Without success/cancel, allow exactly
  `1+R` attempts, including `R=0`.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
