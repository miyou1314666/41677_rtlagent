"""Public candidate-verification boundary for the solver."""

from pathlib import Path

from agent.tools.vivado import candidate as native_candidate
from agent.verification.base import ToolResult


def availability() -> ToolResult:
    return native_candidate.availability()


def verify_candidate(source: Path, *, top: str, timeout: float) -> ToolResult:
    return native_candidate.verify_candidate(source, top=top, timeout=timeout)
