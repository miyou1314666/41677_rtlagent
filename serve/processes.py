"""Linux child adoption and group-scoped reaping for the HTTP supervisor."""

import ctypes
import os
import sys
import time


def enable_subreaper():
    if not sys.platform.startswith("linux"):
        raise ValueError("The managed service requires Linux child-subreaper support")
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
        raise ValueError(f"Cannot enable child subreaper: errno {ctypes.get_errno()}")


def reap_group(group: int, *, deadline: float) -> str | None:
    """Never wait for another job, model service or unrelated subprocess."""
    while True:
        try:
            pid, _ = os.waitpid(-group, os.WNOHANG)
        except ChildProcessError:
            return None
        except OSError:
            return "Could not reap adopted process-group children"
        if pid:
            continue
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return "Process-group children could not be reaped before deadline"
        time.sleep(min(0.01, remaining))
