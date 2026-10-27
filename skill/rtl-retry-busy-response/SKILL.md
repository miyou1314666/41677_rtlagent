---
name: rtl-retry-busy-response
description: Apply the single-busy completed-response recipe only to captured limits and the specified cancel/response/idle contract, without a separate WAIT/GAP phase.
---

# rtl-retry-busy-response

Audience: the competition RTL agent during generation or candidate-owned repair.

## Model Instructions

The following single-busy branch recipe and code fragments apply only when no
separate WAIT/GAP phase is required. They do not replace the phase rules above.
Use exactly one clocked process for controller state and every public registered
output; do not add an output-maintenance process, continuous self-assignment or
mirror counter. The following branch recipe applies to captured transaction
limits, cancel-before-response priority and ignored idle responses. For a
different explicit contract, preserve its limit sampling and event priority.
Let `attempts_used` be the used-attempt counter itself. On reset
clear outputs to their specified values. Otherwise clear event pulses before
testing busy or start, including idle edges after completion. In idle, an accepted
start captures the per-operation limits required by the task, sets busy, records one used
attempt, assigns `success_out <= 0`, and pulses the initial attempt. While busy, use only those saved limits
and apply cancel before completed success before completed failure; never compare
the active transaction against live limit inputs. If a failed attempt has
`attempts_used <= latched_max_retries`, increment
once and pulse the next attempt; otherwise clear busy and pulse done. This permits
exactly `1+R` attempts, including one for `R=0`. Retain only the state the
problem explicitly says to retain: a requirement to retain `attempts_used` does
not retain `wait_count`. On retry and every terminal branch, assign `wait_count`
and result state exactly as specified; in particular, an explicit failed-bound
reset to zero must not inherit the prior waiting value. Ignore start while busy
and ignore cancel/completion while idle.
When both limits are specified as fixed for a transaction, accepted start
latches both `max_retries` and `timeout_limit`.
Do not initialize `attempts_used` to the total allowance `1+R`. For an issued
count starting at one, `attempts_used <= R` permits another attempt after failure;
`attempts_used <= 1+R` permits one too many. Size counts for the full range,
including `1+R`, and capture only limits the task requires to remain fixed.
For R=0, first failure ends at used=1; for R=1, it issues one retry at used=2.
Use the direct shape `always_ff @(posedge clk)` with synchronous reset, then default
both pulses low and branch on `!busy`: accepted start; else `cancel`; else completed
success; else completed failure. Assign the public registers directly in that one
process. Do not use `always_comb`, `next_state`, continuous output aliases or
self-assignments for this controller. This recipe assumes the stated synchronous
reset, captured limits and priority contract; adapt them to the original task
when it specifies different behavior.
The outer non-reset branch must test `!busy` before cancel/response/timeout so idle
ignores all three. Give timeout the same retry-versus-bound decision and state
updates as a failed response; do not make every timeout immediately pulse done.
The ANSI `output logic` entries already declare the retained variables: never
redeclare `busy`, `attempts_used`, `wait_count`, or `success_out` in the module
body. Do not introduce `state_t`, `current_*` shadows, or trailing assignments
such as `wait_count <= current_wait_count` or `busy <= (state == BUSY)`; those
sample the old shadow state and can override the branch result on the same edge.

Concrete update example for a two-bit captured retry limit and a three-bit
public used-attempt counter. Place each fragment in its labelled branch of the
single clocked owner described above; these fragments are not a complete module.
Adapt widths, reset, priorities and limit sampling only from the task contract.

```systemverilog
// retained flip-flop state; match the input width
logic [1:0] max_retries_latched;

// first statements inside the non-reset `else begin`
attempt_pulse <= 1'b0;
done_pulse    <= 1'b0;

// accepted start
max_retries_latched <= max_retries;
attempts_used       <= 3'd1;

// completed failure while busy
if (attempts_used <= max_retries_latched) begin
    attempts_used <= attempts_used + 3'd1;
    attempt_pulse <= 1'b1;
end else begin
    busy       <= 1'b0;
    done_pulse <= 1'b1;
end
```
Removing a holding must not admit start.

## Maintainer Reference

Routing and dependencies are declared in [the domain catalog](../domain-skills.json).
The host loads this body only after a relevant feature match or an explicit
knowledge dependency. Original task requirements take precedence over any
conditional example. This section is excluded from model context.
