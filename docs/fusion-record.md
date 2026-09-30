# Architecture fusion record

This extends the [first foundation batch](migration-plan.md) on
`refactor/agent-foundation`, based on remote main
`46b790676dfb678e5df685458ae198e6145c58bc`. The source checkout
`/home/yl/Fodex` at `f0e1ce1b7aa081119a589486a02b3ca3efc0a83a`
was read-only. Its uncommitted files were used as the implementation source;
they were not merged or overlaid wholesale. The established architecture is
described in [architecture.md](architecture.md).

## Source-to-owner map

| Source file and symbols | Current owner | Active caller and verification |
| --- | --- | --- |
| `adapter/adapter.py` `run_vivado`, `_find_xvlog` | `agent/tools/vivado/single_file.py` | `adapter.run_vivado` thin forward; single-file contract tests |
| `adapter/process.py` execution behavior | `agent/tools/execution/native.py` from the foundation batch, extended with optional separate stderr log | Vivado full, DUT-only and single-file paths; timeout/interrupt tests and real Windows bridge |
| `adapter/chat.py` `Model`, `Completion`, `ModelError`, `ChatClient`, `MockModel` | `agent/models/base.py`, `chat.py` | Bootstrap, solver and health; model transport/response/error tests |
| `agent/context.py` `messages`, `matched_lessons` | `agent/context/prompts.py` | Solver; context and feedback tests; reads `skill/rtl-knowledge/lessons.json` only |
| `agent/runtime.py` `Limits`, `Runtime` | `agent/solver/runtime.py` | `agent.main` through bootstrap; generation, repair, repeated-candidate and budget tests |
| `adapter/rtl.py` extraction, top inference, text checks | `agent/solver/candidates.py`, `agent/context/prompts.py`, `agent/tools/rtl.py`; `agent/verification/rtl.py` organizes review | Solver/self-test; RTL contract tests |
| `adapter/workspace.py`, `agent/events.py` | `agent/run/workspace.py`, `events.py` | CLI, solver, service and self-test; rooted-file and redaction tests |
| `agent/artifacts.py` | `agent/run/artifacts.py` (foundation implementation retained) | Solver; archive integrity contract and self-test evidence tests |
| `agent/selftest.py`, `agent/verification.py` | `agent/verification/selftest.py`, `selftest_flow.py` | Solver through injected verifier; freeze/integrity and simulation tests |
| `adapter/candidate_flow.py` | `agent/tools/vivado/candidate.py` with `agent/verification/candidate.py` result boundary | Bootstrap and Windows worker; DUT-only and real Vivado tests |
| `agent/main.py` | `agent/main.py`, `bootstrap.py`, `config.py` | `run.sh`, service worker; CLI cancellation/reuse tests |
| `adapter/health.py`, `adapter/job.py`, `agent/service.py`, `serve/api.py` | `serve/health.py`, `job.py`, `service.py`, `api.py` | HTTP service; auth, framing, isolation, deadline and process-group tests |
| `adapter/windows_bridge.py`, `bridge_protocol.py`, `windows_job.py`, `agent/windows_worker.py` | `adapter/windows/bridge.py`, `protocol.py`, `job.py`, `worker.py` | Bootstrap and Windows worker; transport/hash/lease/cancel tests and real Linux→Windows→Vivado chain |
| `scripts/batch_eval.py`, `run_bridge_benchmark.py` | Same maintained `scripts/` entry points | Evaluation commands; accounting, evidence and reporting tests |

The source also contained `agent/llm_client.py`, an unreferenced standalone
prototype. Its second HTTP transport used a different response/exception shape,
could rename a generated module and serialized arbitrary exception text. No
production import or maintained command called it. The active `ChatClient`
preserves the bounded OpenAI-compatible request, no-redirect rule and sanitized
errors; RTL extraction remains in the solver. The unused prototype was not
copied into a second maintained client. Model choice and GPU deployment are
outside this fusion.

## Dependency and behavior decisions

`agent.main` calls `bootstrap`, which creates the concrete model and selects
native or Windows verification functions. `solver` imports model and
verification interfaces, context and run state; `verification` calls core RTL
and Vivado tools; tools use native execution. Windows transport imports core
tool code only in its separate worker process; it does not decide RTL verdicts.
`bootstrap` loads the Windows bridge only when that backend is selected, so a
native installation can omit `adapter/windows/` entirely.
`serve` manages HTTP and a child process running the public CLI or unchanged
baseline. `scripts` consumes public production APIs and is never imported by
production code. `scripts.check_boundaries` checks these directions and package
cycles, including package initializers.

The following necessary behavior changes are separate from file movement:

