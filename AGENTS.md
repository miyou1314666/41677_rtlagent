# Project Agent Instructions

## Constitution: Skill-First Routing

This is the highest-priority project rule for AI execution. Before planning,
answering, editing, running commands, or diagnosing a failure, inspect all skills
available in the current environment and under `skill/`.

If there is even a 1% possibility that a skill is relevant, applicable, helpful,
or contains constraints or prior experience for the task, the AI MUST invoke
that skill immediately and read its complete `SKILL.md` before continuing. When
several skills each meet this threshold, invoke all of them and coordinate their
instructions. Uncertainty is a reason to invoke a skill, never a reason to skip
it. Do not skip skill invocation because a task appears simple, familiar, urgent,
or because the AI believes it already knows the procedure.

After invocation, follow the skill throughout the task, including its referenced
experience, validation, and reporting requirements. Re-evaluate available skills
whenever the task scope changes or new errors appear.

Any addition, removal, rename, or material update of a skill MUST review and
update `skill/rtl-development-workflow/SKILL.md` in the same change.
Keep its project routing table, invocation order, handoffs, retry rules, links,
completion criteria, and project skill registry synchronized. Run
`python -B skill/rtl-development-workflow/scripts/check_skill_sync.py`
after every project Skill change. Skills supplied by the runtime but absent
from `skill/` must still be discovered dynamically on every task.

For any task that creates, changes, runs, verifies, or fixes Verilog/SystemVerilog
or RTL, first read `skill/rtl-development-workflow/SKILL.md` and let it
orchestrate the applicable specialized skills.

Before implementing an RTL problem or accepting a repair, read
`skill/rtl-requirements-fidelity/SKILL.md`. Trace all mandatory requirements to
implementation and verification. Never silently omit or downgrade functionality,
or weaken tests to conceal missing behavior. Tool success alone is not task completion.

For any Verilog/SystemVerilog writing, execution, compilation, simulation,
synthesis, or related failure, first read
`skill/verilog-error-memory/SKILL.md`. Search its shared catalog before
diagnosing an error, and capture every new failure as instructed there.

For Vivado compilation, simulation, or synthesis, also read
`skill/vivado-verify/SKILL.md` and follow its execution and reporting
contract. Use `python -B -m agent.vivado_agent` from the repository root.
When Vivado reports a failure that requires diagnosis or correction, also read
`skill/vivado-error-repair-loop/SKILL.md` and follow its bounded evidence-driven
repair loop until the required flow passes or its stopping condition is reached.

On failure, consult `skill/verilog-error-memory/references/error-memory.json`
and the result's matched lessons and previous incidents before attempting a fix.
After a verified fix, record its keywords, cause, steps and validation evidence
in that shared catalog. Set the local incident's `resolution_lesson` to the
verified catalog entry and link fresh validation evidence. Classify an
intentional fault injection as `expected_fault_injection` only after its test
assertions pass. Keep unverified observations labeled as such.

Before reporting RTL, Vivado, or related adapter regression work complete, run
`python -B -m agent.closeout run` from the repository root. This runs the
maintained tests and audits local incidents and archived failed Vivado results.
Use `python -B -m agent.closeout check` only to audit existing records; it does
not run tests. When real Vivado regression is required, set
`FODEX_TEST_VIVADO_ROOT` and use `run --require-vivado`. Report skipped real-tool
tests and any nonzero closeout result; do not claim completion while an
unexpected incident remains pending. For tests run outside the closeout runner,
record unexpected failures and their original output before repair.

For Git push, MR/PR creation, merge, or post-merge work, read
`skill/git-review-merge-reminders/SKILL.md`. Remind the user once to invite peer
review before MR/PR creation, without restricting self-merge. After a confirmed
merge, remind them to clean up the source branch and pull the latest main.

Keep tool execution in `adapter/`, orchestration in `agent/`, reusable procedures
in their respective `skill/` directories. Keep example RTL, testbenches and
constraints in `examples/`, outside the skill directory.
The current `run.sh` and `run_baseline.sh` are placeholders, not working contest
submission flows; `agent.vivado_agent` and `agent.artifacts` are separate
verification and archive interfaces. Do not infer an end-to-end model-driven
agent from their presence.
Use the actual stage results to report completion. Preserve unrelated user edits.
