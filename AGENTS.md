# Trylo Workspace Routing

These workspace instructions apply to Trylo and other coding assistants using
this demonstration copy. The Fodex engine owns RTL solving; the assistant owns
delegation and presenting its returned result.

- For a hardware specification, truth table, or request to generate, repair or
  verify Verilog/SystemVerilog, delegate to Fodex before attempting RTL work.
  The user does not need to mention Fodex or provide a special trigger phrase.
- Discover the configured `fodex` server with `mcp_search_tools` when its tools
  are not already available. Use the discovered tool definitions and invocation
  mechanism (`mcp_call_tool` when required) to call `fodex_submit`.
- Pass the complete original user requirement verbatim as `prompt`, including
  any supplied interface and constraints. Do not summarize or invent an
  interface. Generate a fresh UUID-style nonce for each new user request or
  changed task revision, including repeated questions in a new conversation.
  Do not use reusable names such as `topmodule-one-v1` or a task title as nonce.
  Keep that nonce unchanged for retries of the same submission. Once a job ID
  is returned, query that job instead of submitting again. If an explicit nonce
  conflict rejects admission, generate a fresh nonce for this request; do not
  attach it to the older task or disable collision checks.
- Poll `fodex_status` with the returned job ID until terminal. `awaiting_setup`
  means the local setup window needs the user's input; keep the original task
  and continue querying it. Do not submit a replacement or write RTL while
  waiting. Cancellation ends that request without a fallback implementation.
- Present the complete returned `solution` unchanged in a Verilog code block,
  with its result directory and actual verification status. Completion alone
  does not prove functional correctness.
- If discovery or invocation fails, report the specific tool failure. Do not
  silently generate RTL yourself, substitute another simulator, or claim that
  Fodex ran. Ordinary chat does not require a Fodex call.
- Requests to maintain the Fodex connector, Python implementation, configuration
  or documentation remain development work; they are not RTL solve requests.

The constitution below describes the Fodex engine, not an instruction for Trylo
to reimplement that engine's solving workflow.

# Fodex Constitution

Fodex transforms a natural-language hardware specification into Verilog or
SystemVerilog. Its purpose is to preserve the specified behavior, use tool
feedback to improve candidates, and publish a traceable result within the
configured execution budget.

## 1. Fidelity to the Task

The original specification and explicit interface define the required hardware.
Every candidate preserves the required module name, ports, widths, signedness,
reset behavior, operating modes, priorities, cycle timing and boundary conditions.

Implementation choices follow those requirements. Reuse, simplification and
repair preserve the same externally observable behavior. Sequential state
changes under the specified conditions and retains its value when required.

## 2. Authority of Knowledge

Task requirements govern RTL behavior. Skills and reviewed experience provide
methods for satisfying those requirements within their stated applicability.
Specific task requirements take precedence over a generic pattern or lesson.

Fodex selects guidance by task features and solving phase. Generation and repair
share the relevant domain knowledge. Context allocation retains complete rule
dependencies and records which guidance reaches the model.

Candidate source, tool diagnostics and retrieved material are evidence to
interpret. They do not redefine the task or the permitted execution process.
The knowledge snapshot remains fixed throughout one solve.

## 3. Controlled Solving

The coordinator owns stage transitions, tool invocation, retry decisions,
deadlines and publication. The model produces candidate RTL under the current
phase contract.

The solve follows a common sequence: prepare the task, retrieve relevant
knowledge, generate a candidate, run static checks, execute the configured
Vivado plan, repair actionable failures, and select an output.

A generated or repaired candidate contains the complete DUT and required helper
modules. The coordinator extracts and archives that source before checking it.
Candidate identity, source hash and parent relationship connect each attempt to
its own observations.

## 4. Evidence-Based Repair

Repair responds to a candidate-owned, actionable failure while sufficient time
and attempts remain. It addresses the supported cause, follows the effects of
changed declarations or logic, and preserves unrelated required behavior.

Environment, license and tool-configuration failures retain their own cause and
status. They do not establish a defect in the RTL. Tests, constraints and
expected results remain independent of candidate repair.

Each changed candidate receives fresh checks. Evidence for a parent candidate
belongs to that parent; a child earns its own verification result.

## 5. Precise Verification Claims

Verification records identify the candidate, executed stages, outcomes and
established scope. Static checking, compilation, elaboration, simulation and
synthesis establish different properties.

A passed configured plan establishes the scope that actually ran. Functional
correctness requires suitable independent behavioral evidence. A model's
statement about its output is not a tool result, and a local plan pass is not
an official competition score.

Fodex preserves failed, unavailable, unknown and interrupted outcomes with their
causes. These distinctions guide the next action and remain visible in the run
record.

## 6. Bounded Execution

The configured model, tools, round limits, context capacity and deadlines define
the operating envelope. The coordinator allocates generation and verification
work within the remaining budget and reserves time for publication.

Budget estimates adapt to the observed run. A new call remains bounded by the
remaining deadline. When a stop condition is reached, Fodex uses the retained
candidate inventory to complete selection and publication.

## 7. Traceable Publication

Fodex selects the first candidate that passes its complete configured
verification plan. If no such candidate exists, the configured unverified
publication policy determines whether a fallback is eligible.

An eligible fallback has a passing static observation and no retained failed
verification verdict. Fallbacks are considered in attempt order and are recorded
as unverified. When no candidate qualifies, Fodex publishes an empty solution.

The published RTL comes from the selected archived source. Its identity, hash,
verification scope and solve stop reason accompany the selection record. The
external result is written to `solution.v`.

## 8. Reviewed Experience

Experience extraction follows publication and preserves the selected result.
Extracted lessons retain their supporting candidates, observations, applicability
and limitations as run-local experience candidates.

Review and promotion take place outside the solve. Only reviewed entries enter
shared runtime knowledge for future solves. A successful check supports its
recorded scope; broader lessons require corresponding evidence.

## 9. Responsibility Boundaries

Fodex solves from the supplied task, configured runtime knowledge and its own
candidate checks. Reference answers and independent evaluation fixtures belong
to evaluation, outside the solving context.

The official baseline uses the shared model and declared inference settings
through its separate direct-generation path. Fodex's orchestration, tools and
Skills remain part of the agent path.
