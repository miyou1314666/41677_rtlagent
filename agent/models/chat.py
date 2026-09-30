"""OpenAI-compatible transport; no implicit endpoint, credentials or retries."""

from dataclasses import dataclass, field
import json
import os
import urllib.error
import urllib.parse
import urllib.request


from agent.models.base import Completion, ModelError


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

    def __post_init__(self):
        parsed = urllib.parse.urlsplit(self.base_url)
        if (parsed.scheme not in ("http", "https") or not parsed.hostname
                or parsed.username or parsed.password or parsed.query or parsed.fragment):
            raise ValueError("LLM_BASE_URL must be an HTTP(S) URL without credentials or query")
        if not self.name.strip():
            raise ValueError("MODEL_NAME or LLM_MODEL is required")

    # 从系统环境变量中读取服务地址、模型名称与 API Key
    @classmethod
    def from_env(cls):
        return cls(os.environ.get("LLM_BASE_URL", "http://127.0.0.1:8000/v1"),
                   os.environ.get("MODEL_NAME") or os.environ.get("LLM_MODEL", ""),
                   os.environ.get("LLM_API_KEY") or os.environ.get("AMD_API_KEY", ""))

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
            usage = value.get("usage") or {}
            return Completion(content, self.name, finish,
                              usage.get("prompt_tokens"), usage.get("completion_tokens"))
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
