"""OpenAI-compatible transport; no implicit endpoint, credentials or retries."""

from dataclasses import dataclass, field
import http.client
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


# OpenAI 兼容推理客户端：直连本地 vLLM 或兼容推理服务，禁止静默凭据重定向
@dataclass
class ChatClient:
    base_url: str
    name: str
    api_key: str = field(default="", repr=False)
    enable_thinking: bool | None = None
    thinking_format: str = "chat_template_kwargs"
    thinking_budget: int | None = None

    def __post_init__(self):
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
                   thinking_budget=int(budget) if budget is not None else None)

    # 发送 HTTP POST 请求执行推理并解析返回结果
    def complete(self, messages, *, timeout, max_tokens):
        payload = {"model": self.name, "messages": messages, "temperature": 0.0,
                   "top_p": 1.0, "max_tokens": max_tokens, "stream": False}
        if self.enable_thinking is not None:
            if self.thinking_format == "top_level":
                payload["enable_thinking"] = self.enable_thinking
            else:
                payload["chat_template_kwargs"] = {
                    "enable_thinking": self.enable_thinking}
        if self.thinking_budget is not None:
            payload["thinking_budget"] = self.thinking_budget
        headers = {"Content-Type": "application/json", "User-Agent": "FodexAgent/1.0"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(self.base_url.rstrip("/") + "/chat/completions",
                                         json.dumps(payload).encode(), headers)
        try:
            with urllib.request.build_opener(NoRedirect).open(request, timeout=timeout) as response:
                raw = response.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ModelError("Model response exceeds 2 MB")
            value = json.loads(raw)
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


# 离线模拟桩模型：故意返回空答案，用于流水线契约与环境连通性检查
class MockModel:
    """Contract probe only: deliberately produces no RTL answer."""

    name = "mock-contract-only"

    def complete(self, messages, *, timeout, max_tokens):
        return Completion("", self.name, "stop", 0, 0)
