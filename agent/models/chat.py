"""OpenAI-compatible transport; no implicit endpoint, credentials or retries."""

from dataclasses import dataclass, field
import http.client
import json
import os
import math
import time
import io
import socket
from functools import partial
import urllib.error
import urllib.parse
import urllib.request


from agent.models.base import Completion, ModelError


def _usage_count(value, name: str) -> int | None:
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise ModelError(f"Malformed model response: invalid {name}")
    return value


def _optional_boolean_from_env(name: str) -> bool | None:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return None
    normalized = value.strip().lower()
    if normalized in ("1", "true", "yes", "on"):
        return True
    if normalized in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be a boolean")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward credentials to a different endpoint implicitly.
        return None


class _DeadlineReader(io.RawIOBase):
    """Update the socket allowance on every receive, including HTTP headers."""

    def __init__(self, raw, deadline):
        self.raw = raw
        self.deadline = deadline

    def readable(self):
        return True

    def readinto(self, buffer):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise ModelError("Model call deadline reached")
        self.raw._sock.settimeout(remaining)
        size = self.raw.readinto(buffer)
        if time.monotonic() >= self.deadline:
            raise ModelError("Model call deadline reached")
        return size

    def close(self):
        try:
            self.raw.close()
        finally:
            super().close()


class _DeadlineResponse(http.client.HTTPResponse):
    def __init__(self, sock, *args, deadline, **kwargs):
        # Install before begin() reads the status line and headers. A server
        # trickling headers must not reset the total request budget either.
        super().__init__(sock, *args, **kwargs)
        original = self.fp
        raw = original.detach()
        self.fp = io.BufferedReader(_DeadlineReader(raw, deadline))


def _deadline_opener(deadline):
    def remaining():
        value = deadline - time.monotonic()
        if value <= 0:
            raise ModelError("Model call deadline reached")
        return value

    def connect_socket(address, timeout=None, source_address=None):
        # DNS can still block in the OS; the entry's work alarm and service
        # process monitor handle that case. Address retries share this deadline.
        host, port = address
        last_error = None
        for family, kind, protocol, _, destination in socket.getaddrinfo(
                host, port, 0, socket.SOCK_STREAM):
            allowance = remaining()
            sock = socket.socket(family, kind, protocol)
            try:
                sock.settimeout(allowance)
                if source_address:
                    sock.bind(source_address)
                sock.connect(destination)
                sock.settimeout(remaining())
                return sock
            except BaseException as exc:
                sock.close()
                if not isinstance(exc, OSError):
                    raise
                last_error = exc
        if last_error is not None:
            raise last_error
        raise OSError("No model endpoint addresses")

    def send(connection, data):
        if connection.sock is None:
            connection.connect()
        connection.sock.settimeout(remaining())
        http.client.HTTPConnection.send(connection, data)
        remaining()

    class HTTPConnection(http.client.HTTPConnection):
        def send(self, data):
            send(self, data)

    class HTTPSConnection(http.client.HTTPSConnection):
        def connect(self):
            http.client.HTTPConnection.connect(self)
            self.sock.settimeout(remaining())
            self.sock = self._context.wrap_socket(
                self.sock, server_hostname=self._tunnel_host or self.host)
            remaining()

        def send(self, data):
            send(self, data)

    def connection(base, *args, **kwargs):
        result = base(*args, **kwargs)
        result._create_connection = connect_socket
        result.response_class = partial(_DeadlineResponse, deadline=deadline)
        return result

    class HTTP(urllib.request.HTTPHandler):
        def http_open(self, request):
            return self.do_open(partial(connection, HTTPConnection), request)

    class HTTPS(urllib.request.HTTPSHandler):
        def https_open(self, request):
            options = {"context": self._context}
            if hasattr(self, "_check_hostname"):
                options["check_hostname"] = self._check_hostname
            return self.do_open(partial(connection, HTTPSConnection), request,
                                **options)

    return urllib.request.build_opener(NoRedirect, HTTP, HTTPS)


