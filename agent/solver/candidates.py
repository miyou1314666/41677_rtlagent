"""Extract complete candidate RTL from a model response."""

import re

from agent.verification.rtl import complete_module_text


# 从模型响应中提取并拼接所有 Verilog 代码块（保留辅助子模块，过滤残缺截断）
def extract_rtl(content: str) -> str:
    blocks = re.findall(r"```(?:verilog|systemverilog|sv)?\s*\n(.*?)```", content,
                        flags=re.S | re.I)
    code = "\n\n".join(blocks).strip() if blocks else content.strip()
    # 过滤未闭合反引号或 module/endmodule 不匹配的残缺代码
    if "```" in code or not complete_module_text(code):
        return ""
    return code + "\n"
