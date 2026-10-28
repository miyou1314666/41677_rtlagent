# Competition runtime skills

These skills guide the RTL agent's solving stages. The host loads an explicit
allowlist, records each loaded skill's identity and hash, and projects only the
applicable model instructions into bounded prompts. Skills are not executable
answers and do not replace model inference or independent verification.

Explicit value/index packing reuses field mapping, including per-slot widths.
Effective counter events, FIFO request qualification, ordered state updates,
serial acceptance/advance guards and numeric-mode checks belong to their
existing domain skills; they do not add stages or verification policies.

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

Domain knowledge is retrieved through the explicit [domain catalog](domain-skills.json)
only after matching task features. Generation and repair share these sources.
There is no fixed two-Skill cap; the existing context budget retains complete
dependency closures. See [loading design](../docs/runtime-skill-loading.md).

| Domain Skill | Applies when |
| --- | --- |
| [rtl-combinational-logic](rtl-combinational-logic/SKILL.md) | Implement complete combinational assignments and ordered dependent calculations. |
| [rtl-priority-arbitration](rtl-priority-arbitration/SKILL.md) | Preserve priority, one-hot results and round-robin pointer semantics when selection or arbitration is required. |
| [rtl-packed-bcd-increment](rtl-packed-bcd-increment/SKILL.md) | Implement a combinational packed two-digit BCD increment under its specified invalid-input and enable priorities. |
| [rtl-sequential-state](rtl-sequential-state/SKILL.md) | Preserve clocked ownership, old-value semantics and specified pipeline latency. |
| [rtl-reset-semantics](rtl-reset-semantics/SKILL.md) | Preserve specified synchronous or asynchronous reset timing, values and priority for clocked state. |
| [rtl-event-sampling](rtl-event-sampling/SKILL.md) | Distinguish specified high-level acceptance from rising-edge qualification and preserve enabled input history. |
| [rtl-first-sample-initialization](rtl-first-sample-initialization/SKILL.md) | Initialize tracked accumulator values from the first accepted sample when the contract requires it. |
| [rtl-pulse-timing](rtl-pulse-timing/SKILL.md) | Preserve one-cycle pulse clearing, acceptance and completion latency including idle edges. |
| [rtl-arithmetic-widths](rtl-arithmetic-widths/SKILL.md) | Size arithmetic operands, intermediates, bounds and destinations before narrowing. |
| [rtl-modular-arithmetic](rtl-modular-arithmetic/SKILL.md) | Preserve arbitrary modulus and required wraparound rather than replacing them with binary slicing. |
| [rtl-saturating-arithmetic](rtl-saturating-arithmetic/SKILL.md) | Preserve unsigned saturation carry and the original numeric bound when widening. |
| [rtl-signed-arithmetic](rtl-signed-arithmetic/SKILL.md) | Preserve signed overflow, negative literal syntax and arithmetic versus logical shift semantics. |
| [rtl-counter-boundaries](rtl-counter-boundaries/SKILL.md) | Preserve inclusive count ranges, terminal transitions and task-specified pulses. |
| [rtl-field-packing](rtl-field-packing/SKILL.md) | Preserve field order and retained pieces across multi-step assembly, restart, abort and publication. |
| [rtl-bit-rotation](rtl-bit-rotation/SKILL.md) | Preserve explicitly required bit rotation direction and mapping. |
| [rtl-indexed-bit-roles](rtl-indexed-bit-roles/SKILL.md) | Preserve explicitly indexed event and status bit meanings. |
| [rtl-serial-capture](rtl-serial-capture/SKILL.md) | Preserve accepted bit order, partial-word assembly and final publication. |
| [rtl-addressed-memory](rtl-addressed-memory/SKILL.md) | Preserve addressed memory depth, legal reads and writes, read latency and collision semantics. |
| [rtl-write-first-memory](rtl-write-first-memory/SKILL.md) | Forward write data only for a specified write-first read/write collision contract. |
| [rtl-parameter-boundaries](rtl-parameter-boundaries/SKILL.md) | Keep widths, declarations and slices legal at parameter one and allowed non-power-of-two values. |
| [rtl-level-sensitive-storage](rtl-level-sensitive-storage/SKILL.md) | Implement explicitly required level-sensitive transparency and hold behavior without replacing it with clocked storage. |
| [rtl-fsm-transitions](rtl-fsm-transitions/SKILL.md) | Preserve required FSM states, transition priorities and Moore or Mealy timing without inventing a state machine. |
| [rtl-ready-valid-handshake](rtl-ready-valid-handshake/SKILL.md) | Accept only specified ready/valid transfers and hold payload and state under backpressure. |
| [rtl-elastic-buffer](rtl-elastic-buffer/SKILL.md) | Implement the specified registered one-entry ready/valid elastic-buffer capacity and direct slot update. |
| [rtl-two-entry-fifo](rtl-two-entry-fifo/SKILL.md) | Preserve the exact two-entry ready/valid FIFO occupancy and head/tail movement contract. |
| [rtl-fifo-storage](rtl-fifo-storage/SKILL.md) | Apply accepted FIFO events to storage, occupancy, pulses and declared error bits; share bounded indices and preserve boundary policy. |
| [rtl-bounded-storage-index](rtl-bounded-storage-index/SKILL.md) | Keep circular indices inside the exact storage depth for FIFO dependencies and retained sample windows. |
| [rtl-sample-history](rtl-sample-history/SKILL.md) | Map current accepted input and old history to the requested OLD or NEW sample window and pipeline timing. |
| [rtl-integer-division](rtl-integer-division/SKILL.md) | Preserve the declared signed or unsigned integer division mode, quotient/remainder identity and genuinely applicable exceptions. |
| [rtl-nearest-even-rounding](rtl-nearest-even-rounding/SKILL.md) | Apply nearest-even rounding only when requested, with floor quotient and nonnegative remainder before narrowing or clamping. |
| [rtl-two-entry-fifo-template](rtl-two-entry-fifo-template/SKILL.md) | Apply the literal template only with a public two-bit level port, asynchronous reset and explicitly unchanged input data. |
| [rtl-sequence-acceptance](rtl-sequence-acceptance/SKILL.md) | Preserve accepted prefixes, symbol order, output mapping, overlap, warmup and accepting-edge pulses for temporal pattern detection. |
| [rtl-bit-sequence-window](rtl-bit-sequence-window/SKILL.md) | Size a one-bit temporal pattern window and its accepted-bit warmup counter; apply these formulas only to bit inputs. |
| [rtl-symbol-sequence-window](rtl-symbol-sequence-window/SKILL.md) | Size temporal W-bit symbol windows and warmup counts in symbols rather than individual bits. |
| [rtl-overlapping-1011-example](rtl-overlapping-1011-example/SKILL.md) | Use the narrow overlapping 1011 detector example only when its exact sampling, reset, pulse and interface contract applies. |
| [rtl-retry-accounting](rtl-retry-accounting/SKILL.md) | Preserve one counter meaning and exactly one initial attempt plus R retries, while distinguishing WAIT/GAP from completed-response protocols. |
| [rtl-retry-wait-gap](rtl-retry-wait-gap/SKILL.md) | Preserve explicit WAIT/GAP elapsed edges, acknowledgement streaks and same-edge phase/output mapping. |
| [rtl-retry-busy-response](rtl-retry-busy-response/SKILL.md) | Apply the single-busy completed-response recipe only to captured limits and the specified cancel/response/idle contract, without a separate WAIT/GAP phase. |
| [rtl-serial-transmitter](rtl-serial-transmitter/SKILL.md) | Preserve captured serial frame order, sampling boundaries, counters and completion pulses. |
| [rtl-handshake-timeout](rtl-handshake-timeout/SKILL.md) | Apply the specified next-elapsed live-limit timeout and acknowledgement priority contract. |

Runtime skills default to enabled (`AGENT_SKILLS=on`). Selftest generation and
execution have been removed. Core source, interface and DUT-only Vivado checks
remain active. The official
baseline bypasses the agent, its tools and every skill.

Extracted lessons are untrusted candidates. Promotion occurs outside active
solving and is never performed automatically during evaluation. Contributor
workflows under `.agents/` are not competition runtime knowledge.