| Change | Reason and effect | Verification |
| --- | --- | --- |
| Candidate failure stays in run evidence; no automatic developer incident | A failed RTL candidate is solve data, not a coding-agent bug. Developer CLI still records explicitly through `scripts.incident_memory`; closeout audits an explicit incident link only when one exists. | Windows failed→repaired full flow; developer incident/closeout contract |
| Runtime lessons read the curated `skill/rtl-knowledge/lessons.json` | Prevent developer incidents and `.agents/skills/` from becoming competition input. | Context feedback tests and reader scan |
| Windows worker starts with `python -m adapter.windows.worker` | Removes `sys.path.insert`; module resolution is rooted in the explicit repository working directory. | Real WSL worker probe and full bridge tests |
| Single-file compile uses shared process cleanup and optional `EDA_TMP` | Preserve separate stdout/stderr and legacy return dictionary while reporting descendant cleanup failures. | Success/failure/timeout contract, native interruption, real Windows execution path |
| Full flow accepts `required_version` and uses explicit `xelab -timescale 1ps/1ps` | Preserve source self-test requirements without replacing the foundation Vivado implementation. | Full-flow and real Windows self-test |
| Bridge benchmark output defaults outside the source tree | Keep generated traces, EDA bundles and reports out of code. | Batch/evaluation tests, ignored-file audit |
| Windows bridge is loaded only for the Windows backend | Keep the platform adapter removable without breaking native startup. | No-Windows code copy ran the public mock/native CLI; full target run exercised the real bridge |

| Compatibility entry | Caller and reason kept | Removal condition |
| --- | --- | --- |
| `adapter.run_vivado` via `adapter/adapter.py` | Documented single-file Python API; `adapter.__init__` forwards to the core tool | Inventory external imports and move them to `agent.tools.vivado.single_file.run_vivado` |
| `adapter.run_flow` via `adapter.__init__` | Existing package `__all__` and documented imports | Inventory downstream imports and move them to `agent.tools.vivado.flow.run_flow` |
| `agent.vivado_agent` CLI | `scripts.vivado_verify`, README and WSL guide use its argument contract | Move those callers to a maintained replacement and confirm external CLI consumers |

None keeps a second tool implementation. `scripts.vivado_verify` is the
explicit developer CLI that adds incident recording. The old prototype and
source-only module paths have no active caller in this branch.

## Test inventory and verification

The migration baseline collected 164 actual source test IDs and 35 foundation
test IDs. The source suite passed 155 with 9 explicit environment skips; the
foundation suite passed 29 with 6 skips. The current test-ID mapping is kept in
the external validation artifact `after/source-to-target-test-ids.csv` under
`/tmp/fodex-fusion-validation`. All 164 source IDs map to an actual current ID.
One source process test maps to an existing foundation executor test, avoiding
duplicate assertions. The Windows routing and developer closeout tests changed
names because backend selection now belongs to bootstrap and task candidate
failures no longer require a developer incident. The other IDs change only by
module path. The current
test discovery originally contained 177 IDs, including the foundation
deadline/execution tests and new compiler/checker tests. The audit follow-up
below adds four regression IDs, retaining all original IDs (181 total).

Validation commands and raw outputs are retained in the external validation
directory; they are not checked into this repository. Real API/model deployment,
native Linux Vivado, GUI export after this fusion, container packaging and
official competition grading remain outside this task's verified scope.

## Fusion verification (2026-09-29)

All commands below ran with `PYTHONDONTWRITEBYTECODE=1`, no `PYTHONPATH`, and
`TMPDIR`, `EDA_TMP`, incident and run roots pointing under
`/tmp/fodex-fusion-validation`. Windows tests also received explicit Windows
Python and Vivado paths and wrote Windows EDA scratch under the Windows user
temporary directory. The full command/env record and raw logs stay beside the
test-ID CSV in that external validation directory.

| Check | Exit | Result |
| --- | ---: | --- |
| Target `python3 -B -m scripts.closeout run` with Windows bridge test configuration | 0 | 177 collected; 171 passed, 6 skipped; closeout pending=0 |
| Clean code copy `python3 -B -m scripts.closeout run` | 0 | 177 collected; 168 passed, 9 skipped; closeout pending=0 |
| Direct Windows Python `tests.contract.test_vivado_agent.RealVivadoTests` | 0 | 5 real cases passed, including full flow and four negative paths |
| Direct Windows Python `adapter.run_vivado` on external good/bad RTL | 0 | Tool return codes 0/1 with matching success values |
| `python3 -B -m scripts.check_boundaries` | 0 | 79 modules; no forbidden import or cycle |
| `python3 -B -m scripts.check_docs_links` | 0 | 11 guides; no broken local links |
| Coding-skill sync checker | 0 | 9 coding skills; routing and links pass |
| Production import smoke test in clean copy | 0 | 44 modules imported without process, socket or run-directory creation |
| No-Windows code copy `python3 -B -m agent.main` with mock/native configuration | 0 | Public CLI returned `mock_contract_only` without the adapter package |
| Baseline/hash and test-ID comparison | 0 | `baseline.py` and `run_baseline.sh` equal main; all 164 source IDs mapped |

