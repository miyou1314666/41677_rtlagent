"""Offline counting/packing contracts; no hub, model or EDA requests."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from agent import bootstrap
from agent.context.prompts import build_messages
from agent.models.chat import ChatClient
from agent.models.token_count import LocalTokenCounter, configured_token_counter
from agent.run.context_metrics import ContextBudgetExceeded, context_manifest
from agent.solver.runtime import Limits


class TokenCountTests(unittest.TestCase):
    def counter(self, count=8000):
        return SimpleNamespace(count=Mock(return_value=count), metadata={
            "method": "test_counter", "safety_margin_tokens": 128})

    def test_counts_joined_messages_once_not_individual_sections(self):
        counter = self.counter(12)
        result = context_manifest([
            ("system", "policy", "abc"), ("user", "task", "雪"),
            ("user", "source", "module M; endmodule")],
            max_chars=100, max_estimated_tokens=140, token_counter=counter)
        counter.count.assert_called_once_with([
            {"role": "system", "content": "abc"},
            {"role": "user", "content": "雪module M; endmodule"}])
        self.assertEqual(result["token_measurement"]["input_tokens"], 12)
        self.assertEqual(result["estimated_input_tokens"], 140)
        self.assertFalse(result["over_budget"])

    def test_real_count_controls_packing_and_output_headroom(self):
        args = ("Implement TopModule. " * 900, "", "module TopModule; endmodule", "error", 60000)
        kwargs = dict(repair_response=True, model_context_tokens=32768,
                      reserved_output_tokens=12000)
        old = build_messages(*args, **kwargs)
        new = build_messages(*args, **kwargs, token_counter=self.counter())
        self.assertEqual(new.messages, old.messages)
        self.assertEqual(new.manifest["reserved_output_tokens"], 12000)
        self.assertEqual(new.manifest["estimated_input_tokens"], 8128)
        limits = Limits(model_context_tokens=32768, max_tokens=20480)
        self.assertGreater(limits.output_tokens_for(600, 8128),
                           limits.output_tokens_for(600, old.manifest["estimated_input_tokens"]))

    def test_token_overflow_and_character_limit_remain_enforced(self):
        for counter, max_chars in ((self.counter(33000), 60000), (self.counter(5), 1)):
            with self.subTest(max_chars=max_chars), self.assertRaises(ContextBudgetExceeded):
                build_messages("Implement TopModule", "", "", "", max_chars,
                               model_context_tokens=32768, token_counter=counter)

    def test_unconfigured_and_mismatched_model(self):
        model = ChatClient("http://localhost/v1", "chosen")
        self.assertIsNone(configured_token_counter(model, None, root="."))
        with self.assertRaises(ValueError):
            configured_token_counter(model, {"path": "local", "models": ["other"]}, root=".")

    def test_effective_thinking_settings_are_bound_at_startup(self):
        model = ChatClient("http://localhost/v1", "chosen", enable_thinking=True,
                           reasoning_effort="medium")
        with patch("agent.models.token_count.LocalTokenCounter") as factory:
            configured_token_counter(model, {"path": ".", "models": ["chosen"]}, root=".")
        factory.assert_called_once_with(Path('.').resolve(), model_name="chosen", template_kwargs={
            "enable_thinking": True, "reasoning_effort": "medium"})

    def test_local_loading_no_truncation_no_remote_code_and_provenance(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("tokenizer.json", "tokenizer_config.json"):
                (root / name).write_text("{}", encoding="utf-8")
            tokenizer = Mock(chat_template="fixture")
            tokenizer.get_chat_template.return_value = "fixture"
            tokenizer.apply_chat_template.return_value = [1, 2, 3]
            factory = Mock()
            factory.from_pretrained.return_value = tokenizer
            with patch.dict("sys.modules", {"transformers": SimpleNamespace(AutoTokenizer=factory)}):
                counter = LocalTokenCounter(root, model_name="fixture", template_kwargs={})
            factory.from_pretrained.assert_called_once_with(
                str(root.resolve()), local_files_only=True, trust_remote_code=False)
            self.assertEqual(counter.count([{"role": "user", "content": "x"}]), 3)
            tokenizer.encode.return_value = [7, 8]
            self.assertEqual(counter.count_text('module M; endmodule'), 2)
            tokenizer.encode.assert_called_once_with('module M; endmodule', add_special_tokens=False)
            self.assertEqual(len(counter.metadata["files_sha256"]), 2)
            self.assertEqual(tokenizer.apply_chat_template.call_args.kwargs,
                             dict(tokenize=True, add_generation_prompt=True,
                                  return_dict=False, truncation=False))

    def test_bootstrap_injects_counter(self):
        import os
        sentinel = self.counter()
        with patch.dict(os.environ, {"LLM_BACKEND": "openai"}), \
                patch("agent.bootstrap.configured_token_counter", return_value=sentinel):
            runtime = bootstrap.build_runtime(Limits())
        self.assertIs(runtime.token_counter, sentinel)

    def test_counter_failure_does_not_silently_change_counting_method(self):
        counter = self.counter()
        counter.count.side_effect = ValueError("invalid template")
        with self.assertRaisesRegex(ValueError, "invalid template"):
            context_manifest([("user", "task", "x")], max_chars=100, token_counter=counter)

    def test_solver_sends_output_budget_using_injected_count(self):
        from tests.unit import test_runtime as fixture
        from agent.verification.base import ToolResult
        import json

        runner = fixture.RuntimeTests()
        self.addCleanup(runner.doCleanups)
        runtime_type = fixture.Runtime
        counter = self.counter(1000)

        def runtime(*args, **kwargs):
            return runtime_type(*args, **kwargs, token_counter=counter)

        with patch.object(fixture, "Runtime", side_effect=runtime):
            result, _, _, _, _ = runner.run_solve(
                [fixture.GOOD], [ToolResult("passed", "checked")],
                prompt=fixture.PROMPT + "\n" + "Required behavior. " * 1000,
                limits=Limits(model_context_tokens=32768, max_tokens=20480))
        self.assertEqual(result["stop_reason"], "checks_passed")
        call = json.loads((Path(result["archive"]) / "calls/001.json").read_text())
        self.assertEqual(call["max_tokens"], 20480)
        self.assertEqual(call["context_manifest"]["estimated_input_tokens"], 1128)
