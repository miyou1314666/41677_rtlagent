"""Extract complete candidate RTL without applying model edit patches."""

from dataclasses import dataclass
import re

from agent.verification.rtl import complete_module_text


_RTL_BLOCK = re.compile(
    r"```(?:verilog|systemverilog|sv)?\s*\r?\n(.*?)```", re.S | re.I)
_DIFF_BLOCK = re.compile(r"^```diff\b", re.M | re.I)


class CandidateResponseError(ValueError):
    """A model response cannot produce one complete, trustworthy candidate."""


@dataclass(frozen=True)
class CandidateExtraction:
    """A complete candidate plus the response representation used to obtain it."""

    source: str
    response_format: str


# 从模型响应中提取并拼接所有 Verilog 代码块（保留辅助子模块，过滤残缺截断）
def extract_rtl(content: str) -> str:
    blocks = list(_RTL_BLOCK.finditer(content))
    if blocks:
        # A complete block must not hide another unfinished or unknown block.
        cursor = 0
        for block in blocks:
            if "```" in content[cursor:block.start()]:
                return ""
            cursor = block.end()
        if "```" in content[cursor:]:
            return ""
    code = "\n\n".join(block.group(1) for block in blocks).strip() if blocks else content.strip()
    # 过滤未闭合反引号或 module/endmodule 不匹配的残缺代码
    if "```" in code or not complete_module_text(code):
        return ""
    return code + "\n"


def extract_candidate(content: str) -> CandidateExtraction:
    """Accept complete RTL only; model edit patches are never applied."""
    if not isinstance(content, str):
        raise CandidateResponseError("the model response must be text")
    if _DIFF_BLOCK.search(content) or re.search(r"(?m)^--- ", content):
        raise CandidateResponseError(
            "Return the complete corrected RTL in one verilog code block.")
    source = extract_rtl(content)
    if not source:
        raise CandidateResponseError("no usable one fenced complete Verilog source was found")
    return CandidateExtraction(source, "full_rtl")
