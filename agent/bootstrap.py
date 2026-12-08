"""Create concrete model and verification dependencies at the startup boundary."""

import os
import sys
from functools import partial

from agent.models import chat
from agent.models.token_count import configured_token_counter
from agent import config
from agent.solver.runtime import Runtime
from agent.tools.vivado.candidate import PART
from agent.tools.slang import check_source
from agent.verification import candidate, vivado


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
    availability, verify_candidate, _ = verification_backend(freeze=True)
    target_part = os.environ.get("FODEX_TARGET_PART", PART)
    required_version = os.environ.get("FODEX_REQUIRED_VIVADO_VERSION", "2026.1")
    execution = os.environ.get("FODEX_VIVADO_BACKEND", "native")
    return Runtime(model, partial(verify_candidate, part=target_part,
                                  required_version=required_version), limits,
                   interface_diagnoser=(partial(
                       verify_candidate, part=target_part, required_version=required_version,
                       verification_scope="compile_elaborate") if execution == "native" else None),
                   source_checker=partial(check_source, python=sys.executable),
                   skills_enabled=skills_enabled,
                   token_counter=(configured_token_counter(
                       model, manifest['context'].get('tokenizer'), root=config.MANIFEST_PATH.parent)
                                  if backend != "mock" else None),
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
                    partial(vivado.check_design, **run_config))
        return candidate.availability, candidate.verify_candidate, vivado.check_design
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
