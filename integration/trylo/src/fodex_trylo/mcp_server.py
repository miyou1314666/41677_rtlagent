from mcp.server.fastmcp import FastMCP
from typing import Any

from fodex_trylo.service import Service


def create_server(service: Service) -> FastMCP:
    startup = None
    if service.config.backend == "windows" and service.config.auto_setup:
        from fodex_trylo.on_demand import StartupCoordinator
        startup = StartupCoordinator(service)
    server = FastMCP("Fodex Trylo", instructions=(
        "For RTL implementation requests and truth tables, use fodex_submit to "
        "delegate the complete original requirement to the external Fodex engine. "
        "Fodex owns generation, checking and repair; do not replace it with "
        "independent code generation or ModelSim/Icarus/VCS commands. "
        "Generate a fresh UUID-style nonce for every new request or changed revision; "
        "never use a reusable task name such as topmodule-one-v1. "
        "Reuse that nonce only for retries of the same submission. "
        "If the service needs credentials, the first fodex_submit opens the local setup window. "
        "Keep querying the returned job_id while status is awaiting_setup; never replace the original task. "
        "startup_cancelled means no engine task was submitted. "
        "Poll fodex_status until the existing job reaches a terminal state. "
        "fodex_status waits internally for up to 20 seconds by default. "
        "A running task may take hundreds of seconds; unchanged status is not a failed attempt. "
        "elapsed_since_submission_s includes queue time; last_engine_event is the last "
        "recorded event, not a live progress percentage. "
        "Call it again directly when next_action is call_fodex_status_again; "
        "never run PowerShell, shell sleep or a separate waiting process. "
        "When solution is non-empty, include its complete, unchanged contents in a "
        "verilog fenced code block in your final chat reply, together with the "
        "results_directory when available. Saving files or reporting a path alone "
        "does not replace displaying the returned code. Keep the archived files. "
        "Use the returned solution rather than writing a substitute implementation. "
        "When solution is empty or source_error is present, report that fact; "
        "do not invent code or claim success. "
        "Completed is a process state, not a correctness verdict. "
        "If publication_status is pending or failed, use solution_path and "
        "artifacts_directory; do not claim no files were saved. "
        "Mock results are transport demonstrations only."))

    @server.tool(structured_output=True)
    def fodex_health() -> dict[str, Any]:
        """Check connector configuration; engine readiness is separate."""
        return service.health()

    @server.tool(structured_output=True)
    def fodex_submit(prompt: str, nonce: str, deadline_s: int = 900,
                     title: str = "") -> dict[str, Any]:
        """Delegate a user's RTL problem or truth table to Fodex for generation and checks.

        Pass the complete original user requirement verbatim in prompt, including
        module name, ports and behavior. Do not extract, summarize or invent a
        separate interface. Fodex reads the interface from the original prompt.
        Do not independently write RTL or invoke another simulator.
        Use a fresh UUID-style nonce per new request or changed design revision,
        even when repeating a question in a new conversation. Never use a fixed
        task name as nonce. Reuse it only for retries of that same submission;
        after a job ID is returned, poll that job instead of submitting again.
        If an explicit nonce conflict rejects admission, use a fresh nonce.
        Use a short display title, then poll fodex_status for the returned job.
        """
        if startup is not None:
            return startup.submit(prompt, nonce, deadline_s, title)
        return service.submit(prompt, nonce, "", deadline_s, title)

    @server.tool(structured_output=True)
    async def fodex_status(job_id: str, wait_seconds: int = 20) -> dict[str, Any]:
        """Wait for and query the existing job without resampling or resubmitting RTL.

        Waiting is internal (default 20 seconds, range 0..25); 0 queries immediately.
        If still running, call this tool again directly with the same job_id.
        Never use PowerShell or shell sleep between calls. A successful tool call
        is not job completion: inspect terminal and status. A disconnected caller
        does not cancel the independent job. check_dispatcher means report the
        dispatcher issue, not submit a replacement task or keep waiting blindly.

        On termination, solution contains the archived RTL when available.
        Display the complete returned solution unchanged in a verilog code block
        in the final chat reply, as well as the results directory. If source_error
        is present, report it and inspect the archived file instead of inventing
        replacement RTL. Preserve the reported verification status.
        A pending archive does not mean code is missing: solution_path identifies
        the already saved source, and delivery_note explains archive status.
        """
        if startup is not None and startup.requests.find(job_id) is not None:
            return await startup.wait_status(job_id, wait_seconds)
        return await service.wait_status(job_id, wait_seconds)

    return server
