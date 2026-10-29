"""Keep the submission API alive without starting or restarting inference."""

import argparse
import contextlib
import fcntl
import json
import math
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

from serve.processes import enable_subreaper


ROOT = Path(__file__).resolve().parents[1]


def identity(pid):
    """A PID alone may refer to a different process after a restart."""
    try:
        fields = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()
        return fields[19] if fields[0] != "Z" else None
    except (OSError, IndexError):
        return None


def read_state(directory):
    try:
        value = json.loads((directory / "process.json").read_text())
        if (type(value["pid"]) is int and value["pid"] > 1
                and identity(value["pid"]) == value["start_time"]):
            return value
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


@contextlib.contextmanager
def lock(path, *, blocking=True):
    with path.open("a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        yield


def health(port, token):
    # The platform exports outbound proxies, even for programs using loopback.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request(f"http://127.0.0.1:{port}/v1/health",
                                    headers={"Authorization": "Bearer " + token})
    try:
        with opener.open(request, timeout=1) as response:
            value = json.loads(response.read(65537))
        if not isinstance(value, dict):
            return False
        measured = value.get("vram_gb")
        return (value.get("ready") is True and value.get("track") == "rtl"
                and isinstance(value.get("model"), str) and bool(value["model"])
                and type(measured) in (int, float) and math.isfinite(measured)
                and 0 < measured <= 32)
    except (OSError, ValueError, TypeError, urllib.error.URLError):
        return False


def own_children():
    # With PR_SET_CHILD_SUBREAPER, a crashed API's detached workers are adopted
    # here. They must retire before a replacement API can accept another task.
    path = Path(f"/proc/self/task/{os.getpid()}/children")
    return [int(pid) for pid in path.read_text().split()]


def retire_children(*, grace_s=12, timeout_s=14):
    started = time.monotonic()
    deadline = started + grace_s
    hard_deadline = started + timeout_s
    while True:
        children = own_children()
        if not children:
            return True
        if time.monotonic() >= hard_deadline:
            return False
        sig = signal.SIGTERM if time.monotonic() < deadline else signal.SIGKILL
        for pid in children:
            try:
                if os.getpgid(pid) == pid:
                    os.killpg(pid, sig)
                else:
                    os.kill(pid, sig)
            except ProcessLookupError:
                pass
        for pid in children:
            try:
                os.waitpid(pid, os.WNOHANG)
            except ChildProcessError:
                pass
        time.sleep(0.05)


def run(directory, port):
    with lock(directory / "supervisor.lock", blocking=False):
        enable_subreaper()
        stopping = threading.Event()
        signal.signal(signal.SIGTERM, lambda *_: stopping.set())
        signal.signal(signal.SIGINT, lambda *_: stopping.set())
        state = {"pid": os.getpid(), "start_time": identity(os.getpid()),
                 "port": port, "source": str(ROOT), "child_pid": None}

        def publish():
            temporary = directory / "process.json.tmp"
            temporary.write_text(json.dumps(state))
            temporary.replace(directory / "process.json")

        def cleanup():
            if not retire_children():
                # Preserve a stop condition across supervisor exits. A failed
                # cleanup must never automatically start another solving API.
                (directory / "cleanup.failed").write_text(
                    json.dumps({"reason": "child_cleanup_not_confirmed", "children": [
                        {"pid": pid, "start_time": identity(pid)} for pid in own_children()]}))
                raise ValueError("Child cleanup failed; automatic API restart is blocked")

        try:
            while not stopping.is_set():
                child = subprocess.Popen(
                    [sys.executable, "-B", "-m", "serve.api", "--port", str(port)],
                    cwd=ROOT, stdin=subprocess.DEVNULL, start_new_session=True)
                state["child_pid"] = child.pid
                publish()
                print(f"Submission API started on 127.0.0.1:{port} (pid {child.pid})", flush=True)
                while child.poll() is None and not stopping.wait(0.1):
                    pass
                cleanup()
                child.poll()
                state["child_pid"] = None
                publish()
                if not stopping.is_set():
                    # Leave margin within the two-second restart bound for
                    # exit detection, spawning and publishing the new PID.
                    print("Submission API exited; restarting in 1 second", flush=True)
                    stopping.wait(1)
        finally:
            if not (directory / "cleanup.failed").exists():
                cleanup()
            (directory / "process.json").unlink(missing_ok=True)


