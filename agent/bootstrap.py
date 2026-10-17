"""Create concrete model and verification dependencies at the startup boundary."""

import os
import sys
from dataclasses import replace
from functools import partial

from agent.models import chat
from agent import config
from agent.solver.runtime import Runtime
from agent.tools.vivado.candidate import PART
from agent.tools.slang import check_source
from agent.verification import candidate, selftest_flow


# 依赖装配工厂：根据环境变量组装 Model、Verifier 与求解器运行时
def build_runtime(limits):
    manifest = config.load_manifest()
    environment = config.resolve_environment(manifest=manifest)
    if config.boolean_from_env("FODEX_OFFICIAL_RUN"):
        config.validate_official_environment(environment, manifest=manifest)
    skills_enabled = config.skills_from_env()
    backend = os.environ.get("LLM_BACKEND", "openai")
    if backend not in ("openai", "mock"):
        raise ValueError("LLM_BACKEND must be openai or mock")
    model = (chat.MockModel() if backend == "mock" else chat.ChatClient.from_env(
        environment=environment, generation=manifest.get("generation")))
    configuration_model = (model if backend == "mock" else replace(model, enable_thinking=False))
    availability, verify_candidate, run_flow = verification_backend(freeze=True)
    target_part = os.environ.get("FODEX_TARGET_PART", PART)
    required_version = os.environ.get("FODEX_REQUIRED_VIVADO_VERSION", "2026.1")
    execution = os.environ.get("FODEX_VIVADO_BACKEND", "native")
    return Runtime(model, partial(verify_candidate, part=target_part,
                                  required_version=required_version), limits,
                   interface_diagnoser=(partial(
                       verify_candidate, part=target_part, required_version=required_version,
                       verification_scope="compile_elaborate") if execution == "native" else None),
                   configuration_model=configuration_model,
                   source_checker=partial(check_source, python=sys.executable),
                   # 两个开关独立传入，本次运行不再读取环境变量。
                   skills_enabled=skills_enabled,
                   # 测试台默认关闭；按需显式设 generate 开启生成，
                   # auto 在工具可用时生成，config 让模型只返回配置并由工具发射测试台。
                   # 环境变量覆盖默认值，重启后生效；三种模式共用同一 Model 与验证后端。
                   selftest_mode=environment["AGENT_SELFTEST"],
                   simulation_verifier=partial(selftest_flow.verify_selftest,
                                               run_design=run_flow,
                                               check_availability=availability,
                                               part=target_part,
                                               required_version=required_version),
                   availability=availability,
                   allow_unverified=config.boolean_from_env("AGENT_ALLOW_UNVERIFIED", default=True),
                   verifier_identity=f"vivado-{execution}:{required_version}:{target_part}")


# 验证执行后端选择：支持 Linux 原生工具链或 WSL-Windows 桥接（迟绑定，按需加载适配器）
def verification_backend(*, freeze=False):
    execution = os.environ.get("FODEX_VIVADO_BACKEND", "native")
    if execution == "native":
        if freeze:
            vivado_root = os.environ.get("FODEX_VIVADO_ROOT") or os.environ.get("XILINX_VIVADO")
            search_path = os.environ.get("PATH", "")
            discovery = {"vivado_root": vivado_root, "use_environment": False,
                         "search_path": search_path}
            run_config = {**discovery, "scratch": os.environ.get("EDA_TMP")}
            return (partial(candidate.availability, **discovery),
                    partial(candidate.verify_candidate, **run_config),
                    partial(selftest_flow.check_design, **run_config))
        return candidate.availability, candidate.verify_candidate, selftest_flow.check_design
    if execution == "windows":
        # 仅在 windows 后端时动态导入桥接模块，保证纯 Linux 部署零额外依赖
        from adapter.windows import bridge
        if freeze:
            frozen = {"vivado_root": os.environ.get("FODEX_WINDOWS_VIVADO_ROOT"),
                      "windows_python": os.environ.get("FODEX_WINDOWS_PYTHON",
                                                       "/mnt/c/Windows/py.exe"),
                      "read_environment": False}
            return (partial(bridge.availability, **frozen),
                    partial(bridge.verify_candidate, **frozen),
                    partial(bridge.run_flow, **frozen))
        return bridge.availability, bridge.verify_candidate, bridge.run_flow
    raise ValueError("FODEX_VIVADO_BACKEND must be native or windows")


# 对外公开的完整设计验证顶层操作入口
def run_design(**kwargs):
    """Public full-flow operation selected at the composition boundary."""
    return verification_backend()[2](**kwargs)
