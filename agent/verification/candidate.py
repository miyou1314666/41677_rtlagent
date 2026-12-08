"""Public candidate-verification boundary for the solver."""

from pathlib import Path

from agent.tools.vivado import candidate as native_candidate
from agent.verification.base import ToolResult


def availability(**kwargs) -> ToolResult:
    return native_candidate.availability(**kwargs)


def verify_candidate(source: Path, *, top: str, timeout: float,
                     part: str = native_candidate.PART,
                     required_version: str = "2026.1", **kwargs) -> ToolResult:
    return native_candidate.verify_candidate(source, top=top, timeout=timeout,
                                             part=part, required_version=required_version,
                                             **kwargs)
