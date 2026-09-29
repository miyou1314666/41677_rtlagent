# System Architecture

Status: proposed design for review. The target layout below is not a statement
that migration has happened. Implementation status and migration gates belong in
[the migration plan](migration-plan.md).

## Purpose and external contracts

Fodex generates RTL with a model, checks candidates, and uses bounded feedback to
improve them. The service and command-line entry points share one solving core.
Model selection and deployment configuration are replaceable without changing
the solving policy. Developer diagnostics and contributor workflows are separate
from the submitted agent.

External requirements come from the official
[API contract](https://gitee.com/Vickyiii/rtlagent2026/blob/main/docs/API_CONTRACT.md)
and [scoring rules](https://gitee.com/Vickyiii/rtlagent2026/blob/main/SCORING.md).
Internal module names and the layout in this document are team design decisions.

| Contract | Consequence for the design |
| --- | --- |
| Authenticated health and synchronous solve endpoints; agent and baseline share one service/configuration | Transport validates requests and dispatches modes before constructing the agent. Health must reflect actual readiness. |
| Single-task directory entry; RTL interface may be absent | Read the supplied problem without requiring `interface.txt`; unsupported interface inference is unknown, not a successful check. |
| Every model/tool call is traced | Record calls and results at their invocation boundaries, including failures and unavailable tools. |
| Per-request deadline, isolated runs, empty solution when unsolved | Own a monotonic deadline and output directory per run; reserve time for cancellation and publication. |
| Official baseline is unchanged and bypasses agent/tools/skills | Invoke the existing baseline entry separately; share inference configuration, never solver context or repair policy. |
| Vivado is the official evaluator; reference testbenches are not given to the agent | Keep self-test evidence distinct from official functional correctness. |
| Final execution is offline on the specified platform; development APIs are allowed | Keep model endpoints configurable. Deployment validation is a separate acceptance task. |
| EDA work uses local disk and the provided environment paths | Resolve installation/work roots in startup configuration; do not hard-code a developer's paths or run Vivado in the source tree. |

## Main flow

```mermaid
flowchart TD
    HTTP[HTTP request] --> Dispatch[Validate, isolate, dispatch mode]
    Dispatch -->|baseline| Baseline[Unchanged official baseline]
    Dispatch -->|agent| Solve[Single solving core]
    CLI[Single-task CLI] --> Solve
    Solve --> Context[Problem, selected knowledge, bounded feedback]
    Context --> Model[Model client]
    Model --> Candidate[Candidate snapshot]
    Candidate --> Tools[Interface checks and Vivado verification]
    Tools --> Decision{Result and remaining budget}
    Decision -->|repair justified| Context
    Decision -->|stop| Publish[Selected candidate or empty solution]
    Solve --> Evidence[Trace and per-attempt evidence]
    Tools --> Evidence
```

The host controls the initial tool sequence: inexpensive source/interface checks,
then the configured Vivado stages. The runtime decides whether another model call
is useful; a tool never starts a repair loop. Native model tool calling can be
evaluated later without moving tool definitions into a platform adapter.

If self-tests are enabled, derive their expectations from the problem and record
their origin. Freeze the testbench for a candidate-repair sequence. A suspected
testbench defect stops that sequence or starts a separately recorded verification
plan; it must not silently change expectations to make a candidate pass.

## Modules and dependency direction

The table defines owners and allowed imports. File names are target locations;
they are introduced with the corresponding implementation, not as empty scaffolds.

| Owner | Responsibility | Allowed dependencies |
| --- | --- | --- |
| `agent/contracts.py` | Task, model and tool boundary types; outcome and evidence vocabulary | Standard-library value types; no service, process launch, or configuration reads |
| `agent/runtime.py` | Generation/repair decisions, budget, candidate selection | Contracts, context, artifact/event APIs, injected model and verifier capabilities |
| `agent/context.py`, `agent/knowledge.py` | Build bounded model context and select curated runtime knowledge | Contracts and explicit runtime knowledge inputs; no developer incident store |
| `agent/models/` | Model protocol implementation, response parsing, usage and request errors | Contracts and HTTP client; no solving decisions or FPGA execution |
| `agent/tools/` | Source checks, verification requests, Vivado stage sequencing, diagnostic interpretation | Contracts, source/artifact helpers and an execution interface |
| `agent/tools/execution.py` | Execution interface and native execution: deadline, process cleanup, result capture | OS/process primitives; no model, service, or repair policy |
| `agent/artifacts.py`, `agent/events.py`, `agent/workspace.py` | Per-run snapshots, evidence integrity, call records and safe file publication | Contracts and filesystem utilities; no tool launch or developer closeout |
| `adapter/` | Optional development/platform bridges implementing the execution interface | Contracts and execution types; no import of solver policy or service handlers |
| `agent/main.py`, `agent/config.py` | CLI/startup composition: parse configuration, choose implementations, construct the core | The required runtime components and selected adapters |
| `serve/` | HTTP validation/authentication, readiness, request isolation and worker supervision | Shared composition and solve API; isolated baseline invocation |
| `scripts/` | Developer regression, incident audit, evaluation and evidence visualization commands | Public agent/tool APIs; production modules never import scripts |

`runtime` and core tools must not import `adapter` implementations. Startup may
inject a Windows bridge; the bridge implements the interface owned by the core.
Native competition execution remains available under `agent/tools/` when the
optional bridge is omitted. A platform adapter translates paths, transports files
and controls execution; it does not decide whether RTL satisfies a requirement.

Model HTTP integration belongs to the agent's model layer: switching an API URL
to a local inference service does not make model interaction disposable tooling.
Keep provider-specific parsing there rather than adding provider branches to the
solver. Share abstractions only where two callers need the same semantics; avoid
a generic plugin framework or a catch-all `utils` package.

## Boundary contracts

Use explicit values and small call interfaces; do not introduce a framework just
to implement these boundaries. These are internal semantics, not extra fields in
the official HTTP response.

| Boundary | Input | Output / ownership |
| --- | --- | --- |
| Solve | Problem, optional interface, limits, injected model/verifier, run storage | Candidate or empty solution, stop reason, verification scope and trace |
| Model | Messages, remaining timeout, generation configuration | Text, completion reason and reported usage; explicit request/response failure |
| Verification | Candidate snapshot, target, optional frozen testbench and stage budget | Stage outcome, failure kind, bounded diagnostics and evidence references |
| Execution | Argument vector, controlled environment, working directory and deadline | Exit status, timeout/cancellation state, stdout/stderr references and cleanup result |
| Archive | Candidate/testbench snapshots, source hashes and verification result | Immutable attempt evidence and an explicit publication/selection record |

Keep verification outcome (`passed`, `failed`, `unavailable`, `unknown`) separate
from failure cause (candidate, testbench, environment, cancellation, internal
defect). Preserve this distinction through feedback and reporting. The runtime
owns retries; a retry suggestion is not permission to exceed the remaining
budget. Unknown usage, missing logs, or absent checks must not become zero usage
or a passing stage.

Library defects remain visible as typed failures/exceptions until an entry-point
boundary records and translates them. Candidate rejection is ordinary solve data.
The transport can return a valid empty solution for an unsolved task while the
trace retains why it stopped; it must not hide a broken service as readiness.

## State and resource lifecycle

- Configuration is resolved at startup and passed to a run. The solver does not
  read changing global environment variables during a repair loop.
- A request gets an internal run identifier; external task IDs and nonces remain
  metadata, not unchecked path components. Separate repeated samples/requests.
- The run owns its deadline, snapshots, trace and final output. Candidate attempts
  get separate EDA directories on local disk. Retain enough evidence before any
  temporary-directory cleanup; never delete the only copy of a failure log.
- The outer worker supervisor owns hard cancellation. Execution backends must
  participate in that lifecycle and report whether descendants actually stopped.
  Normal completion, timeout and service shutdown all need cleanup evidence.
- Runtime knowledge is read-only during a solve. Candidate failures stay with
  their run. Developers can later curate verified reusable lessons; no automatic
  mutation of shared skills or a global developer bug queue from every candidate.
- A selected answer and a verified answer are different states. Preserve the
  current strict archive-selection checks; introduce an explicit unverified
  publication path rather than weakening them to accept any nonempty candidate.

## Target layout and tests

```text
agent/                 # solving core, model clients, contracts and run state
  models/
  tools/               # core capabilities and native execution
adapter/               # optional platform/development integration
serve/                 # official service boundary and worker lifecycle
skill/                 # curated competition knowledge and runtime skills
.agents/skills/        # repository coding-agent procedures
tests/
  unit/                # module behavior with controlled dependencies
  contract/            # externally visible and cross-component contracts
  integration/         # component wiring and lifecycle
  fixtures/            # small, redistributable test-only inputs
examples/              # runnable RTL/testbench/constraint examples
scripts/               # development, evaluation and incident review commands
docs/                  # architecture, guides and historical evidence
```

Keep `Dockerfile`, `run.sh`, `run_baseline.sh` and the official baseline at the
root. Retain existing model/report locations until a delivery-specific change
maps them to official packaging. No `src/` conversion or test framework change is
needed to establish these boundaries.

Software tests belong under `tests/`; RTL testbenches are inputs to verification,
not Python test modules. Public examples belong in `examples/`, private evaluation
datasets outside production packages. Identify live API, real Vivado, GUI and
platform requirements separately from unit/contract/integration scope.
Test-discovery changes must inventory every existing test, including unmerged
local additions. Report each removed or split test and its replacement coverage.

## Decisions and alternatives

- Keep the existing root packages: this preserves official entry paths and limits
  migration to meaningful ownership changes rather than adding packaging work.
- Keep core tools with the agent and inject platform execution. Keeping everything
  under `adapter/` makes removal of a development backend remove contest logic;
  putting all platform branches in the runtime makes backend replacement invasive.
- Keep host-controlled verification initially. It fits the existing bounded loop
  and permits model comparisons without assuming reliable native tool selection.
- Keep coding skills separate from runtime knowledge. Loading the development
  library into the model exposes Git/maintenance instructions and wastes context.
- Reuse the existing remote test migration after review. Repeating it independently
  would increase conflicts without adding coverage.

The review should trace both one successful request and one timed-out request
across these owners, and check that replacing the model endpoint or Windows bridge
does not change solving policy. Migration acceptance is specified separately so
that a design document cannot stand in for working code or measured tool results.
