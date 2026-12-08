---
name: competition-agent-ablation
description: Run local competition-agent tests as a controlled 30-task Skill off/on ablation and score hash-bound judge outcomes with the official RTL L0-L3 conversion, including total and per-task reports. Use when a user asks to invoke, test, evaluate, benchmark, or compare the local/competition agent without prescribing a single arm or another protocol; not for ordinary RTL development verification or unsupported claims of formal competition results.
---

# Competition Agent Skill Ablation

Audience: coding agents evaluating the Fodex competition agent. This repository
coding skill is outside the competition runtime; see [skill ownership](../../../AGENTS.md).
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

- Freeze the task texts, task order, official scoring contract, independent oracle or
  testbench, model/provider, inference settings, token and time limits, agent
  limits, tool availability, target part, and judging procedure.
- Change only Skill mode or the enabled runtime Skill content. Reject the paired
  comparison if any other frozen control or task hash drifts.
- Use the same clean generated-data root outside source directories for the
  experiment, with separate arm directories and a shared immutable task/scoring
  definition. Do not reuse mutable outputs as inputs to the other arm.
- Keep secrets in a secure local prompt. Never write API keys to the repository,
  result artifacts, logs, reports, or chat.
- If the built-in suite fits the request, reuse
  `scripts/run_qwen3_skill_ablation.ps1`.
  Otherwise create the equivalent frozen two-arm run through the existing agent
  and evaluation interfaces; do not add a second solving entry point.
- A completed comparison must use a real, frozen Vivado installation in both
  arms. Pass `-VivadoRoot` or configure the matching native/Windows Vivado root;
  never point the runner at a deliberately absent directory. The maintained
  script probes the production verifier before model calls and requires every
  selected task in each arm to archive a successful version preflight, an actual
  `xvlog` invocation, return codes, commands, and hash-bound stage logs. Missing
  execution evidence makes the comparison incomplete even if a later external
  judge can verify the generated RTL. `-PrepareOnly` is the only mode that may
  complete without a verifier because it does not run either arm.
- For an interrupted or older run whose candidates are already archived, use
  `-RecoverVivadoOnly` on the same output root. It invokes the production Vivado
  verifier only for tasks missing tool evidence and never resamples the model.
  A candidate verification failure is retained as valid tool evidence and is a
  normal judgeable outcome; it must not abort the other tasks or the experiment.
- Do not edit that script or add a suite alias merely to select a different
  built-in task, budget, model setting, or verifier installation. Use its
  `-ListTasks`, `-TaskId`, model/budget/Vivado parameters, and a fresh
  `-OutputRoot`. For a maintained or task-specific suite, provide an immutable
  input pack with `tasks/` and `frozen-scoring.json` through `-InputRoot`; a
  `-PrepareOnly` output is itself reusable as such an input pack.
- Every scored Skill off/on comparison must contain exactly 30 distinct frozen
  tasks. Generate or curate all 30 before either arm starts, then reuse the exact
  same task hashes in both arms. The maintained script defaults to `official-30`
  and rejects a live comparison with any other count. `-TaskId` and the smaller
  legacy suites are only for listing, input preparation, and diagnostic work;
  never report a subset run as the requested comparison.
- Import hash-bound judge results for both completed arms through the same
  script's `-CollectOnly`, `-SkillOffJudgeResults`, and
  `-SkillOnJudgeResults` options. Do not infer a level from candidate presence,
  source inspection, a compile-only check, or synthesis without the preceding
  official stages.

For a requested multi-problem evaluation, prepare a varied task set before
running either arm. Freeze the same reference implementation/testbench, target,
Vivado version, stage commands and exclusion classification for both arms. Never
derive or relax the judge after seeing either candidate.

For the maintained `official-30` suite, materialize the coding-agent reference
pack with `python -B -m scripts.official30_reference_pack`, then run
`python -B -m scripts.ablation_judge`. Use `--validate-fixtures-only` first; it
requires every frozen reference/testbench pair to reach L3 before candidates are
graded. `--arm skill-off` and `--arm skill-on` may run concurrently after that
gate because they read the same hash-checked fixtures and write disjoint result
trees. Reuse these maintained entry points rather than writing a task-specific
judge or import script.

During a repair loop, use the maintained judge's `--task-filter` for a
diagnostic subset, `--manifest-overlay ARM=PATH` to replace hash-bound task
records from later partial batches, and `--validated-fixtures-root` to reuse an
already complete 30-fixture gate. A filtered result is deliberately marked
partial/diagnostic and cannot supply a task-set score. Remove the filter and
judge the exact 30-task manifests for final reporting.

When retained candidate evidence is incomplete or contains a transient tool
startup failure, rerun the same hash without deleting history by adding
`--retry-non-l3`. The judge reuses exact hash-bound L3 records and creates fresh
Vivado attempts for non-L3 records. Run one arm at a time on installations with
known concurrent-startup sensitivity; a fresh non-L3 result still remains the
candidate's score and is not promoted or excluded merely because it was retried.

## Judge and score

Use the same independent checks for both arms. Assign the highest completed
official level in sequence:

- `L0 = 0`: no level reached, including empty output, timeout, response failure,
  interface/elaboration failure, or other candidate failure;
- `L1 = 0.2`: `xvlog` and `xelab` pass;
- `L2 = 0.7`: after L1, `xsim` passes the frozen reference comparison with no
  mismatches;
- `L3 = 1.0`: after L2, `synth_design` produces the required netlist without
  errors for `xczu3eg-sbva484-1-e`.

Count pass@1 for scoring. If five independent samples are available, report
pass@5 only as a stability diagnostic. Exclude `LICENSE_ERROR`,
`PART_NOT_LICENSED`, and `FIXTURE_ERROR` from the denominator; do not convert
unknown, missing, or hash-mismatched judge evidence into L0 or an exclusion.

For each arm compute `task-set score = sum(scored coefficients) / scored task
count` and `capability points = 30 * task-set score`. These are the primary
ablation scores. Report the Skill-on minus Skill-off deltas, level distribution,
excluded tasks, pass counts/rates, and comparable token/time cost. When a local
equivalent judge supplies the levels, label the result as an official-formula
calculation rather than a formal competition result.

Display both levels of detail in the generated comparison report: the total
capability score out of 30 for each arm, and one row for every task showing its
Skill-off and Skill-on L0-L3 outcome and coefficient score. Do not replace the
30 per-task rows with only aggregates.

Never use Skill-off as the official gain denominator. Official gain requires the
unchanged competition `baseline.py`, the same model/service/configuration and the
same run; without that evidence report gain as unavailable. Cost and engineering
quality remain separate competition dimensions and are not fabricated by this
ablation runner.

## Retain and report evidence

Retain the frozen task and scoring-contract hashes, run configuration, candidate
hashes, per-stage results, summaries, hash-bound judge outcomes, and comparison
report. The handoff must
state:

- task count (exactly 30) and frozen controls;
- Skill-off and Skill-on task-set scores and capability points out of 30;
- absolute capability-point and task-set-score deltas;
- all 30 per-task coefficient scores plus initial/final levels or official
  exclusion reasons;
- pass-rate and cost deltas when available;
- whether the judge was official or a local equivalent, and why gain is available
  or unavailable;
- environment failures, retries, missing evidence, and the artifact root.

If a live model, credential, or required verifier is unavailable, prepare and
validate the frozen inputs when useful, then report the run as blocked or
incomplete. Never fabricate candidates, scores, or comparison results.
