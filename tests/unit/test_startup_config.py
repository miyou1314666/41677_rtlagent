"""Manifest/env precedence without invoking a model, HTTP server or EDA tool."""

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent import bootstrap, config
from agent.models.chat import ChatClient
from agent.solver.runtime import Limits
from serve.service import ServiceConfig, ServiceError, SolveRequest


ROOT = Path(__file__).resolve().parents[2]


class StartupConfigurationTests(unittest.TestCase):
    def test_development_thinking_budget_from_agent_generation_config(self):
        generation = {"chat_template_kwargs": {"enable_thinking": True}, "thinking_budget": 4096}
        client = ChatClient.from_env(environment={"LLM_MODEL": "fixture"}, generation=generation)
        self.assertEqual(client.thinking_budget, 4096)
        self.assertIsNone(client.reasoning_effort)
        self.assertEqual(ChatClient.from_env(
            environment={"LLM_MODEL": "fixture", "LLM_THINKING_BUDGET": "8192"}, generation=generation).thinking_budget, 8192)
        with self.assertRaises(ValueError):
            ChatClient.from_env(environment={"LLM_MODEL": "fixture"}, generation={**generation, "thinking_budget": True})

    def test_formal_run_rejects_agent_only_manifest_thinking_budget(self):
        declared = deepcopy(self.manifest)
        declared["generation"]["thinking_budget"] = 4096
        with self.assertRaisesRegex(ValueError, "thinking budget"):
            config.validate_official_environment(config.resolve_environment({}, manifest=declared), manifest=declared)

    def setUp(self):
        self.environment = patch.dict(os.environ, {}, clear=True)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        # Configuration tests isolate local tokenizer dependencies and assets.
        counter = patch.object(bootstrap, "configured_token_counter", return_value=None)
        counter.start()
        self.addCleanup(counter.stop)
        self.manifest = json.loads((ROOT / "manifest.json").read_text())

    def use_manifest(self, value):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        path = Path(folder.name) / "manifest.json"
        path.write_text(json.dumps(value))
        mocked = patch.object(config, "MANIFEST_PATH", path)
        mocked.start()
        self.addCleanup(mocked.stop)

    def test_shipped_defaults_match_cli_service_and_library(self):
        limits = config.limits_from_env()
        runtime = bootstrap.build_runtime(limits)
        client = runtime.model
        assert isinstance(client, ChatClient)
        self.assertEqual((limits.deadline_s, limits.max_tokens, limits.rounds), (900, 20480, 3))
        self.assertEqual((Limits().deadline_s, Limits().max_tokens), (900, 20480))
        self.assertEqual((limits.initial_timeout_s, limits.verification_reserve_s,
                          limits.verification_timeout_s), (0, 71, 0))
        self.assertEqual((limits.decode_tokens_per_s, limits.prefill_allowance_s,
                          limits.model_context_tokens), (50, 0, 32768))
        self.assertTrue(limits.dynamic_budget)
        self.assertEqual((limits.initial_output_tokens, limits.repair_output_growth,
                          limits.repair_output_margin), (8192, 1.25, 512))
        self.assertEqual(client.thinking_budget_field, 'reasoning_budget_tokens')
        self.assertFalse(hasattr(runtime, "selftest_mode"))
        self.assertEqual(client.name, "Qwen3.8-27B-Q4_K_M")
        self.assertIs(client.enable_thinking, True)
        self.assertIs(client.stream, True)
        self.assertEqual(client.reasoning_effort, "medium")
        self.assertEqual(client.base_url, "http://127.0.0.1:8000/v1")
        self.assertEqual(SolveRequest.parse({"task_id": "t", "nonce": "n", "prompt": "p"}).deadline_s, 900)
        with tempfile.TemporaryDirectory() as folder:
            service = ServiceConfig(Path(folder), client.name, "test-token", {})
        self.assertEqual((service.max_deadline_s, service.default_deadline_s), (900, 900))
        self.assertNotIn("AGENT_SELFTEST", service.environment)
        self.assertEqual(service.environment["AGENT_MAX_TOKENS"], "20480")

    def test_minimum_thinking_budget_configuration(self):
        self.assertEqual(config.limits_from_env().min_thinking_budget_tokens, 1024)
        self.assertEqual(Limits(min_thinking_budget_tokens=2048).min_thinking_budget_tokens, 2048)
        for value in (0, -1, 16385, True, 1.5):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Limits(min_thinking_budget_tokens=value)

    def test_stream_uses_manifest_default_and_explicit_environment(self):
        for environment, generation, expected in (
                ({}, {'stream': True}, True),
                ({'LLM_STREAM': 'off'}, {'stream': True}, False),
                ({'LLM_STREAM': 'on'}, {'stream': False}, True),
                ({}, {}, False)):
            with self.subTest(environment=environment, generation=generation):
                client = ChatClient.from_env(environment={'LLM_MODEL': 'fixture', **environment},
                                             generation=generation)
                self.assertIs(client.stream, expected)

    def test_shorter_dynamic_request_keeps_full_check_reserve(self):
        with patch.dict(os.environ, {'AGENT_DEADLINE_S': '90',
                                     'AGENT_REPAIR_OTHER_TIMEOUT_S': '25'}):
            limits = config.limits_from_env()
        self.assertEqual((limits.initial_timeout_s, limits.verification_reserve_s,
                          limits.verification_timeout_s, limits.prefill_allowance_s),
                         (0, 71, 0, 0))
        self.assertEqual(limits.repair_other_timeout_s, 25)
        # A service snapshot does not turn manifest defaults into explicit
        # 900-second phase overrides before the worker sees its own deadline.
        snapshot = config.resolve_environment({})
        self.assertNotIn('AGENT_INITIAL_TIMEOUT_S', snapshot)
        with patch.dict(os.environ, {**snapshot, 'AGENT_DEADLINE_S': '90'}, clear=True):
            self.assertEqual(config.limits_from_env().verification_reserve_s, 71)

    def test_changed_manifest_defaults_reach_cli_and_request_parser(self):
        declared = deepcopy(self.manifest)
        declared["model"]["name"] = "fixture-model"
        declared["serving"]["port"] = 8123
        declared["agent"].update(deadline_s=600, max_rounds=2)
        declared["context"]["max_output_tokens"] = 4096
        declared["generation"]["chat_template_kwargs"]["enable_thinking"] = False
        self.use_manifest(declared)
        limits = config.limits_from_env()
        runtime = bootstrap.build_runtime(limits)
        client = runtime.model
        assert isinstance(client, ChatClient)
        self.assertEqual((limits.deadline_s, limits.max_tokens, limits.rounds), (600, 4096, 2))
        self.assertEqual(client.name, "fixture-model")
        self.assertEqual(client.base_url, "http://127.0.0.1:8123/v1")
        self.assertIs(client.enable_thinking, False)
        self.assertEqual(SolveRequest.parse({"task_id": "t", "nonce": "n", "prompt": "p"}).deadline_s, 600)

    def test_explicit_environment_overrides_manifest_without_mutating_it(self):
        before = deepcopy(self.manifest)
        with patch.dict(os.environ, {"LLM_MODEL": "development-model",
                                     "LLM_BASE_URL": "http://localhost:8124/v1",
                                     "AGENT_DEADLINE_S": "120", "AGENT_MAX_TOKENS": "2048",
                                     "AGENT_MAX_ROUNDS": "2",
                                     "LLM_ENABLE_THINKING": "off"}):
            limits = config.limits_from_env()
            runtime = bootstrap.build_runtime(limits)
        client = runtime.model
        assert isinstance(client, ChatClient)
        self.assertEqual((limits.deadline_s, limits.max_tokens, limits.rounds), (120, 2048, 2))
        self.assertEqual(client.name, "development-model")
        self.assertEqual(client.base_url, "http://localhost:8124/v1")
        self.assertIs(client.enable_thinking, False)
        self.assertEqual(config.load_manifest(), before)
        self.assertIs(client.enable_thinking, False)  # Startup snapshot survives env changes.

    def test_official_baseline_and_agent_share_declared_generation(self):
        declared = deepcopy(self.manifest)
        declared["generation"] = {"chat_template_kwargs": {"enable_thinking": False, "custom": 3},
                                  "reasoning_effort": "medium"}
        self.use_manifest(declared)
        environment = config.resolve_environment()
        client = ChatClient.from_env(environment=environment, generation=declared["generation"])
        spec = importlib.util.spec_from_file_location("official_baseline_config_fixture", ROOT / "baseline.py")
        assert spec is not None and spec.loader is not None
        baseline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(baseline)
        with patch.object(baseline.os.path, "join", return_value=str(config.MANIFEST_PATH)):
            official = baseline.load_generation()
        self.assertEqual(client.enable_thinking, official["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(client.chat_template_kwargs, {"custom": 3})
        self.assertEqual(client.reasoning_effort, official["reasoning_effort"])

    def test_http_default_cap_and_explicit_request_precedence(self):
        environment = {"AGENT_DEADLINE_S": "600", "FODEX_MAX_DEADLINE_S": "900"}
        with tempfile.TemporaryDirectory() as folder:
            service = ServiceConfig(Path(folder), "fixture-model", "fixture-token", environment)
        self.assertEqual((service.default_deadline_s, service.max_deadline_s), (600, 900))
        body = {"task_id": "t", "nonce": "n", "prompt": "p"}
        parse = lambda value: SolveRequest.parse(value, max_deadline_s=service.max_deadline_s,
                                                default_deadline_s=service.default_deadline_s)
        self.assertEqual(parse(body).deadline_s, 600)
        self.assertEqual(parse({**body, "deadline_s": 900}).deadline_s, 900)
        with self.assertRaises(ServiceError):
            parse({**body, "deadline_s": 901})
        with tempfile.TemporaryDirectory() as folder:
            capped = ServiceConfig(Path(folder), "fixture-model", "fixture-token", environment,
                                   max_deadline_s=300)
        self.assertEqual(capped.default_deadline_s, 300)
        environment["AGENT_MAX_TOKENS"] = "1000"
        self.assertEqual(service.environment["AGENT_MAX_TOKENS"], "20480")

    def test_missing_or_malformed_manifest_fails_before_startup(self):
        with patch.object(config, "MANIFEST_PATH", Path("/missing/fodex/manifest.json")):
            with self.assertRaisesRegex(ValueError, "startup manifest"):
                config.resolve_environment()
        self.use_manifest(["invalid"])
        with self.assertRaisesRegex(ValueError, "manifest must be an object"):
            config.resolve_environment()

    def test_removed_selftest_modes_are_rejected_and_legacy_off_is_discarded(self):
        for mode in ("generate", "auto", "config", "on"):
            with self.subTest(mode=mode), patch.dict(os.environ, {"AGENT_SELFTEST": mode}):
                with self.assertRaisesRegex(ValueError, "AGENT_SELFTEST has been removed"):
                    bootstrap.build_runtime(Limits())
        self.assertNotIn("AGENT_SELFTEST", config.resolve_environment({"AGENT_SELFTEST": "off"}))


if __name__ == "__main__":
    unittest.main()
