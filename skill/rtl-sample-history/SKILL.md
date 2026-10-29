---
name: rtl-sample-history
description: Map current accepted samples and old history to the exact logical window requested by a streaming transform.
---

# rtl-sample-history

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

Write the task's logical sample order before deriving a result. For an accepted
newest-first shift, `new_h[0] = current_input` and
`new_h[k] = old_h[k-1]` for 1 <= k < N; N=1 uses only current_input.
Map an oldest-first or circular representation to the stated logical order.
For a result specified from NEW history, feed those new values to the producer
on the acceptance edge. Use OLD history only when the task requests it.
Form explicit next-value aliases or an equivalent expression containing the
current accepted input; then update the history registers.
History and decimation phase advance on their specified acceptance event.
Pipeline shifting has its own enable/bubble contract: inject a selected result
on its specified edge and preserve the exact enabled-edge latency, data and
valid alignment. Trace a distinct current sample through the history and pipeline.

## Maintainer Reference

[The domain catalog](../domain-skills.json) requires a sequential or pipeline
context and an affirmed FIR/sample-history requirement. Circular index bounds
have their own shared rule; arithmetic types and rounding remain separate.
No reference implementation or evaluation vectors are supplied to the model.
