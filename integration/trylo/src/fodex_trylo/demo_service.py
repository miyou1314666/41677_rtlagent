"""Independent Windows gateway + dispatcher lifetime; no MCP or UI ownership."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import secrets
import sys
import threading
import time

from fodex_trylo.setup_support import connector_config, state_root, write_json


def settings_digest(settings: dict) -> str:
    return hashlib.sha256(json.dumps(settings, sort_keys=True).encode("utf-8")).hexdigest()


def serve(workspace: Path, settings: dict, key: str, *, ready=lambda data: None,
          allow_http_fixture=False, backend_name="windows"):
    from fodex_trylo.api_gateway import create_server
    from fodex_trylo.config import Config
    from fodex_trylo.locking import file_lock
    from fodex_trylo.worker import dispatch
    root = state_root(workspace)
    root.mkdir(parents=True, exist_ok=True)
    with file_lock(root / "session.lock"):
        token = secrets.token_urlsafe(32)
        gateway = create_server({"upstream_base_url": settings["url"], "model": settings["model"],
                                 "compatibility": settings["compatibility"], "network_mode": "direct",
                                 "listen_port": 0}, key, allow_http_fixture=allow_http_fixture, local_token=token)
        configuration = connector_config(settings, workspace, Path(settings["python"]),
                                         endpoint=f"http://127.0.0.1:{gateway.server_port}/v1")
        configuration["backend"] = backend_name
        write_json(root / "connector.json", configuration)
        config = Config.load(root / "connector.json")
        config.runtime_root.mkdir(parents=True, exist_ok=True)
        (config.runtime_root / "dispatcher.stop").unlink(missing_ok=True)
        os.environ["LLM_API_KEY"] = token
        os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
        failures = []

        def worker():
            try:
                dispatch(config, persistent=True)
            except Exception as error:
                failures.append(type(error).__name__)

        gateway_thread = threading.Thread(target=gateway.serve_forever, daemon=True)
        worker_thread = threading.Thread(target=worker, daemon=True)
        gateway_thread.start()
        worker_thread.start()
        try:
            deadline = time.monotonic() + 12
            from fodex_trylo.dispatcher_process import dispatcher_status
            while time.monotonic() < deadline:
                status = dispatcher_status(config.runtime_root)
                if status["dispatcher_ready"]:
                    break
                if not worker_thread.is_alive():
                    raise RuntimeError("Dispatcher did not start; inspect interrupted jobs or cleanup markers")
                time.sleep(0.05)
            else:
                raise RuntimeError("Dispatcher readiness timed out")
            record = {"pid": os.getpid(), "settings_digest": settings_digest(settings),
                      "gateway_port": gateway.server_port, "credential_loaded": True,
                      "started_epoch": time.time(), "workspace": str(workspace)}
            write_json(root / "session.json", record)
            ready({"session_ready": True, "pid": os.getpid(), "config": str(config.path)})
            worker_thread.join()
            if failures:
                raise RuntimeError("Dispatcher exited unexpectedly")
        finally:
            (config.runtime_root / "dispatcher.stop").touch()
            gateway.shutdown()
            gateway.server_close()
            gateway_thread.join(timeout=3)
            worker_thread.join(timeout=5)
            os.environ.pop("LLM_API_KEY", None)
            (root / "session.json").unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", type=Path, required=True)
    arguments = parser.parse_args()
    root = state_root(arguments.workspace)
    key = ""
    try:
        settings = json.loads((root / "settings.json").read_text(encoding="utf-8"))
        key = sys.stdin.readline(4096).strip()
        if not key or len(key) > 4000 or any(not 33 <= ord(c) <= 126 for c in key):
            raise ValueError("Invalid credential")
        serve(arguments.workspace, settings, key,
              ready=lambda data: print(json.dumps(data), flush=True))
    except Exception as error:
        # Only a type is emitted; provider responses, credentials and locals stay out of logs.
        print(type(error).__name__, file=sys.stderr, flush=True)
        print(json.dumps({"session_ready": False, "error_type": type(error).__name__}), flush=True)
        return 1
    finally:
        key = ""
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
