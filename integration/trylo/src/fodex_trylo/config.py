"""Portable connector configuration; credentials are inherited in memory only."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
import json
import os
from pathlib import Path
import re
import sys
from urllib.parse import urlsplit

def configured_path(value: str, base: Path) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Configuration paths must be nonempty strings")
    expanded = os.path.expandvars(os.path.expanduser(value))
    if re.search(r"\$\{[^}]+\}|\$[A-Za-z_]\w*|%[^%]+%", expanded):
        raise ValueError("A path environment variable is not set")
    return (base / expanded).resolve()


@dataclass(frozen=True)
class Config:
    path: Path
    backend: str
    runtime_root: Path
    results_root: Path
    fodex_root: Path | None = None
    engine_python: str = sys.executable
    vivado_root: str = ""
    auto_setup: bool = False
    environment: dict[str, str] = field(default_factory=dict)

    def snapshot(self) -> dict:
        data = asdict(self)
        data.pop("path")
        for name in ("runtime_root", "results_root", "fodex_root"):
            if data[name] is None:
                data.pop(name)
            else:
                data[name] = str(data[name])
        return data

    @classmethod
    def load(cls, path: Path) -> "Config":
        path = path.resolve(strict=True)
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or data.get("backend") not in ("mock", "windows"):
            raise ValueError("backend must be mock or windows")
        unknown = set(data) - (set(cls.__dataclass_fields__) - {"path"})
        if unknown:
            raise ValueError("Unknown configuration fields: " + ", ".join(sorted(unknown)))
        if "runtime_root" not in data:
            raise ValueError("runtime_root is required")
        for name in ("runtime_root", "results_root", "fodex_root"):
            if name in data:
                data[name] = configured_path(data[name], path.parent)
        data.setdefault("results_root", data["runtime_root"].parent / "results")
        for name in ("engine_python", "vivado_root"):
            if data.get(name):
                data[name] = str(configured_path(data[name], path.parent))
        allowed = {"LLM_BASE_URL", "MODEL_NAME", "LLM_MODEL", "LLM_STREAM",
                   "LLM_ENABLE_THINKING", "LLM_TEMPERATURE", "LLM_TOP_P",
                   "LLM_TOP_K", "LLM_MIN_P", "AGENT_SKILLS"}
        env = data.get("environment", {})
        if not isinstance(env, dict) or any(k not in allowed or not isinstance(v, str) for k, v in env.items()):
            raise ValueError("environment accepts only documented non-secret model controls")
        if "LLM_BASE_URL" in env:
            url = urlsplit(env["LLM_BASE_URL"])
            if (url.scheme not in ("http", "https") or not url.hostname or url.username
                    or url.password or url.query or url.fragment):
                raise ValueError("LLM_BASE_URL must be an HTTP URL without credentials, query or fragment")
        config = cls(path=path, **data)
        if type(config.auto_setup) is not bool:
            raise ValueError("auto_setup must be a boolean")
        for output in (config.runtime_root, config.results_root):
            if config.fodex_root is not None and (
                output == config.fodex_root or output.is_relative_to(config.fodex_root)
                or config.fodex_root.is_relative_to(output)
            ):
                raise ValueError("Runtime and results must be outside the Fodex source tree")
        if (config.runtime_root == config.results_root
                or config.runtime_root.is_relative_to(config.results_root)
                or config.results_root.is_relative_to(config.runtime_root)):
            raise ValueError("Runtime and results must be separate, non-nested directories")
        if config.backend == "windows":
            if config.fodex_root is None or not (config.fodex_root / "agent/main.py").is_file():
                raise ValueError("fodex_root must contain agent/main.py")
            if not Path(config.engine_python).is_file():
                raise ValueError("engine_python must be an existing Python executable")
            if not config.vivado_root or not all(
                (Path(config.vivado_root) / "bin" / (tool + ".bat")).is_file()
                for tool in ("vivado", "xvlog", "xelab", "xsim")
            ):
                raise ValueError("vivado_root must contain a complete Windows Vivado installation")
            if not env.get("LLM_BASE_URL") or not (env.get("MODEL_NAME") or env.get("LLM_MODEL")):
                raise ValueError("Windows execution requires an explicit model and endpoint")
            if any("REPLACE_" in value for value in env.values()) or urlsplit(env["LLM_BASE_URL"]).hostname == "api.example.com":
                raise ValueError("Replace the template model and endpoint before real execution")
        return config
