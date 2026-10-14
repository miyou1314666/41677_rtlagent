"""Model response and caller contract without a concrete transport."""

from dataclasses import dataclass
from typing import Protocol


# 统一脱敏异常：封装底层网络与协议错误，确保安全记入 trace，防密钥泄露
class ModelError(RuntimeError):
    """A sanitized transport/protocol failure safe to include in a trace."""


# 模型推理结果容器：记录生成内容、终止原因与 Token 统计
@dataclass(frozen=True)
class Completion:
    content: str
    model: str
    finish_reason: str
    tokens_in: int | None = None
    tokens_out: int | None = None
    cached_tokens_in: int | None = None
    cache_write_tokens_in: int | None = None
    reasoning_tokens: int | None = None


# 模型客户端抽象协议：解耦推理后端（OpenAI 端点/本地 vLLM/离线 Mock 等）
class Model(Protocol):
    name: str

    def complete(self, messages: list[dict[str, str]], *, timeout: float,
                 max_tokens: int, thinking_budget: int | None = None) -> Completion: ...
