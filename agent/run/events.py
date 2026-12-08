"""Append-only, flushed events for one solve invocation."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import time


_SECRET_FIELDS = {"authorization", "api_key", "access_token", "token", "password"}
_DIAGNOSTIC_FIELDS = {"excerpt", "summary", "reason", "error"}
_BEARER = re.compile(r"\bBearer\s+[^\s\"'<>;,]+", re.IGNORECASE)
_CREDENTIAL = re.compile(
    r"(\b(?:api[_-]?key|access[_-]?token|password)\b[\"']?\s*[:=]\s*)"
    r"(?:\"[^\"]*\"|'[^']*'|[^\s&,;]+)", re.IGNORECASE)
_EXCERPT_BYTES = 2048


# 结构化事件日志流记录器：按行追加 JSONL，内置自增序号与时间戳
class Events:
    def __init__(self, path: Path, *, secrets=()):
        configured = (os.environ.get(key, "") for key in
                      ("LLM_API_KEY", "SILICONFLOW_API_KEY", "DASHSCOPE_API_KEY",
                       "AMD_API_KEY", "FPGACHINA_TOKEN"))
        self._secrets = tuple(sorted({value for value in (*configured, *secrets)
                                     if isinstance(value, str) and value}, key=len, reverse=True))
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.open("x", encoding="utf-8").close()
        self.closed = False
        self.sequence = 0

    def _safe(self, value, field=""):
        """Sanitize structured fields before JSON encoding; bound diagnostic UTF-8."""
        if isinstance(field, str) and field.lower() in _SECRET_FIELDS:
            return "[redacted]"
        if isinstance(value, dict):
            return {self._safe(key): self._safe(item, key) for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._safe(item, field) for item in value]
        if not isinstance(value, str):
            return value
        for secret in self._secrets:
            value = value.replace(secret, "[redacted]")
        value = _BEARER.sub("Bearer [redacted]", value)
        value = _CREDENTIAL.sub(r"\1[redacted]", value)
        if field in _DIAGNOSTIC_FIELDS:
            raw = value.encode("utf-8", errors="replace")
            if len(raw) > _EXCERPT_BYTES:
                value = raw[:_EXCERPT_BYTES - 3].decode("utf-8", errors="ignore") + "..."
        return value

    # 写入单条事件记录并强制即时刷盘（flush），防止程序异常中断时丢日志
    def emit(self, tool: str, event: str, **fields):
        if self.closed:
            raise ValueError("Event stream is closed")
        self.sequence += 1
        record = {**fields, "schema_version": 1, "seq": self.sequence,
                  "ts": time.time(), "tool": tool, "event": event}
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(self._safe(record), ensure_ascii=False) + "\n")
            stream.flush()

    # 记录工具调用契约结果（自动展开 ToolResult 结构体）
    def result(self, tool: str, result, **fields):
        self.emit(tool, "result", **fields, **asdict(result))

    # 安全关闭文件流
    def close(self):
        self.closed = True
