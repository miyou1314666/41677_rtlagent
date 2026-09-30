"""Shared observation contract for host-controlled tool calls."""

from dataclasses import dataclass, field
from typing import Literal


# 工具判定状态：passed(通过), failed(未通过), unavailable(工具缺失), unknown(语法不受支持)
Status = Literal["passed", "failed", "unavailable", "unknown"]


# 工具执行统一契约：封装判定状态、诊断摘要、是否允许反思重试与原始证据记录
@dataclass(frozen=True)
class ToolResult:
    status: Status
    summary: str
    retryable: bool = False
    evidence: dict = field(default_factory=dict)
