# Read-only RTL knowledge

`lessons.json` contains eight reviewed diagnostics and RTL verification lessons
curated from the historical developer catalog at
`.agents/skills/verilog-error-memory/references/error-memory.json`. The original
catalog retains all fourteen entries, including dated validation evidence and
machine-local paths. Those paths remain provenance, not runtime instructions.

`agent.context.prompts.matched_lessons` reads this catalog as read-only input
for the solver's next repair prompt. It matches diagnostic keywords of at least
eight characters and selects at most two lessons, exposing only their `id`,
`cause` and `actions` to the model. It never scans the coding-agent skills.

Each curated entry has `verification.status: "verified"` and a nonempty
`verification.basis` summarizing its historical evidence. This marks reviewed
evidence for the stated lesson, not proof that it applies to every new failure
or that a current candidate passes. Entries missing that status or evidence,
including unreviewed entries, are not retrieved. The evidence scope varies:
some lessons have real-tool observations, others have fault-injection or
process-contract coverage, as stated in their basis. Original catalog IDs and
evidence remain available in the developer catalog for provenance; runtime
retrieval does not read that catalog.

Task candidate failures and developer incidents must not write this file
automatically. Updates require deliberate review of the evidence and scope.

The designed [RTL solving workflow](../rtl-solving-workflow/SKILL.md) includes a
[design-memory retrieval stage](../rtl-design-memory-retrieval/SKILL.md) and a
dedicated [error-memory retrieval stage](../rtl-error-memory-retrieval/SKILL.md),
[run-local extraction stage](../rtl-experience-extraction/SKILL.md) and authorized
[out-of-band promotion stage](../rtl-experience-promotion/SKILL.md). The current
catalog contains no entries explicitly typed and trusted as promoted
`design_pattern` or `error_lesson`, so it cannot supply `DesignGuidance` or
`ErrorGuidance` under those stage policies. Shared policy and trust-state
rationale remain in the
[runtime experience policy design](../../docs/runtime-experience-policy.md).
None of these stage Skills is currently wired into the runtime.
Even after integration, an active solve will use an immutable promoted snapshot
and will not write this catalog; newly extracted entries remain untrusted run
evidence until separate promotion.