# OpenAI 兼容推理客户端：直连本地 vLLM 或兼容推理服务，禁止静默凭据重定向
@dataclass
class ChatClient:
    base_url: str
    name: str
    api_key: str = field(default="", repr=False)
    enable_thinking: bool | None = None
    thinking_format: str = "chat_template_kwargs"
    thinking_budget: int | None = None
    stream: bool = False
    temperature: float = 0.0
    top_p: float = 1.0
    top_k: int | None = None
    min_p: float | None = None

    def __post_init__(self):
        for name, value, low, high in (
                ("temperature", self.temperature, 0, 2),
                ("top_p", self.top_p, 0, 1),
                ("min_p", self.min_p, 0, 1)):
            if value is None and name == "min_p":
                continue
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or not low <= value <= high or (name == "top_p" and value == 0)):
                raise ValueError(f"Invalid {name}")
        if self.top_k is not None and (type(self.top_k) is not int or self.top_k <= 0):
            raise ValueError("top_k requires a positive integer")
        if not isinstance(self.stream, bool):
            raise ValueError("stream must be a boolean")
        parsed = urllib.parse.urlsplit(self.base_url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("LLM_BASE_URL must be an HTTP(S) URL without credentials or query")
        if not self.name.strip():
            raise ValueError("MODEL_NAME or LLM_MODEL is required")
        if self.enable_thinking is not None and not isinstance(self.enable_thinking, bool):
            raise ValueError("enable_thinking must be a boolean or None")
        if self.thinking_format not in ("chat_template_kwargs", "top_level"):
            raise ValueError(
                "LLM_THINKING_FORMAT must be chat_template_kwargs or top_level")
        if self.thinking_budget is not None:
            if (type(self.thinking_budget) is not int or self.thinking_budget <= 0
                    or self.enable_thinking is not True):
                raise ValueError("thinking_budget requires a positive integer and enable_thinking=True")

    # 从系统环境变量中读取服务地址、模型名称与 API Key
    @classmethod
    def from_env(cls):
        budget = os.environ.get("LLM_THINKING_BUDGET")
        return cls(os.environ.get("LLM_BASE_URL", "http://127.0.0.1:8000/v1"),
                   os.environ.get("MODEL_NAME") or os.environ.get("LLM_MODEL", ""),
                   os.environ.get("LLM_API_KEY")
                   or os.environ.get("SILICONFLOW_API_KEY")
                   or os.environ.get("AMD_API_KEY", ""),
                   enable_thinking=_optional_boolean_from_env("LLM_ENABLE_THINKING"),
                   thinking_format=os.environ.get(
                       "LLM_THINKING_FORMAT", "chat_template_kwargs").strip().lower(),
                   stream=_optional_boolean_from_env("LLM_STREAM") or False,
                   thinking_budget=int(budget) if budget is not None else None,
                   temperature=float(os.environ.get("LLM_TEMPERATURE", "0")),
                   top_p=float(os.environ.get("LLM_TOP_P", "1")),
                   top_k=int(os.environ["LLM_TOP_K"]) if "LLM_TOP_K" in os.environ else None,
                   min_p=float(os.environ["LLM_MIN_P"]) if "LLM_MIN_P" in os.environ else None)

    # 发送 HTTP POST 请求执行推理并解析返回结果
    def complete(self, messages, *, timeout, max_tokens, thinking_budget=None):
        budget = self.thinking_budget if thinking_budget is None else thinking_budget
        if budget is not None and (type(budget) is not int or budget <= 0
                                   or self.enable_thinking is not True):
            raise ValueError("thinking_budget requires a positive integer and enable_thinking=True")
        if not math.isfinite(timeout) or timeout <= 0:
            raise ModelError("Model call has no positive time budget")
        deadline = time.monotonic() + timeout
        payload = {"model": self.name, "messages": messages, "temperature": self.temperature,
                   "top_p": self.top_p, "max_tokens": max_tokens, "stream": self.stream}
        if self.top_k is not None:
            payload["top_k"] = self.top_k
        if self.min_p is not None:
            payload["min_p"] = self.min_p
        if self.stream:
            payload["stream_options"] = {"include_usage": True}
        if self.enable_thinking is not None:
            if self.thinking_format == "top_level":
                payload["enable_thinking"] = self.enable_thinking
            else:
                payload["chat_template_kwargs"] = {
                    "enable_thinking": self.enable_thinking}
        if budget is not None:
            payload["thinking_budget"] = budget
        headers = {"Content-Type": "application/json", "User-Agent": "FodexAgent/1.0"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(self.base_url.rstrip("/") + "/chat/completions",
                                         json.dumps(payload).encode(), headers)
        try:
            with _deadline_opener(deadline).open(request, timeout=timeout) as response:
                value = self._read_response(response, deadline)
            choice = value["choices"][0]
            content = choice["message"].get("content")
            finish = choice.get("finish_reason")
            if not isinstance(content, str) or not isinstance(finish, str):
                raise ModelError("Model response lacks text content or finish_reason")
            usage = value.get("usage")
            # API 没有返回 usage 或返回 null 时，表示用量未知。
            # 如果返回了 []、false、0 等错误格式，应报错，不能当成没有返回。
            if usage is None:
                usage = {}
            if not isinstance(usage, dict):
                raise ModelError("Malformed model response")
            tokens_in = _usage_count(
                usage.get("prompt_tokens", usage.get("input_tokens")), "input tokens")
            tokens_out = _usage_count(
                usage.get("completion_tokens", usage.get("output_tokens")), "output tokens")
            details = usage.get("prompt_tokens_details")
            if details is None:
                details = usage.get("input_tokens_details")
            if details is None:
                details = {}
            if not isinstance(details, dict):
                raise ModelError("Malformed model response")
            cached_tokens = _usage_count(details.get("cached_tokens"), "cached tokens")
            cache_write_tokens = _usage_count(
                details.get("cache_write_tokens"), "cache-write tokens")
            output_details = usage.get("completion_tokens_details")
            if output_details is None:
                output_details = usage.get("output_tokens_details")
            reasoning_tokens = (output_details.get("reasoning_tokens")
                                if isinstance(output_details, dict) else None)
            # Optional telemetry must not discard otherwise usable RTL. Preserve
            # unknown rather than inventing zero or inferring from output size.
            if type(reasoning_tokens) is not int or reasoning_tokens < 0:
                reasoning_tokens = None
            if (tokens_in is not None
                    and ((cached_tokens or 0) + (cache_write_tokens or 0) > tokens_in)):
                raise ModelError("Malformed model response: cache tokens exceed input tokens")
            return Completion(
                content, self.name, finish, tokens_in, tokens_out,
                cached_tokens, cache_write_tokens, reasoning_tokens)
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            raise ModelError(f"Model HTTP {status}; no automatic retry") from None
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
            # HTTPException 也可能在读取不完整的 HTTP 回复时抛出，需要一起转成 ModelError。
            # 这只负责报告调用失败，不会修复网络、切换代理或重连；错误信息不包含回复原文。
            raise ModelError("Model connection failed or timed out") from None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise ModelError("Malformed model response") from None

    def _read_response(self, response, deadline):
        """Bound each body read by the original deadline, including SSE heartbeats.

        The opener bounds raw receives, so silence and partial HTTP/SSE lines
        cannot bypass the deadline while the parser waits for a complete line.
        """
        raw = bytearray()
        pending = b""
        content = []
        content_bytes = 0
        finish = None
        usage = None
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise ModelError("Model call deadline reached")
            chunk = response.read1(65536)
            if time.monotonic() >= deadline:
                raise ModelError("Model call deadline reached")
            if not chunk:
                if self.stream:
                    raise ModelError("Incomplete model stream")
                return json.loads(raw)
            if not self.stream:
                raw.extend(chunk)
                if len(raw) > 2_000_000:
                    raise ModelError("Model response exceeds 2 MB")
                continue
            pending += chunk
            # Parse SSE lines; normalize CRLF only after a complete line arrives.
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                if len(line) > 2_000_000:
                    raise ModelError("Model stream line exceeds 2 MB")
                line = line.rstrip(b"\r")
                if not line.startswith(b"data:"):
                    continue
                data = line[5:].strip()
                if data == b"[DONE]":
                    if finish is None:
                        raise ModelError("Incomplete model stream")
                    return {"choices": [{"message": {"content": "".join(content)},
                                         "finish_reason": finish}], "usage": usage}
                event = json.loads(data)
                if event.get("error") is not None:
                    raise ModelError("Model stream reported an error")
                if event.get("usage") is not None:
                    usage = event["usage"]
                for choice in event.get("choices", []):
                    if choice.get("index", 0) != 0:
                        continue
                    delta = choice.get("delta", {})
                    # Bound actual answer and reasoning, not repeated SSE/JSON
                    # envelopes. Reasoning is counted but never retained here.
                    for field in ("content", "reasoning_content"):
                        value = delta.get(field)
                        if value is not None:
                            if not isinstance(value, str):
                                raise ModelError("Malformed model stream")
                            content_bytes += len(value.encode("utf-8"))
                    if content_bytes > 2_000_000:
                        raise ModelError("Model response exceeds 2 MB")
                    text = delta.get("content")
                    if text is not None:
                        if not isinstance(text, str):
                            raise ModelError("Malformed model stream")
                        if text:
                            content.append(text)
                    if choice.get("finish_reason") is not None:
                        finish = choice["finish_reason"]
            if len(pending) > 2_000_000:
                raise ModelError("Model stream line exceeds 2 MB")


# 离线模拟桩模型：故意返回空答案，用于流水线契约与环境连通性检查
class MockModel:
    """Contract probe only: deliberately produces no RTL answer."""

    name = "mock-contract-only"

    def complete(self, messages, *, timeout, max_tokens, thinking_budget=None):
        return Completion("", self.name, "stop", 0, 0)
