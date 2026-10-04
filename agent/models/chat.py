"""OpenAI-compatible transport; no implicit endpoint, credentials or retries."""

from dataclasses import dataclass, field
import json
import os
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


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never forward credentials to a different endpoint implicitly.
        return None


# OpenAI 兼容推理客户端：直连本地 vLLM 或兼容推理服务，禁止静默凭据重定向
@dataclass
class ChatClient:
    base_url: str
    name: str
    api_key: str = field(default="", repr=False)
    # AMD 开发者平台的 Qwen3.8-27B API 在部分系统代理链路上会中断长请求。
    # 该开关允许评测时显式直连；默认 system 保持其他模型服务的原有行为。
    proxy_mode: str = "system"

    def __post_init__(self):
        parsed = urllib.parse.urlsplit(self.base_url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("LLM_BASE_URL must be an HTTP(S) URL without credentials or query")
        if not self.name.strip():
            raise ValueError("MODEL_NAME or LLM_MODEL is required")
        if self.proxy_mode not in ("system", "direct"):
            raise ValueError("LLM_PROXY must be system or direct")

    # 从系统环境变量中读取服务地址、模型名称与 API Key
    @classmethod
    def from_env(cls):
        proxy_mode = os.environ.get("LLM_PROXY", "system").strip().lower()
        return cls(os.environ.get("LLM_BASE_URL", "http://127.0.0.1:8000/v1"),
                   os.environ.get("MODEL_NAME") or os.environ.get("LLM_MODEL", ""),
                   os.environ.get("LLM_API_KEY") or os.environ.get("AMD_API_KEY", ""),
                   proxy_mode)

    def _opener(self):
        # direct 只绕过本模型客户端的系统代理，不修改电脑或其他程序的代理配置。
        if self.proxy_mode == "direct":
            return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect)
        return urllib.request.build_opener(NoRedirect)

    # 发送 HTTP POST 请求执行推理并解析返回结果
    def complete(self, messages, *, timeout, max_tokens):
        payload = {"model": self.name, "messages": messages, "temperature": 0.0,
                   "top_p": 1.0, "max_tokens": max_tokens, "stream": False}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(self.base_url.rstrip("/") + "/chat/completions",
                                         json.dumps(payload).encode(), headers)
        try:
            with self._opener().open(request, timeout=timeout) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ModelError("Model response exceeds 2 MB")
            value = json.loads(raw)
            choice = value["choices"][0]
            content = choice["message"].get("content")
            finish = choice.get("finish_reason")
            if not isinstance(content, str) or not isinstance(finish, str):
                raise ModelError("Model response lacks text content or finish_reason")
            usage = value.get("usage") or {}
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
            if (tokens_in is not None
                    and ((cached_tokens or 0) + (cache_write_tokens or 0) > tokens_in)):
                raise ModelError("Malformed model response: cache tokens exceed input tokens")
            return Completion(
                content, self.name, finish, tokens_in, tokens_out,
                cached_tokens, cache_write_tokens)
        except urllib.error.HTTPError as exc:
            status = exc.code
            exc.close()
            raise ModelError(f"Model HTTP {status}; no automatic retry") from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise ModelError("Model connection failed or timed out") from None
        except (ValueError, KeyError, IndexError, TypeError, AttributeError):
            raise ModelError("Malformed model response") from None


# 离线模拟桩模型：故意返回空答案，用于流水线契约与环境连通性检查
class MockModel:
    """Contract probe only: deliberately produces no RTL answer."""

    name = "mock-contract-only"

    def complete(self, messages, *, timeout, max_tokens):
        return Completion("", self.name, "stop", 0, 0)
