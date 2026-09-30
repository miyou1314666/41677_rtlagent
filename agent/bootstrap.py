"""Create concrete model and verification dependencies at the startup boundary."""

import os
from functools import partial

from agent.models import chat
from agent.solver.runtime import Runtime
from agent.verification import candidate, selftest_flow


# 依赖装配工厂：根据环境变量组装 Model、Verifier 与求解器运行时
def build_runtime(limits):
    backend = os.environ.get("LLM_BACKEND", "openai")
    if backend not in ("openai", "mock"):
        raise ValueError("LLM_BACKEND must be openai or mock")
    model = chat.MockModel() if backend == "mock" else chat.ChatClient.from_env()
    availability, verify_candidate, run_flow = verification_backend()
    return Runtime(model, verify_candidate, limits,
                   selftest_mode=os.environ.get("AGENT_SELFTEST", "auto"),
                   simulation_verifier=partial(selftest_flow.verify_selftest,
                                               run_design=run_flow,
                                               check_availability=availability),
                   availability=availability)


# 验证执行后端选择：支持 Linux 原生工具链或 WSL-Windows 桥接（迟绑定，按需加载适配器）
def verification_backend():
    execution = os.environ.get("FODEX_VIVADO_BACKEND", "native")
    if execution == "native":
        return candidate.availability, candidate.verify_candidate, selftest_flow.check_design
    if execution == "windows":
        # 仅在 windows 后端时动态导入桥接模块，保证纯 Linux 部署零额外依赖
        from adapter.windows import bridge
        return bridge.availability, bridge.verify_candidate, bridge.run_flow
    raise ValueError("FODEX_VIVADO_BACKEND must be native or windows")


# 对外公开的完整设计验证顶层操作入口
def run_design(**kwargs):
    """Public full-flow operation selected at the composition boundary."""
    return verification_backend()[2](**kwargs)
