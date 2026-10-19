# Competition runtime skills

These skills guide the RTL agent's solving stages. The host loads an explicit
allowlist, records each loaded skill's identity and hash, and projects only the
applicable model instructions into bounded prompts. Skills are not executable
answers and do not replace model inference or independent verification.

| Stage | Skill |
| --- | --- |
| Workflow | [RTL solving workflow](rtl-solving-workflow/SKILL.md) |
| Initialization | [Run initialization](rtl-run-initialization/SKILL.md) |
| Specification | [Problem decomposition](rtl-problem-decomposition/SKILL.md) |
| Design guidance | [Design memory retrieval](rtl-design-memory-retrieval/SKILL.md) |
| Generation | [Candidate generation](rtl-candidate-generation/SKILL.md) |
| Static checks | [Static check](rtl-static-check/SKILL.md) |
| Vivado checks | [Vivado verification](rtl-vivado-verification/SKILL.md) |
| Error guidance | [Error memory retrieval](rtl-error-memory-retrieval/SKILL.md) |
| Repair | [Candidate repair](rtl-candidate-repair/SKILL.md) |
| Publication | [Candidate selection](rtl-candidate-selection/SKILL.md) |
| Run-local lessons | [Experience extraction](rtl-experience-extraction/SKILL.md) |
| Offline review | [Experience promotion](rtl-experience-promotion/SKILL.md) |

Runtime skills default to enabled (`AGENT_SKILLS=on`). Selftest generation and
execution have been removed. Core source, interface and DUT-only Vivado checks
remain active. The official
baseline bypasses the agent, its tools and every skill.

Extracted lessons are untrusted candidates. Promotion occurs outside active
solving and is never performed automatically during evaluation. Contributor
workflows under `.agents/` are not competition runtime knowledge.