The first target full run found a race in the Windows cancellation **test
fixture**: its PID file was visible before its JSON write completed. The raw
failure log and incident remain under `incidents/`. The fixture now uses the
existing atomic protocol writer; its real cancellation test passed on rerun,
followed by the full target pass above. The final run used a new incident
directory and did not delete that failure evidence. Target Git status,
including ignored paths, was identical before and after final testing.

The six target skips are five real-Vivado tests that require a native Windows
Python invocation (run separately above) and one optional Matplotlib test.
The clean-copy run additionally skipped the three real Windows bridge tests;
they ran in the target full pass. No real model API was called: no model URL,
model name or API credential was configured. GUI export was already verified
in the first foundation batch and was not affected by this fusion.

## Audit follow-up (2026-09-30)

An independent audit found two remaining integration defects. The curated
runtime catalog had lost all eight historical verification fields, so its
reader returned no lessons for diagnostics such as `syntax error` and
`wall clock timeout`. The eight entries now have explicit
`verification.status: "verified"` and a nonempty `verification.basis`, curated
from their original evidence with its real-tool, fault-injection or process-test
scope preserved. Context retrieval requires both fields. The runtime knowledge
README now describes the active read-only loader and eligibility rule; the
developer catalog is unchanged and is not scanned by the runtime.

`agent.tools.types` is the sole owner of `ToolResult` and `Status`.
`agent.verification.base` exposes the same lightweight type to solver callers.
Native verification forwards the core result without rebuilding it, and Windows
results already use that core type. Field names, serialization, verdicts,
retryability and evidence are unchanged; no execution or transport behavior
changed.

The two new runtime/backend regression cases first failed against the audited
code, confirming absent guidance in both diagnostic subcases and different
class identities. After repair, 63 focused tests passed. Test discovery now
collects 181 IDs: all 177 previous IDs remain, with four additions covering
actual next-generation guidance, all eight curated lessons, exclusion of
unverified evidence and shared backend result identity. The original 164-source
mapping therefore remains valid.

The target and independent clean-copy full closeout runs both exited 0:
181 tests, 172 passed, 9 environment skips, pending=0. The dependency checker
covered 80 modules with no violation or cycle; skill routing and local links
passed. Failure reproduction, focused/full logs, inventory delta and
the exact validation commands are retained outside the source tree at
`/tmp/fodex-fusion-closeout-20260930`. Existing real Windows/Vivado evidence
above is retained; this follow-up changes neither process execution nor the
wire protocol and does not repeat those tool runs.

## Final system review (2026-09-30)

The review traced CLI/service composition, solver and model interfaces,
verification/tool calls, Windows worker ownership, run evidence and developer
commands against the architecture and coding-skill instructions. It found no
current forbidden import or cycle, but two checker omissions allowed future
violations: package initializers were outside the owner rules, and a direct
package-root import could bypass them. Both now follow the same owner rules as
ordinary modules; tests also preserve a valid package-local public re-export.

A separate publication defect was reproduced: a verifier returning `failed`
with `retryable=False` stopped the loop while retaining that rejected candidate.
The solver now invalidates it before deciding whether to stop or retry. Other
unavailable/unknown publication behavior and tool verdict logic are unchanged.

The maintained skill-ownership and team-route guides now reflect the implemented
loader and service. The developer error-memory skill now describes the actual
closeout contract: unlinked task candidate failures are not developer incidents,
while explicit incident links are audited. Its registry hash and routing review
were synchronized; the historical developer catalog was not edited. Architecture
extension points now identify the implementation owner, composition function and
verification scope for models, tools, backends, solve policy and developer work.
The local-link check includes AGENTS, this fusion record and all current guides.

The new regressions first ran against the saved pre-fix implementations: four
tests ran, with the three defect cases failing and the valid re-export passing.
The corrected independent code copy then ran `scripts.closeout run`: 185 tests,
176 passed, nine environment skips, exit 0, pending=0. All 181 preceding IDs and
the original 164 source mappings remain. Boundary checks covered 80 modules with
zero violations/cycles; 16 guides had no broken local link; all nine coding skills
passed synchronization. Commands, pre-fix evidence, inventory and exact changes
are retained under `/tmp/fodex-architecture-final-a88qow50`.

Core tools, native execution, Windows transport, model transport and HTTP code
remain byte-identical to the preceding reviewed copy. The existing real-tool
evidence retains its recorded scope; live tools and model APIs were not rerun.
The official baseline is unchanged, and generated validation data stayed outside
source directories. No commit or publication was performed. The source checkout
received concurrent README/baseline-document status changes during the review;
this review did not write to that checkout or overwrite those changes.