def stop(directory):
    state = read_state(directory)
    if state is None:
        return True
    os.kill(state["pid"], signal.SIGTERM)
    deadline = time.monotonic() + 17
    while read_state(directory) is not None and time.monotonic() < deadline:
        time.sleep(0.05)
    return read_state(directory) is None


def start(directory, port, timeout):
    if (directory / "cleanup.failed").exists():
        raise ValueError("A previous child cleanup failed; inspect cleanup.failed before restarting")
    token = os.environ.get("FPGACHINA_TOKEN", "")
    if not token or any(c.isspace() for c in token) or not token.isascii():
        raise ValueError("Set FPGACHINA_TOKEN to the issued token before starting")
    state = read_state(directory)
    if state is not None:
        if state.get("source") != str(ROOT):
            raise ValueError("This port is managed from a different source directory")
        if not health(port, token):
            raise ValueError("Existing API is not ready with this token; inspect status and logs")
        print(f"Submission API already ready on 127.0.0.1:{port}")
        return
    # Refuse to attach a watchdog to an unrelated listener or report its health
    # as success. Repeated starts are serialized by operation.lock below.
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            raise ValueError(f"Port {port} is occupied by an unmanaged service") from None
    log = directory / "serve_api.log"
    with log.open("ab") as stream:
        process = subprocess.Popen(
            [sys.executable, "-B", "-m", "serve.supervisor", "_run", "--port", str(port),
             "--state-root", str(directory)], cwd=ROOT, stdin=subprocess.DEVNULL,
            stdout=stream, stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + timeout
    while process.poll() is None and time.monotonic() < deadline:
        state = read_state(directory)
        if (state is not None and state["pid"] == process.pid
                and identity(state.get("child_pid")) is not None and health(port, token)):
            print(f"Submission API ready on 127.0.0.1:{port}; log: {log}")
            return
        time.sleep(0.1)
    # A failed start must not leave an endless restart loop in the background.
    if process.poll() is None:
        process.terminate()
        process.wait(timeout=17)
    raise ValueError(f"Submission API did not become ready; inspect {log}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("start", "stop", "status", "_run"))
    parser.add_argument("--port", type=int, default=os.environ.get("API_PORT", "7860"))
    parser.add_argument("--state-root", type=Path)
    parser.add_argument("--startup-timeout", type=float,
                        default=os.environ.get("API_START_TIMEOUT_S", "30"))
    args = parser.parse_args(argv)
    if (not sys.platform.startswith("linux") or not 1024 <= args.port <= 65535
            or not math.isfinite(args.startup_timeout) or args.startup_timeout <= 0):
        parser.error("Requires Linux, port 1024..65535 and a positive finite startup timeout")
    directory = (args.state_root or Path(os.environ.get("AGENT_TMP", "/var/tmp/fodex"))
                 / f"run_api_{args.port}").resolve()
    os.umask(0o077)
    directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    try:
        if args.action == "_run":
            run(directory, args.port)
        elif args.action == "status":
            if (directory / "cleanup.failed").exists():
                print("Submission API blocked: previous child cleanup was not confirmed")
                return 1
            state = read_state(directory)
            if state is None:
                print("Submission API stopped")
                return 1
            ready = health(args.port, os.environ.get("FPGACHINA_TOKEN", ""))
            print(json.dumps({**state, "ready": ready, "log": str(directory / "serve_api.log")}))
            return 0 if ready else 1
        else:
            with lock(directory / "operation.lock"):
                if args.action == "start":
                    start(directory, args.port, args.startup_timeout)
                elif not stop(directory) or (directory / "cleanup.failed").exists():
                    raise ValueError("Submission API has not stopped; inspect its log")
                else:
                    print("Submission API stopped")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        # Do not include supplied credentials, request bodies or environments.
        print(f"run_api.sh: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
