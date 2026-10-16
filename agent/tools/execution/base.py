"""Small execution boundary shared by native and later platform implementations."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class ProcessResult:
    returncode: int | None
    timed_out: bool
    elapsed_s: float
    log: str
    cleanup_error: str | None = None


class CommandExecutor(Protocol):
    def __call__(self, argv: list[str], *, cwd: Path, log: Path,
                 timeout: float) -> ProcessResult: ...
