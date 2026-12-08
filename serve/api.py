"""Authenticated loopback HTTP API. Start with python3 -B -m serve.api."""

import argparse
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import time

from agent.models.chat import ChatClient
from agent.models.token_count import configured_token_counter
from serve.backend import BackendIdentity
from agent.bootstrap import verification_backend
import agent.config as runtime_config
from serve.health import Readiness
from serve.processes import enable_subreaper
from serve.service import ServiceConfig, ServiceError, SolveRequest, SolveService


def prepare_client(manifest, environment):
    """Validate the same client/tokenizer configuration used by task workers."""
    runtime_config.validate_official_environment(environment, manifest=manifest)
    if environment.get("LLM_BACKEND", "openai") != "openai":
        raise ValueError("The official HTTP service requires LLM_BACKEND=openai")
    runtime_config.limits_from_env(environment, manifest=manifest)
    client = ChatClient.from_env(environment=environment, generation=manifest.get("generation"))
    configured_token_counter(client, manifest["context"].get("tokenizer"),
                             root=runtime_config.MANIFEST_PATH.parent)
    return client


def create_server(config: ServiceConfig, service: SolveService, *, port: int = 7860):
    """An injectable transport; tests can bind port zero without a model or GPU."""
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.0"

        def handle_one_request(self):
            self.request_started = time.monotonic()
            self.response_deadline = None
            super().handle_one_request()

        def setup(self):
            super().setup()
            self.connection.settimeout(5)
            self.body_consumed = False

        def finish(self):
            try:
                super().finish()
            finally:
                # 例如鉴权失败时，客户端可能还没发完请求。直接断开可能让它收不到错误说明。
                # 先把错误回复发完，再清理还没读完的数据；最多等 0.1 秒、读 64 KiB。
                # 请求正文已经读完时不做这一步。
                if not self.body_consumed:
                    try:
                        self.connection.shutdown(socket.SHUT_WR)
                        end = time.monotonic() + 0.1
                        remaining = 64 * 1024
                        while remaining > 0:
                            budget = end - time.monotonic()
                            if budget <= 0:
                                break
                            self.connection.settimeout(budget)
                            chunk = self.connection.recv(min(8192, remaining))
                            if not chunk:
                                break
                            remaining -= len(chunk)
                    except OSError:
                        pass

        def log_message(self, format: str, *args: object) -> None:
            pass  # Never log Authorization headers or problem text.

        def reply(self, status: int, value: dict):
            raw = json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
            try:
                if self.response_deadline is not None:
                    self.connection.settimeout(max(0.001, self.response_deadline - time.monotonic()))
                self.send_response(status)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
            except (BrokenPipeError, ConnectionResetError, TimeoutError):
                pass

        def authenticated(self):
            supplied = self.headers.get("Authorization", "").encode("utf-8")
            expected = ("Bearer " + config.token).encode("utf-8")
            if not hmac.compare_digest(supplied, expected):
                self.reply(401, {"error": "unauthorized"})
                return False
            return True

        def reject_method(self):
            if not self.authenticated():
                return
            self.reply(405, {"error": "method_not_allowed"})

        do_PUT = do_DELETE = do_PATCH = reject_method

        def do_GET(self):
            if not self.authenticated():
                return
            if self.path == "/v1/health":
                self.reply(200, service.health())
            elif self.path.startswith("/v1/jobs/"):
                try:
                    self.reply(200, service.get_job(self.path[len("/v1/jobs/"):]))
                except ServiceError as exc:
                    self.reply(exc.status, {"error": exc.code})
            else:
                self.reply(404, {"error": "not_found"})

        def do_POST(self):
            if not self.authenticated():
                return
            if self.path != "/v1/solve":
                self.reply(404, {"error": "not_found"})
                return
            if self.headers.get("Transfer-Encoding"):
                self.reply(400, {"error": "unsupported_transfer_encoding"})
                return
            if self.headers.get_content_type() != "application/json":
                self.reply(415, {"error": "json_required"})
                return
            try:
                if len(self.headers.get_all("Content-Length", [])) != 1:
                    raise ServiceError(400, "content_length_required")
                length = int(self.headers["Content-Length"])
                if length <= 0 or length > config.max_body_bytes:
                    raise ServiceError(413, "request_too_large")
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise ServiceError(400, "incomplete_body")
                self.body_consumed = True
                request = SolveRequest.parse(json.loads(raw), max_deadline_s=config.max_deadline_s,
                                             default_deadline_s=config.default_deadline_s)
                response = service.submit(request, started_at=self.request_started)
            except ServiceError as exc:
                self.reply(exc.status, {"error": exc.code})
            except (ValueError, UnicodeError, TimeoutError):
                self.reply(400, {"error": "invalid_json_or_body"})
            except Exception:
                self.reply(500, {"error": "internal_error"})
            else:
                self.reply(202, response)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.daemon_threads = False
    return server


def main(argv=None):
    manifest = runtime_config.load_manifest()
    environment = runtime_config.resolve_environment(manifest=manifest)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=7860)
    parser.add_argument("--work-root", type=Path,
                        default=Path(os.environ.get("AGENT_TMP", "/var/tmp/fodex")) / "service")
    parser.add_argument("--telemetry-file", type=Path)
    parser.add_argument("--response-reserve-s", type=float,
                        default=os.environ.get("FODEX_RESPONSE_RESERVE_S", "1"),
                        help="Reserve for response assembly and transport; deployment-tunable")
    parser.add_argument("--max-deadline-s", type=float,
                        default=environment.get("FODEX_MAX_DEADLINE_S", environment["AGENT_DEADLINE_S"]),
                        help="Accepted task deadline ceiling, 2..3600 seconds; "
                             "default: FODEX_MAX_DEADLINE_S, AGENT_DEADLINE_S, then manifest")
    args = parser.parse_args(argv)
    if os.name != "posix":
        parser.error("The managed HTTP service requires Linux/WSL; standalone CLI also supports Windows")
    try:
        environment["NO_PROXY"] = "127.0.0.1,localhost,::1," + environment.get("NO_PROXY", environment.get("no_proxy", ""))
        environment["no_proxy"] = environment["NO_PROXY"]
        client = prepare_client(manifest, environment)
        environment["FODEX_OFFICIAL_RUN"] = "1"
        enable_subreaper()
        config = ServiceConfig(args.work_root, client.name, os.environ.get("FPGACHINA_TOKEN", ""),
                               environment, max_deadline_s=args.max_deadline_s,
                               response_reserve_s=args.response_reserve_s)
        availability, _, _ = verification_backend(freeze=True)
        service = SolveService(config, health_provider=Readiness(
            client, args.telemetry_file, availability=availability,
            identity=BackendIdentity.from_manifest(manifest, environment)))
        server = create_server(config, service, port=args.port)
    except ValueError as exc:
        parser.error(str(exc))
    print(f"RTL service listening on 127.0.0.1:{server.server_port}", flush=True)

    def stop(signum, frame):
        raise KeyboardInterrupt

    previous_term = signal.signal(signal.SIGTERM, stop)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        service.shutdown()
        server.server_close()
        signal.signal(signal.SIGTERM, previous_term)


if __name__ == "__main__":
    main()
