import json
import os
from pathlib import Path
import sys

import pytest

from fodex_trylo.config import Config
from fodex_trylo.backend import engine_command, engine_environment


def write_config(tmp_path, **changes):
    values = {"backend": "mock", "runtime_root": "runtime", "results_root": "results"}
    values.update(changes)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(values), encoding="utf-8")
    return path


def test_relative_paths_and_environment_are_portable(tmp_path, monkeypatch):
    monkeypatch.setenv("CONNECTOR_TEST_ROOT", str(tmp_path))
    config = Config.load(write_config(tmp_path, runtime_root="${CONNECTOR_TEST_ROOT}/runs"))
    assert config.runtime_root == tmp_path / "runs"
    assert config.results_root == tmp_path / "results"
    frozen = config.snapshot()
    assert "path" not in frozen
    assert "API_KEY" not in json.dumps(frozen)
    target = tmp_path / "snapshot.json"
    target.write_text(json.dumps(frozen))
    assert Config.load(target).snapshot() == frozen


def test_unset_path_variables_fail_before_writing_data(tmp_path, monkeypatch):
    monkeypatch.delenv("MISSING_FODEX_PATH", raising=False)
    with pytest.raises(ValueError, match="not set"):
        Config.load(write_config(tmp_path, runtime_root="${MISSING_FODEX_PATH}/run"))
    assert not (tmp_path / "runtime").exists()


@pytest.mark.parametrize("field", ["runtime_root", "results_root"])
def test_generated_data_cannot_enter_source(tmp_path, field):
    with pytest.raises(ValueError, match="outside"):
        Config.load(write_config(tmp_path, fodex_root=str(tmp_path / "engine"),
                                **{field: str(tmp_path / "engine" / "output")}))


def test_results_and_runtime_cannot_nest(tmp_path):
    with pytest.raises(ValueError, match="non-nested"):
        Config.load(write_config(tmp_path, results_root="runtime/results"))


def test_runtime_cannot_own_an_ancestor_of_source(tmp_path):
    with pytest.raises(ValueError, match="outside"):
        Config.load(write_config(tmp_path, fodex_root=str(tmp_path / "engine"),
                                runtime_root=str(tmp_path)))


def test_installed_windows_package_requires_explicit_engine_location(tmp_path):
    with pytest.raises(ValueError, match="agent/main.py"):
        Config.load(write_config(tmp_path, backend="windows"))


@pytest.mark.parametrize("env", [
    {"LLM_API_KEY": "synthetic-not-a-secret"},
    {"PYTHONPATH": "unexpected"},
    {"LLM_BASE_URL": "https://user:password@localhost/v1"},
    {"LLM_BASE_URL": "https://localhost/v1?token=synthetic"},
])
def test_credentials_or_import_overrides_are_not_serialized(tmp_path, env):
    with pytest.raises(ValueError):
        Config.load(write_config(tmp_path, environment=env))


def test_native_command_preserves_unicode_paths_and_external_outputs(tmp_path, monkeypatch):
    config = Config.load(write_config(tmp_path))
    job = tmp_path / "题目 with spaces"
    command = engine_command(config, job)
    assert command[:4] == [sys.executable, "-B", "-m", "agent.main"]
    assert command[command.index("--input") + 1] == str(job / "input")
    assert command[command.index("--experience-review-root") + 1] == str(job / "experience-review")
    assert not any("wsl" in argument.lower() for argument in command)
    monkeypatch.setenv("FODEX_OFFICIAL_RUN", "1")
    monkeypatch.setenv("PYTHONPATH", "another-engine")
    monkeypatch.setenv("LLM_API_KEY", "synthetic-inherited-key")
    import time
    env = engine_environment(config, job, time.time() + 10)
    assert env["FODEX_VIVADO_BACKEND"] == "native"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert "PYTHONPATH" not in env and "FODEX_OFFICIAL_RUN" not in env
    assert env["LLM_API_KEY"] == "synthetic-inherited-key"
    assert "synthetic-inherited-key" not in json.dumps(config.snapshot())
