"""Windows loopback model adapter; credentials stay in the owning service memory."""
from __future__ import annotations

import copy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import re
import urllib.error
import urllib.parse
import urllib.request
import zlib
import hmac


def translate_request(payload: dict, model: str) -> dict:
    if not isinstance(payload, dict) or payload.get("model") != model:
        raise ValueError("Request model does not match configured upstream model")
    value = copy.deepcopy(payload)
    budget = value.pop("reasoning_budget_tokens", None)
    value.pop("thinking_budget", None)
    value.pop("thinking_budget_tokens", None)
    if budget is not None and (type(budget) is not int or budget < 0):
        raise ValueError("Invalid reasoning budget")
    value.pop("reasoning_effort", None)
    kwargs = value.pop("chat_template_kwargs", {})
    if not isinstance(kwargs, dict):
        raise ValueError("Invalid chat template settings")
    kwargs.pop("reasoning_effort", None)
    if "enable_thinking" in kwargs:
        value["enable_thinking"] = kwargs.pop("enable_thinking")
    if kwargs:
        value["chat_template_kwargs"] = kwargs
    if budget == 0:
        value["enable_thinking"] = False
    elif budget is not None:
        value["enable_thinking"] = True
        value["thinking_budget"] = budget
    return value


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, *args, **kwargs):
        return None


def safe_provider_error(raw: bytes, key: str) -> dict:
    """Retain actionable API diagnostics while stripping the actual credential."""
    if raw.startswith(b"\x1f\x8b"):
        try:
            raw = zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(raw, 65536)
        except zlib.error:
            return {"provider_error": {"message": "Unreadable compressed upstream error"}}
    try:
        value = json.loads(raw)
        error = value.get("error", value) if isinstance(value, dict) else value
        if isinstance(error, str):
            error = {"message": error}
    except ValueError:
        error = {"message": re.sub(r"<[^>]*>", " ", raw.decode("utf-8", errors="replace"))}
    safe = {}
    if isinstance(error, dict):
        for name in ("code", "type", "param", "message"):
            text = error.get(name)
            if isinstance(text, str):
                text = text.replace(key, "[REDACTED]")
                text = re.sub(r"(?i)Bearer\s+[^\s\"']+", "Bearer [REDACTED]", text)
                text = re.sub(r"sk-[A-Za-z0-9_-]+", "[REDACTED]", text)
                if text and text != "[REDACTED]":
                    safe[name] = text[:500]
    return {"provider_error": safe} if safe else {}


def create_server(settings: dict, key: str, *, allow_http_fixture: bool = False,
                  local_token: str | None = None):
    url = urllib.parse.urlsplit(settings["upstream_base_url"])
    if url.username or url.password or url.query or url.fragment or (
            url.scheme != "https" and not (allow_http_fixture and url.hostname == "127.0.0.1")):
        raise ValueError("Upstream must use HTTPS without embedded credentials")
    if settings.get("compatibility") not in ("qwen_budget", "openai") or settings.get("network_mode") != "direct":
        raise ValueError("Select an explicit compatibility mode and direct network policy")
    if not key or len(key) > 4000 or any(not 33 <= ord(character) <= 126 for character in key):
        raise ValueError("An in-memory API key is required")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    status = {"upstream_verified": False, "last_upstream_status": None}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def reply(self, status, value):
            body = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self.reply(200, {"gateway_ready": True, "credential_loaded": True,
                                 "model": settings["model"], "compatibility": "qwen_budget",
                                 **status})
            else:
                self.reply(404, {"error": "unknown_path"})

        def do_POST(self):
            if local_token is not None and not hmac.compare_digest(
                    self.headers.get("Authorization", ""), "Bearer " + local_token):
                self.close_connection = True
                self.reply(401, {"error": "unauthorized"})
                return
            if self.headers.get("Origin") is not None or self.headers.get("Sec-Fetch-Site") is not None:
                self.close_connection = True
                self.reply(403, {"error": "browser_requests_not_supported"})
                return
            if self.path != "/v1/chat/completions":
                self.reply(404, {"error": "unknown_path"})
                return
            if self.headers.get("Content-Type", "").split(";", 1)[0].strip() != "application/json":
                self.close_connection = True
                self.reply(415, {"error": "application_json_required"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 2_000_000:
                    raise ValueError("Invalid body length")
                payload = json.loads(self.rfile.read(size))
                if settings["compatibility"] == "qwen_budget":
                    payload = translate_request(payload, settings["model"])
                elif not isinstance(payload, dict) or payload.get("model") != settings["model"]:
                    raise ValueError("Request model does not match configured upstream model")
            except (ValueError, TypeError):
                self.close_connection = True
                self.reply(400, {"error": "invalid_model_request"})
                return
            request = urllib.request.Request(settings["upstream_base_url"].rstrip("/") + "/chat/completions",
                data=json.dumps(payload).encode(), headers={"Authorization": "Bearer " + key,
                    "Content-Type": "application/json", "User-Agent": "FodexTrylo/0.1"})
            try:
                response = opener.open(request, timeout=settings.get("request_timeout_s", 900))
            except urllib.error.HTTPError as error:
                code = error.code
                status["last_upstream_status"] = code
                details = safe_provider_error(error.read(65536), key)
                error.close()
                self.reply(code, {"error": "upstream_http_error", "status": code, **details})
                return
            except Exception:
                self.reply(502, {"error": "upstream_connection_failed"})
                return
            try:
                with response:
                    status["last_upstream_status"] = response.status
                    self.send_response(response.status)
                    self.send_header("Content-Type", response.headers.get("Content-Type", "application/json"))
                    self.send_header("Connection", "close")
                    self.end_headers()
                    self.close_connection = True
                    # read1 preserves SSE latency instead of waiting for a full 64 KiB buffer.
                    while chunk := response.read1(65536):
                        status["upstream_verified"] = response.status == 200
                        self.wfile.write(chunk)
                        self.wfile.flush()
            except (OSError, TimeoutError):
                self.close_connection = True

    server = ThreadingHTTPServer(("127.0.0.1", settings["listen_port"]), Handler)
    server.daemon_threads = True
    return server
