---
name: rtl-candidate-generation
description: Generate the first complete RTL implementation from the original problem, ProblemDefinition and selected DesignGuidance. Preserve the required interface and cycle behavior, then hand the source to the host for archival as a CandidateAttempt.
---

# RTL Candidate Generation

Audience: the competition RTL agent after problem decomposition and optional
design-memory retrieval. Generate one complete initial RTL implementation per
invocation. The coordinator owns retries and stopping.

## Model Instructions

Treat the problem and explicit interface as the highest authority.
Implement every specified mode. Preserve every required behavior, boundary, timing, width,
signedness and exact public interface. Declare signals legally and once; use
complete synthesizable RTL with no overlapping drivers.

Apply only the supplied task-relevant domain Skills; never infer a missing feature.
Trace normal and boundary cases through control scopes, old/new values and
numeric types before emitting RTL. Resolve contradictions; implement only the
declared modes, using direct equations and explicit next values.

Return only one complete `verilog` code fence containing the exact top and every
required helper. Do not return prose or a testbench.

## Maintainer Reference

The host hashes this complete file and projects only its phase contract.
Domain knowledge is maintained as independent Skills in the
[domain catalog](../domain-skills.json). The catalog supplies relevance features,
dependencies and ranking without loading every body. Generation and repair
retrieve through the same catalog. There is no fixed Skill-count cap: the
existing whole-call budget may omit complete lower-ranked dependency closures.
The request manifest records matches, loaded sources, hashes and actual projections.
This maintenance text and linked references are excluded from model context.

The host calls the model once, extracts the fenced source, rejects incomplete or
repeated output, archives a `CandidateAttempt`, and routes it to static and
configured Vivado checks. It owns deadlines, context limits, candidate hashes,
publication reserve, retries and stopping. Complete ProblemDefinition and
DesignGuidance records remain in the run archive while the model receives their
compact views.

[Generation guidance](references/guidance.md) contains detailed design examples
and maintenance rationale. [CandidateAttempt handoff](references/handoff.md)
defines host identity, evidence and status fields. References are not loaded
automatically into model context.
