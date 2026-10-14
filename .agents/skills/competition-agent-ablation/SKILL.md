---
name: competition-agent-ablation
description: Run local competition-agent tests as a controlled Skill off/on ablation and report local Rubric points by default. Use when a user asks to invoke, test, evaluate, benchmark, or compare the local/competition agent without prescribing a single arm or another protocol; not for ordinary RTL development verification or claims of official competition scores.
---

# Competition Agent Skill Ablation

Audience: coding agents evaluating the Fodex competition agent. This repository
coding skill is outside the competition runtime; see [skill ownership](../../../docs/skills.md).
It does not become model guidance and does not change the official baseline,
runtime contract, or deployment model.

## Apply the default

When a user asks to call the local or competition agent for a test without
specifying the comparison protocol, run both arms in this order:

1. `AGENT_SKILLS=off`
2. `AGENT_SKILLS=on`

Interpret "local agent" as the locally invoked competition-agent entry point,
not necessarily a locally hosted model. Model and provider selection still obey
the user's explicit request and the repository defaults in root `AGENTS.md`.
An explicit request for one arm, a different ablation, or a different scoring
method overrides this default.

## Freeze the experiment before either arm

- Freeze the task texts, task order, local rubric, independent oracle or
  testbench, model/provider, inference settings, token and time limits, agent
  limits, tool availability, target part, and judging procedure.
- Change only Skill mode or the enabled runtime Skill content. Reject the paired
  comparison if any other frozen control or task hash drifts.
- Use the same clean generated-data root outside source directories for the
  experiment, with separate arm directories and a shared immutable task/rubric
  definition. Do not reuse mutable outputs as inputs to the other arm.
- Keep secrets in a secure local prompt. Never write API keys to the repository,
  result artifacts, logs, reports, or chat.
- If the built-in suite fits the request, reuse
  `scripts/run_qwen3_skill_ablation.ps1`.
  Otherwise create the equivalent frozen two-arm run through the existing agent
  and evaluation interfaces; do not add a second solving entry point.

For a requested multi-problem evaluation, prepare a varied task set before
running either arm. Give every task a requirement-derived rubric with 100 local
points unless the user specifies another scale. Each criterion must identify its
point value and the evidence that earns it. Never derive or relax criteria after
seeing either candidate.

## Judge and score

Use the same independent checks for both arms. Separate API/response validity,
source availability, static checks, compilation, simulation, synthesis, and any
external judge result instead of collapsing unknown evidence into a pass. Treat
environment or service failures as unscored and rerun the unchanged candidate
when possible; do not score a missing result as candidate failure or success.

The primary result is **local Rubric points**, labelled exactly as
`本地 Rubric 分（非官方）`. Award criterion points only when the frozen evidence
condition is satisfied; otherwise award zero and record the deduction reason.
Report each task's earned/maximum points, each arm's total/maximum, percentage,
and the Skill-on minus Skill-off delta. Include pass counts/rates and comparable
token/time cost when evidence exists.

Official levels, strict gates, or official-formula estimates are secondary
evidence only. Never present them as the local Rubric score, infer official L2/L3
from compilation or synthesis, or call the Skill-off arm the official baseline.
The official baseline remains the fixed competition baseline implementation.

## Retain and report evidence

Retain the frozen task and rubric hashes, run configuration, candidate hashes,
per-stage results, summaries, scorecard, and comparison report. The handoff must
state:

- task count and frozen controls;
- `Skill off: earned / maximum` local Rubric points;
- `Skill on: earned / maximum` local Rubric points;
- absolute point and percentage-point deltas;
- per-task scores and concise deduction evidence;
- pass-rate and cost deltas when available;
- environment failures, retries, missing evidence, and the artifact root.

If a live model, credential, or required verifier is unavailable, prepare and
validate the frozen inputs when useful, then report the run as blocked or
incomplete. Never fabricate candidates, scores, or comparison results.
