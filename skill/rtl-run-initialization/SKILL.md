---
name: rtl-run-initialization
description: Create the current solver's initial SolveState, freeze the configured experience snapshot, and block invalid problem, verifier, knowledge, or time inputs before decomposition.
---

# RTL Run Initialization

Audience: the competition RTL agent at the first stage of one solve. The host
executes this stage; it is not a model prompt.

## Current Inputs and Checks

The runtime receives the problem text, optional explicit interface, an already
created run archive, `Limits`, model and verifier objects, the verifier identity,
the Skill switch, the unverified-publication flag and configured knowledge
catalog paths.

Before decomposition, the host:

1. validates `Limits` when the runtime is constructed: one to four total rounds,
   a positive bounded deadline, a smaller nonnegative publication reserve and
   bounded output/context budgets;
2. validates the self-test mode and the Skill switch when the runtime is
   constructed;
3. checks at solve time that the problem is a nonempty string, the verifier
   identity is nonempty, the captured knowledge snapshot did not fail and the
   work deadline still has positive time;
4. freezes one catalog snapshot when Skills are enabled, or records a disabled
   empty snapshot when they are not.

Tool availability is not probed here. It is established by the configured
self-test or verification path later in the solve.

## Current SolveState

The host writes `state/solve-state.json` and updates it at later stage
boundaries. Initialization records:

- SHA-256 identities for the complete problem and optional interface, referring
  to their fields in `task.json`;
- monotonic hard/work deadlines, publication reserve and an audit timestamp;
- `rounds` mapped to `max_generation_attempts`, `rounds - 1` mapped to
  `max_repair_attempts`, and `rounds` mapped to `max_total_candidates`;
- guidance/context limits, `allow_unverified`, model identity/profile and the
  configured verifier identity;
- the declared superset of verifier stages
  `preflight/compile/elaborate/simulate/synthesize`;
- archive root, knowledge snapshot, empty attempt/observation histories,
  invoked Skills, retrieval IDs and initialization failures.

These fields describe current configuration and bookkeeping. They do not claim
that every declared verifier stage will run. The attempt-specific verification
plan chooses either the DUT-only path or the self-test path later.

The current state does not archive separate behavioral-evidence attachments and
does not record device, clock, XDC or language configuration in SolveState.
Those values must not be inferred from this stage.

## Result and Routing

Return `status = ready` when all solve-time checks pass. A knowledge failure,
empty problem, missing verifier identity or exhausted work budget produces
`status = blocked` with an `initialization_failures` entry. The current failure
kinds are `knowledge`, `input`, `configuration` and `deadline`.

`ready` routes to problem decomposition. Any other status follows the routing
fallback to candidate selection, which publishes the required empty result when
no eligible candidate exists.

The exact logical shape is shown in the
[SolveState handoff](references/handoff.md). Later stages refresh histories and
remaining budget; saved monotonic values are meaningful only in the process that
created them.
