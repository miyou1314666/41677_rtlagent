# Architecture Migration Plan

## Baseline and scope

This proposal was prepared on team `main` at `8ef5d9f`. The architecture remains
under review. The current integration also incorporates the reviewed remote test
relocation, compact diagnostics/output, metadata skill routing, and removal of
the legacy single-file adapter; it does not migrate the remaining runtime code,
catalog ownership, or command entry points to the target architecture.

| Source | Verified state |
| --- | --- |
| Team main `8ef5d9f` | Vivado verification, artifact archive, developer closeout, plots, official baseline and WSL validation guide |
| Remote `refactor/optimize-agent-context` at `63eb645` | Two additional commits: test relocation, compact diagnostics/output, metadata skill routing and removal of the legacy single-file adapter |
| Local `feat/add-official-baseline` plus uncommitted work | Model-driven runtime, self-tests, HTTP service, Windows bridge, evaluation scripts and ten additional Python test modules; not present on main |

The local baseline commit `f0e1ce1` and main's squash commit `22cfe90` have identical
trees. Baseline integration must not be repeated because their commit IDs differ.
The current main's `run.sh` is a placeholder; `run_baseline.sh` is implemented.

The local phase design/runtime documents describe work not yet integrated. They
must not become prerequisites for understanding this main-based proposal.

## Ordered integration batches

| Batch | Changes | Acceptance |
| --- | --- | --- |
| 1. Shared design | Constitution, architecture, this plan, skill ownership, conflicting navigation/instructions | Review the complete design; local links and skill registry pass; production code and baseline unchanged |
| 2. Coding skills | Move developer procedures to `.agents/skills/`; separate maintenance routing and runtime knowledge ownership | Every current coding skill accounted for, all links and checkers updated, catalog consumers still work, no coding instructions in runtime selection |
| 3. Existing code boundaries | Reuse reviewed remote test relocation; separate core tools from platform integration and developer maintenance | Test inventory accounted for; affected contracts pass; removing optional bridge leaves native core tools usable |
| 4. Local solving core | Integrate model/context/runtime/events/self-tests against the new boundaries | Controlled model/tool tests exercise success, repair, unsupported checks, failure and deadline; baseline remains isolated |
| 5. Service and platform bridge | Integrate HTTP worker lifecycle and Windows transport | Auth/request contracts, cancellation, repeated-run isolation and native/bridge result mapping verified; live tests explicitly reported |
| 6. Evaluation and deployment | Integrate developer batch scripts, target environment configuration and delivery docs | Clean-environment entry checks and required hardware/tool measurements; no hidden dependence on local datasets or editor settings |

Each batch brings its tests and directly affected documentation. Do not move a
module while leaving callers broken for a later commit. A temporary compatibility
entry is justified only by identified callers and must have a recorded removal
condition. No framework replacement is required by these batches.

## File ownership mapping

The mapping assigns responsibilities, not mechanical renames. Some files combine
several responsibilities and need a split after inspecting callers.

| Current source | Target owner | Integration concern |
| --- | --- | --- |
| `adapter/vivado_flow.py` | `agent/tools/` stage/diagnostic logic; core native execution interface | Separate platform launch/path mechanics from Vivado success criteria |
| Local `adapter/rtl.py`, `candidate_flow.py` | `agent/tools/` | Preserve unknown/unavailable outcomes and evidence; do not treat local synthesis policy as official grading |
| Local `adapter/contracts.py` | `agent/contracts.py` | All consumers must import core-owned contracts |
| Local `adapter/chat.py`, model wrappers | `agent/models/` | Consolidate transport ownership after caller review; keep one model protocol |
| Local `adapter/workspace.py`, `process.py` | Agent workspace and tool execution | Separate safe file/process mechanisms from request supervision |
| Local `adapter/job.py`, service-specific health/config code | `serve/` where request-specific | Worker deadline and cleanup ownership must be unambiguous |
| Local Windows bridge/job/protocol and `agent/windows_worker.py` | Optional `adapter/` integration | Generic execution types remain core-owned; retain process-tree cleanup tests |
| `agent/vivado_agent.py` | Thin developer/compatibility entry over `agent/tools/` | Local callers use new functions; remote refactor changes stdout. Reconcile both, not just conflict markers |
| `agent/error_memory.py`, `agent/closeout.py` | Split runtime knowledge from developer diagnostics/commands | Preserve incident evidence while ending automatic global defect creation for candidate rejection |
| `agent/artifacts.py` and local events | Agent archive/event owners | Preserve hash and source provenance; distinguish publication from verified selection |
| `adapter/visualize.py`, `schematic_export.py` | Developer commands under `scripts/` | Preserve archive format and provenance; do not make GUI tools runtime imports |
| Existing and local `test_*.py` | `tests/` by scope and behavior | Update discovery/imports with migration; keep the existing test framework |
| Ten developer SKILL.md files, including `skill-router` | `.agents/skills/` | Move routes, references, and commands with them; review mixed catalog separately |

## Reconcile the existing remote refactor

Reuse its test split after reviewing coverage. Its runner discovers only `tests/`;
the ten local test modules below would be missed if copied to their old paths:

- `agent/test_runtime.py`, `agent/test_selftest.py`, `agent/test_baseline.py`
- `agent/test_service.py`, `agent/test_service_edges.py`
- `agent/test_batch_eval.py`, `agent/test_bridge_benchmark.py`
- `agent/test_windows_bridge_real.py`
- `adapter/test_agent_tools.py`, `adapter/test_windows_bridge.py`

Record collected test IDs before and after each move, with mappings for splits or
renames. Equal counts alone do not prove equal coverage. Live dependencies must
remain explicit rather than disappearing from collection.

The integrated result uses metadata-first routing instead of reading every team
coding skill, while preserving this design's audience and architecture boundaries.
The old tool-in-adapter rule was removed from the constitution; current adapter
placement remains implementation state rather than target ownership. Compact
diagnostics and CLI result contracts retain their reviewed evidence links. The
import/caller inventory found no remaining references to `adapter.adapter`, so
the legacy single-file adapter remains deleted.

## Integration and review procedure

Start each batch from the integrated main and keep the original local work intact
as source material. Coordinate one active editor for shared architecture, skill
ownership and test-discovery changes; independent feature work can continue.
Do not copy the entire local README, skill registry or mixed lesson catalog over
newer team versions. Transfer the intended changes against the current baseline.

Before review, list changed public behavior, ownership changes, test evidence and
remaining migration work. Review against a specific commit; later changes need
review of their delta. Before merging, check whether main has changed in the same
contracts/files and rerun affected checks on the actual integrated result.
No conflict-free merge or passing skill hash check establishes architectural fit.

Keep private evaluation data, generated runs and editor settings separate from
source integration. Preserve historical reports with their actual commands and
results; do not rewrite them to imply that a new layout was tested in the past.
