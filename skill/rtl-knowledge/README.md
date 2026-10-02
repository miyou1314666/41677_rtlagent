# Read-only RTL knowledge

`lessons.json` contains eight reviewed diagnostics and RTL verification lessons
curated from the historical developer catalog at
`.agents/skills/verilog-error-memory/references/error-memory.json`. The original
catalog retains all fourteen entries, including dated validation evidence and
machine-local paths. Those paths remain provenance, not runtime instructions.

The runtime hashes this catalog once at solve initialization and builds a
read-only promoted view for design/error retrieval. It never scans the
coding-agent skills and never rereads this file during repair iterations.

Each legacy entry has `verification.status: "verified"` and a nonempty
`verification.basis` summarizing its historical evidence. This is not the
typed `trust_state: "promoted"` required by the active retrieval Skills, so none
of these entries is currently eligible for model context. The evidence scope varies:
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
These stage Skills are wired into the runtime. An active solve uses one immutable
promoted view and does not write this catalog; newly extracted entries remain
untrusted run evidence until separate promotion.
