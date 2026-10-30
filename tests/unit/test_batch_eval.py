"""Offline regression for batch evidence and accounting; no model requests."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import patch
from agent.run.context_metrics import context_manifest

from scripts.batch_eval import (aggregate, apply_judge_result,
                               build_experiment_contract, classify,
                               collect_attempt_metrics, collect_task,
                               compare_experiment_contracts, compare_summaries,
                               default_runner_timeout,
                               evaluate_task, fresh_dir, main as batch_main,
                               parse_trace, render_comparison_markdown,
                               render_markdown, tail_lines)


class BatchEvaluationTests(unittest.TestCase):
    def test_new_run_rejects_removed_backend_before_launch(self):
        with patch.dict(os.environ, {"FODEX_VIVADO_BACKEND": "windows"}), \
                patch("scripts.batch_eval.evaluate_task") as evaluate:
            with self.assertRaises(SystemExit) as caught:
                batch_main([])
            self.assertEqual(caught.exception.code, 2)
            evaluate.assert_not_called()

    def tokenizer_manifest(self):
        counter = SimpleNamespace(count=lambda messages: 25, metadata={
            'method': 'local_chat_template', 'model': 'offline-fixture',
            'files_sha256': {'tokenizer.json': 'a' * 64,
                             'tokenizer_config.json': 'b' * 64},
            'chat_template_sha256': 'c' * 64, 'template_kwargs': {},
            'safety_margin_tokens': 128})
        return context_manifest([('system', 'policy', 'x' * 300)],
                                max_chars=1000, reusable_prefix_sections=1,
                                token_counter=counter)

    def test_local_tokenizer_and_legacy_contexts_aggregate_together(self):
        local = self.tokenizer_manifest()
        legacy = context_manifest([('system', 'policy', 'x' * 300)],
                                  max_chars=1000, reusable_prefix_sections=1)
        record = {'task_id': 'one', 'status': 'GENERATED', 'wall_s': 1,
                  'llm_calls': [{'context_manifest': m, 'model': 'offline-fixture', 'tokens_in': 25,
                                 'tokens_out': 1} for m in (local, legacy)],
                  'llm_unfinished': 0}
        totals = aggregate([record], {})['totals']
        self.assertEqual(totals['context_chars'], 600)
        self.assertEqual(totals['context_utf8_bytes'], 600)
        self.assertEqual(totals['estimated_input_tokens'], 153 + 428)
        self.assertEqual(totals['context_measurement_missing_calls'], 0)
        self.assertEqual(totals['estimated_input_missing_calls'], 0)
        self.assertEqual(totals['reusable_prefix_calls'], 2)
        self.assertEqual(totals['structurally_repeated_prefix_calls'], 1)

    def test_invalid_tokenizer_measurements_remain_unknown(self):
        def assert_unknown(manifest):
            record = {'task_id': 'one', 'status': 'GENERATED', 'wall_s': 1,
                      'llm_calls': [{'context_manifest': manifest}], 'llm_unfinished': 0}
            totals = aggregate([record], {})['totals']
            self.assertIsNone(totals['context_chars'])
            self.assertIsNone(totals['estimated_input_tokens'])
            self.assertEqual(totals['context_measurement_missing_calls'], 1)

        valid = self.tokenizer_manifest()
        for key, value in [('input_tokens', True), ('input_tokens', -1),
                           ('input_tokens', 26), ('safety_margin_tokens', -1),
                           ('safety_margin_tokens', True), ('method', 'unknown'),
                           ('files_sha256', {}), ('chat_template_sha256', 'bad'),
                           ('model', None), ('template_kwargs', None)]:
            with self.subTest(key=key, value=value):
                manifest = deepcopy(valid)
                manifest['token_measurement'][key] = value
                assert_unknown(manifest)
        for key, value in [('token_measurement', None),
                           ('token_estimator', 'unknown'),
                           ('estimated_input_tokens', True)]:
            manifest = deepcopy(valid)
            manifest[key] = value
            assert_unknown(manifest)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def test_contract_defaults_follow_current_startup_configuration(self):
        task = self.root / 'task'
        task.mkdir()
        (task / 'prompt.txt').write_text('Implement module m.')
        runner = self.root / 'run.sh'
        runner.write_text('#!/bin/sh\n')
        # Explicit experiment snapshots must not inherit unrelated process values.
        with patch.dict(os.environ, {'AGENT_MAX_TOKENS': '1024'}):
            contract = build_experiment_contract([task], runner, 930, {})
        self.assertEqual(contract['model']['name'], 'Qwen3.8-27B-Q4_K_M')
        self.assertIs(contract['model']['enable_thinking'], True)
        self.assertEqual(contract['model']['reasoning_effort'], 'medium')
        self.assertEqual(contract['model']['declared_serving']['llama_cpp'],
                         {'parallel': 1, 'mtp_draft': 3, 'reasoning_budget_tokens': 16384,
                          'operator_profile': 'dense-q4-unroll2'})
        self.assertEqual(contract['budgets']['agent_deadline_s'], 900)
        self.assertEqual(contract['budgets']['initial_timeout_s'], 0)
        self.assertIsNone(contract['budgets']['max_output_tokens'])
        self.assertEqual(contract['budgets']['verification_timeout_s'], 0)
        self.assertTrue(contract['budgets']['dynamic_budget'])
        self.assertEqual(contract['budgets']['initial_output_tokens'], 8192)
        self.assertEqual(contract['budgets']['repair_output_growth'], 1.25)
        self.assertEqual(contract['budgets']['repair_output_margin'], 512)
        self.assertEqual(contract['model']['thinking_budget_field'], 'reasoning_budget_tokens')
        legacy = build_experiment_contract(
            [task], runner, 930, {'AGENT_DYNAMIC_BUDGET': 'off'})
        self.assertFalse(legacy['budgets']['dynamic_budget'])
        self.assertEqual(legacy['budgets']['max_output_tokens'], 20480)

    def test_sampling_and_phase_changes_are_frozen_for_comparison(self):
        task = self.root / 'task'
        task.mkdir()
        (task / 'prompt.txt').write_text('Implement module m.')
        runner = self.root / 'run.sh'
        runner.write_text('#!/bin/sh\n')
        environment = {'LLM_TEMPERATURE': '0.6', 'LLM_TOP_P': '0.95',
                       'LLM_TOP_K': '20', 'LLM_MIN_P': '0', 'LLM_STREAM': 'on'}
        contract = build_experiment_contract([task], runner, 930, environment)
        self.assertEqual([contract['model'][k] for k in
                          ('temperature', 'top_p', 'top_k', 'min_p', 'stream')],
                         [0.6, 0.95, 20, 0, True])
        changed = build_experiment_contract(
            [task], runner, 930, {**environment, 'AGENT_INITIAL_TIMEOUT_S': '450'})
        with self.assertRaises(ValueError):
            compare_experiment_contracts(contract, changed)

    def test_outer_timeout_follows_agent_deadline_with_cleanup_allowance(self):
        self.assertEqual(default_runner_timeout({}), 930)
        self.assertEqual(default_runner_timeout({'AGENT_DEADLINE_S': '120'}), 150)

    def test_existing_directory_is_never_deleted(self):
        marker = self.root / 'evidence.txt'
        marker.write_text('keep')
        with self.assertRaises(FileExistsError):
            fresh_dir(self.root)
        self.assertEqual(marker.read_text(), 'keep')

    def test_log_tail_read_is_bounded_and_reports_truncation(self):
        log = self.root / "runner.log"
        log.write_text("discard\n" * 100 + "one\ntwo\nthree\n", encoding="utf-8")
        tail, truncated = tail_lines(log, 2, max_bytes=24)
        self.assertEqual(tail, ["two", "three"])
        self.assertTrue(truncated)

    def test_agent_and_official_baseline_usage_and_cancel_are_distinct(self):
        trace = self.root / 'trace.jsonl'
        events = [
            {'tool': 'llm', 'event': 'request'},
            {'tool': 'llm', 'event': 'result', 'tokens_in': 3, 'tokens_out': 4},
            {'tool': 'llm', 'tokens_in': 5, 'tokens_out': 6, 'sec': 2, 'finish': 'stop'},
            {'tool': 'agent', 'event': 'cancelled'}, [], 'bad',
        ]
        trace.write_text('\n'.join(json.dumps(e) for e in events))
        parsed = parse_trace(trace)
        self.assertEqual(len(parsed['llm_calls']), 2)
        self.assertEqual(parsed['llm_calls'][1]['finish_reason'], 'stop')
        self.assertEqual(parsed['llm_calls'][1]['llm_elapsed_s'], 2)
        self.assertEqual(parsed['cancellations'], 1)
        self.assertEqual(parsed['malformed_lines'], 2)

    def test_model_error_result_is_counted_separately(self):
        trace = self.root / "trace.jsonl"
        trace.write_text("\n".join(json.dumps(event) for event in [
            {"tool": "llm", "event": "started"},
            {"tool": "llm", "event": "result", "rc": 1,
             "stage": "rtl-candidate-generation"},
        ]), encoding="utf-8")

        parsed = parse_trace(trace)

        self.assertEqual(parsed["api_failures"], 1)
        self.assertEqual(len(parsed["llm_calls"]), 1)
        self.assertEqual(parsed["llm_unfinished"], 0)

    def test_patch_repair_metrics_use_reconstructed_candidate_event(self):
        trace = self.root / 'trace.jsonl'
        trace.write_text('\n'.join(json.dumps(event) for event in [
            {'tool': 'llm', 'event': 'result', 'round': 2,
             'stage': 'rtl-candidate-repair', 'tokens_in': 100, 'tokens_out': 12},
            {'tool': 'extract_rtl', 'event': 'result', 'round': 2, 'rc': 0,
             'repair': True, 'response_format': 'unified_diff',
             'response_chars': 80, 'candidate_chars': 300, 'patch_hunks': 1},
            {'tool': 'llm', 'event': 'result', 'round': 3,
             'stage': 'rtl-candidate-repair', 'tokens_in': 100, 'tokens_out': 20},
            {'tool': 'extract_rtl', 'event': 'result', 'round': 3, 'rc': 1,
             'repair': True, 'response_format': 'invalid',
             'response_chars': 40, 'candidate_chars': None, 'patch_hunks': None},
        ]))
        parsed = parse_trace(trace)
        self.assertEqual(
            parsed['llm_calls'][0]['candidate_response']['format'], 'unified_diff')
        record = {'task_id': 'one', 'status': 'GENERATED', 'wall_s': 1,
                  'llm_unfinished': 0, **parsed}
        totals = aggregate([record], {})['totals']
        self.assertEqual(totals['repair_response_calls'], 2)
        self.assertEqual(totals['patch_repair_calls'], 1)
        self.assertEqual(totals['full_rtl_repair_calls'], 0)
        self.assertEqual(totals['invalid_repair_response_calls'], 1)
        self.assertEqual(totals['patch_response_chars'], 80)
        self.assertEqual(totals['patch_reconstructed_candidate_chars'], 300)
        self.assertEqual(totals['patch_reconstructed_chars_avoided'], 220)

    def test_attempt_metrics_separate_initial_compile_and_repair_success(self):
        out = self.root / "out"
        run = out / "runs" / "run-one"
        first = run / "attempts" / "attempt_001"
        second = run / "attempts" / "attempt_002"
        (first / "verification").mkdir(parents=True)
        (second / "verification").mkdir(parents=True)
        (first / "observations").mkdir()
        (second / "observations").mkdir()
        (run / "result.json").write_text(json.dumps({
            "attempts": [
                {"number": 1, "directory": "attempts/attempt_001",
                 "candidate_hash": "a" * 64, "origin": "initial_generation",
                 "parent_attempt_id": None},
                {"number": 2, "directory": "attempts/attempt_002",
                 "candidate_hash": "b" * 64, "origin": "repair",
                 "parent_attempt_id": "attempt_001"},
            ],
            "selected_attempt": 2,
        }), encoding="utf-8")
        (first / "verification/vivado-result.json").write_text(json.dumps({
            "success": False,
            "stages": [{"name": "compile", "success": False}],
        }), encoding="utf-8")
        (second / "verification/vivado-result.json").write_text(json.dumps({
            "success": True,
            "stages": [{"name": "compile", "success": True}],
        }), encoding="utf-8")
        (first / "observations/vivado.json").write_text(json.dumps({
            "cause": {"owner": "candidate"},
        }), encoding="utf-8")
        (second / "observations/vivado.json").write_text(json.dumps({
            "cause": {"owner": "none"},
        }), encoding="utf-8")

        metrics = collect_attempt_metrics(out)

        self.assertFalse(metrics["initial_compile_passed"])
        self.assertTrue(metrics["repair_triggered"])
        self.assertTrue(metrics["repair_succeeded"])
        self.assertEqual(metrics["selected_candidate_sha256"], "b" * 64)
        self.assertEqual(metrics["failure_counts"], {"candidate": 1})

    def test_judge_levels_are_bound_to_prompt_and_candidate_hashes(self):
        task = self.root / "task"
        task.mkdir()
        (task / "prompt.txt").write_text("exact prompt", encoding="utf-8")
        record = {
            "initial_candidate_sha256": "a" * 64,
            "solution_sha256": "b" * 64,
            "official_level": None,
        }
        prompt_hash = hashlib.sha256(b"exact prompt").hexdigest()
        judge = {
            "prompt_sha256": prompt_hash,
            "initial_candidate_sha256": "a" * 64,
            "final_solution_sha256": "b" * 64,
            "initial_level": "L2", "final_level": "L3",
        }

        apply_judge_result(record, task, judge)

        self.assertEqual(record["initial_official_level"], "L2")
        self.assertEqual(record["official_level"], "L3")
        self.assertEqual(record["judge_result_source"], "external_hash_bound")
        judge["initial_candidate_sha256"] = "c" * 64
        apply_judge_result(record, task, judge)
        self.assertIsNone(record["official_level"])
        self.assertNotIn("judge_result_source", record)
        self.assertIn("initial_candidate_sha256", record["judge_result_error"])

    def test_environment_exclusion_is_hash_bound_and_not_scored_as_l0(self):
        task = self.root / "task"
        task.mkdir()
        (task / "prompt.txt").write_text("exact prompt", encoding="utf-8")
        record = {
            "task_id": "task",
            "initial_candidate_sha256": "a" * 64,
            "solution_sha256": "b" * 64,
            "status": "GENERATED",
            "llm_calls": [],
        }
        apply_judge_result(
            record,
            task,
            {
                "prompt_sha256": hashlib.sha256(b"exact prompt").hexdigest(),
                "initial_candidate_sha256": "a" * 64,
                "final_solution_sha256": "b" * 64,
                "initial_exclusion": "LICENSE_ERROR",
                "final_exclusion": "FIXTURE_ERROR",
            },
        )

        result = aggregate([record], {})

        self.assertTrue(result["official_scoring"]["final"]["complete"])
        self.assertEqual(
            result["official_scoring"]["final"]["status"], "no_scorable_tasks")
        self.assertEqual(result["totals"]["final_excluded_tasks"], 1)
        self.assertIsNone(result["totals"]["final_task_set_score"])

    def test_skill_comparison_rejects_non_skill_drift(self):
        base = {
            "schema_version": 1,
            "tasks": {"set_sha256": "tasks"},
            "model": {"name": "m", "temperature": 0.0},
            "budgets": {"max_rounds": 3},
            "vivado": {"required_version": "2026.1", "part": "p"},
            "runtime": {"runner_sha256": "runner"},
            "skill": {"mode": "off", "content_sha256": "skill", "file_count": 2},
            "contract_sha256": "left",
        }
        toggled = json.loads(json.dumps(base))
        toggled["skill"]["mode"] = "on"
        toggled["contract_sha256"] = "right"
        result = compare_experiment_contracts(base, toggled)
        self.assertEqual(result["change"], "skill_toggle")

        drifted = json.loads(json.dumps(toggled))
        drifted["model"]["name"] = "different"
        with self.assertRaisesRegex(ValueError, "outside Skill: model"):
            compare_experiment_contracts(base, drifted)

        mixed = json.loads(json.dumps(toggled))
        mixed["skill"]["content_sha256"] = "other"
        with self.assertRaisesRegex(ValueError, "also changed Skill content"):
            compare_experiment_contracts(base, mixed)

    def test_strict_contract_freezes_tasks_model_budgets_and_tools(self):
        task = self.root / "tasks" / "one"
        task.mkdir(parents=True)
        (task / "prompt.txt").write_text("problem", encoding="utf-8")
        (task / "interface.txt").write_text("module top;", encoding="utf-8")
        runner = self.root / "run.sh"
        runner.write_text("#!/bin/sh\n", encoding="utf-8")
        environment = {
            "MODEL_NAME": "model-v1", "FODEX_MODEL_SERVICE_VERSION": "svc-v1",
            "LLM_BASE_URL": "https://model.example/v1", "LLM_BACKEND": "openai",
            "LLM_ENABLE_THINKING": "on", "LLM_THINKING_FORMAT": "top_level",
            "AGENT_SKILLS": "off",
            "AGENT_MAX_ROUNDS": "3", "AGENT_DEADLINE_S": "360",
            "AGENT_RESERVE_S": "5", "AGENT_VERIFICATION_RESERVE_S": "30",
            "AGENT_MAX_TOKENS": "8192",
            "AGENT_CONTEXT_CHARS": "60000", "AGENT_CONTEXT_TOKENS": "60000",
            "AGENT_GUIDANCE_CHARS": "4000", "FODEX_VIVADO_BACKEND": "native",
            "FODEX_VIVADO_ROOT": "/vivado/2026.1",
            "FODEX_REQUIRED_VIVADO_VERSION": "2026.1",
            "FODEX_TARGET_PART": "part-one",
        }

        contract = build_experiment_contract(
            [task], runner, 420.0, environment, strict=True)

        self.assertEqual(contract["tasks"]["count"], 1)
        self.assertEqual(contract["model"]["temperature"], 0.0)
        self.assertIs(contract["model"]["enable_thinking"], True)
        self.assertEqual(contract["model"]["thinking_format"], "top_level")
        self.assertEqual(contract["budgets"]["max_rounds"], 3)
        self.assertEqual(contract["budgets"]["verification_reserve_s"], 30.0)
        self.assertEqual(contract["vivado"]["part"], "part-one")
        self.assertEqual(contract["skill"]["mode"], "off")
        self.assertEqual(contract["runtime"]["allow_unverified"], "on")
        self.assertEqual(len(contract["contract_sha256"]), 64)

        strict_publication = build_experiment_contract(
            [task], runner, 420.0, {**environment, "AGENT_ALLOW_UNVERIFIED": "off"}, strict=True)
        self.assertEqual(strict_publication["runtime"]["allow_unverified"], "off")

        del environment["FODEX_MODEL_SERVICE_VERSION"]
        with self.assertRaisesRegex(ValueError, "FODEX_MODEL_SERVICE_VERSION"):
            build_experiment_contract([task], runner, 420.0, environment, strict=True)

    def test_strict_batch_persists_contract_before_evaluation(self):
        task = self.root / "tasks" / "one"
        task.mkdir(parents=True)
        (task / "prompt.txt").write_text("problem", encoding="utf-8")
        runner = self.root / "run.sh"
        runner.write_text("#!/bin/sh\n", encoding="utf-8")
        output = self.root / "output"
        review = self.root / "review"
        environment = {
            "MODEL_NAME": "model-v1", "FODEX_MODEL_SERVICE_VERSION": "svc-v1",
            "LLM_BASE_URL": "https://model.example/v1", "LLM_BACKEND": "openai",
            "LLM_ENABLE_THINKING": "on", "LLM_THINKING_FORMAT": "top_level",
            "AGENT_SKILLS": "off",
            "AGENT_MAX_ROUNDS": "3", "AGENT_DEADLINE_S": "360",
            "AGENT_RESERVE_S": "5", "AGENT_VERIFICATION_RESERVE_S": "30",
            "AGENT_MAX_TOKENS": "8192",
            "AGENT_CONTEXT_CHARS": "60000", "AGENT_CONTEXT_TOKENS": "60000",
            "AGENT_GUIDANCE_CHARS": "4000", "FODEX_VIVADO_BACKEND": "native",
            "FODEX_VIVADO_ROOT": "/vivado/2026.1",
            "FODEX_REQUIRED_VIVADO_VERSION": "2026.1",
            "FODEX_TARGET_PART": "part-one",
        }
        record = {
            "task_id": "one", "task_dir": str(task), "status": "GENERATED",
            "wall_s": 1.0, "llm_calls": [], "llm_unfinished": 0,
            "solution_nonempty": True, "solution_sha256": "a" * 64,
        }
        collection = {
            "status": "unchanged", "candidate_catalog_ref": str(review / "candidates.json"),
            "counts": {"candidates_added": 0},
        }

        with patch.dict(os.environ, environment, clear=True), \
                patch("scripts.batch_eval.evaluate_task", return_value=record), \
                patch("scripts.batch_eval.collect_batch_candidates", return_value=collection):
            code = batch_main([
                "--strict-experiment", "--tasks-dir", str(task.parent),
                "--runner", str(runner), "--output-dir", str(output),
                "--experience-review-root", str(review),
            ])

        self.assertEqual(code, 0)
        contract = json.loads(
            (output / "experiment-contract.json").read_text(encoding="utf-8"))
        summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(contract, summary["experiment_contract"])

    def test_summary_comparison_keeps_official_formula_scores_separate(self):
        contract = {
            "schema_version": 1, "tasks": {"set_sha256": "tasks"},
            "model": {"name": "m"}, "budgets": {},
            "vivado": {}, "runtime": {},
            "skill": {"mode": "off", "content_sha256": "same"},
            "contract_sha256": "left",
        }
        other_contract = json.loads(json.dumps(contract))
        other_contract["skill"]["mode"] = "on"
        other_contract["contract_sha256"] = "right"
        left = {"experiment_contract": contract,
                "totals": {"initial_l3": 1, "final_l3": 2,
                           "initial_task_set_score": 0.7,
                           "final_task_set_score": 0.7,
                           "initial_capability_points": 21.0,
                           "final_capability_points": 21.0},
                "tasks": [{"task_id": "one", "initial_official_level": "L2",
                           "official_level": "L3"}]}
        right = {"experiment_contract": other_contract,
                 "totals": {"initial_l3": 2, "final_l3": 2,
                            "initial_task_set_score": 1.0,
                            "final_task_set_score": 1.0,
                            "initial_capability_points": 30.0,
                            "final_capability_points": 30.0},
                 "tasks": [{"task_id": "one", "initial_official_level": "L3",
                            "official_level": "L3"}]}

        comparison = compare_summaries(left, right)

        self.assertEqual(comparison["metrics"]["initial_l3"]["delta"], 1)
        self.assertEqual(comparison["metrics"]["final_l3"]["delta"], 0)
        self.assertEqual(
            comparison["metrics"]["final_capability_points"]["delta"], 9.0)

    def test_context_manifests_aggregate_by_exact_section(self):
        manifest = {
            'schema_version': 1,
            'measurement': 'exact_rendered_message_content',
            'total_chars': 10,
            'total_utf8_bytes': 12,
            'estimated_input_tokens': 268,
            'token_estimator': 'utf8_bytes_plus_128_per_rendered_message',
            'reusable_prefix': {
                'section_count': 2,
                'section_names': ['system_policy', 'original_specification'],
                'message_count': 2,
                'chars': 10,
                'utf8_bytes': 12,
                'estimated_input_tokens': 268,
                'sha256': 'sha256:' + '0' * 64,
            },
            'sections': [
                {'name': 'system_policy', 'role': 'system', 'chars': 4,
                 'utf8_bytes': 4},
                {'name': 'original_specification', 'role': 'user', 'chars': 6,
                 'utf8_bytes': 8},
            ],
        }
        trace = self.root / 'trace.jsonl'
        trace.write_text('\n'.join(json.dumps(event) for event in [
            {'tool': 'agent', 'event': 'started', 'model': 'fixture',
             'limits': {'context_chars': 60000}, 'skills_enabled': True},
            {'tool': 'llm', 'event': 'started', 'context_manifest': manifest},
            {'tool': 'llm', 'event': 'result', 'model': 'fixture',
             'tokens_in': 300, 'tokens_out': 4,
             'cached_tokens_in': 100, 'cache_write_tokens_in': 50,
             'context_manifest': manifest},
        ]))
        parsed = parse_trace(trace)
        self.assertEqual(parsed['runtime_configuration']['model'], 'fixture')
        record = {'task_id': 'one', 'status': 'GENERATED', 'wall_s': 1, **parsed}
        totals = aggregate([record], {})['totals']
        self.assertEqual(totals['context_chars'], 10)
        self.assertEqual(totals['context_utf8_bytes'], 12)
        self.assertEqual(totals['context_measurement_missing_calls'], 0)
        self.assertEqual(totals['estimated_input_tokens'], 268)
        self.assertEqual(totals['estimated_input_missing_calls'], 0)
        self.assertEqual(totals['reported_input_exceeds_estimate_calls'], 1)
        self.assertEqual(totals['cached_tokens_in'], 100)
        self.assertEqual(totals['cache_write_tokens_in'], 50)
        self.assertEqual(totals['cache_hit_rate'], 0.3333)
        self.assertEqual(totals['reusable_prefix_calls'], 1)
        self.assertEqual(totals['structurally_repeated_prefix_calls'], 0)
        self.assertEqual(totals['context_section_chars'], {
            'original_specification': 6, 'system_policy': 4})

    def test_missing_or_inconsistent_context_measurement_stays_unknown(self):
        invalid = {'schema_version': 1,
                   'measurement': 'exact_rendered_message_content',
                   'total_chars': 9, 'total_utf8_bytes': 9,
                   'sections': [{'name': 'system_policy', 'chars': 4,
                                 'utf8_bytes': 4}]}
        record = {'task_id': 'one', 'status': 'GENERATED', 'wall_s': 1,
                  'llm_calls': [
                      {'tokens_in': 3, 'tokens_out': 4, 'context_manifest': invalid},
                      {'tokens_in': 5, 'tokens_out': 6, 'context_manifest': None}],
                  'llm_unfinished': 0}
        totals = aggregate([record], {})['totals']
        self.assertIsNone(totals['context_chars'])
        self.assertEqual(totals['known_context_chars'], 0)
        self.assertEqual(totals['context_measurement_missing_calls'], 2)
        self.assertIsNone(totals['estimated_input_tokens'])
        self.assertEqual(totals['estimated_input_missing_calls'], 2)

    def test_repeated_prefix_potential_and_actual_cache_usage_are_distinct(self):
        manifest = {
            'schema_version': 1,
            'measurement': 'exact_rendered_message_content',
            'total_chars': 4,
            'total_utf8_bytes': 4,
            'estimated_input_tokens': 132,
            'token_estimator': 'utf8_bytes_plus_128_per_rendered_message',
            'reusable_prefix': {
                'section_count': 1,
                'section_names': ['system_policy'],
                'message_count': 1,
                'chars': 4,
                'utf8_bytes': 4,
                'estimated_input_tokens': 132,
                'sha256': 'sha256:' + 'a' * 64,
            },
            'sections': [
                {'name': 'system_policy', 'role': 'system',
                 'chars': 4, 'utf8_bytes': 4},
            ],
        }
        record = {
            'task_id': 'one', 'status': 'GENERATED', 'wall_s': 1,
            'llm_calls': [
                {'model': 'm', 'tokens_in': 200, 'tokens_out': 5,
                 'cached_tokens_in': 0, 'cache_write_tokens_in': 50,
                 'context_manifest': manifest},
                {'model': 'm', 'tokens_in': 200, 'tokens_out': 5,
                 'cached_tokens_in': 160, 'cache_write_tokens_in': 0,
                 'context_manifest': manifest},
            ],
            'llm_unfinished': 0,
        }
        totals = aggregate([record], {})['totals']
        self.assertEqual(totals['structurally_repeated_prefix_calls'], 1)
        self.assertEqual(totals['structurally_repeated_prefix_estimated_tokens'], 132)
        self.assertEqual(totals['cached_tokens_in'], 160)
        self.assertEqual(totals['cache_write_tokens_in'], 50)
        self.assertEqual(totals['cache_hit_rate'], 0.4)

    def test_nonzero_exit_cannot_be_hidden_by_stop_reason_or_output(self):
        record = {'stop_reason': 'verification_unavailable', 'solution_nonempty': True}
        self.assertEqual(classify(1, False, record, record), 'ERROR')
        self.assertEqual(classify(0, True, record, record), 'TIMEOUT')
        self.assertEqual(classify(0, False, record, record), 'GENERATED')
        self.assertEqual(classify(None, False, record, record), 'UNCONFIRMED')
        record['cleanup_error'] = 'failed'
        self.assertEqual(classify(0, False, record, record), 'ERROR')

    def test_cancelled_events_do_not_count_as_llm_usage(self):
        record = {'task_id': 'one', 'status': 'CANCELLED', 'wall_s': 2,
                  'cancellations': 1, 'llm_calls': []}
        result = aggregate([record], {})
        self.assertEqual(result['totals']['llm_calls'], 0)
        self.assertIsNone(result['totals']['tokens_out'])
        self.assertIsNone(result['totals']['cached_tokens_in'])
        self.assertEqual(result['totals']['cancelled'], 1)

    def test_unknown_usage_does_not_suppress_hash_bound_official_formula_score(self):
        record = {'task_id': 'one', 'status': 'GENERATED', 'wall_s': 2,
                  'official_level': 'L3',
                  'judge_result_source': 'external_hash_bound', 'llm_calls': [
                      {'tokens_in': 3, 'tokens_out': 4},
                      {'tokens_in': None, 'tokens_out': None}]}
        result = aggregate([record], {'generated_at': 'test', 'runner': 'test',
                                     'tasks_dir': 'test', 'output_dir': 'test'})
        self.assertIsNone(result['totals']['tokens_out'])
        self.assertEqual(result['totals']['known_tokens_out'], 4)
        self.assertEqual(result['totals']['usage_missing_calls'], 1)
        self.assertIsNone(result['totals']['initial_compile_rate'])
        self.assertEqual(result['official_scoring']['final']['capability_points'], 30.0)
        self.assertEqual(result['totals']['final_capability_points'], 30.0)
        self.assertEqual(result['tasks'][0]['final_official_score'], 1.0)
        self.assertIn('pass@1', render_markdown(result))

    def test_comparison_markdown_displays_total_and_each_task_score(self):
        comparison = {
            'status': 'comparable',
            'change': 'skill_toggle',
            'metrics': {
                'final_capability_points': {
                    'reference': 21.0, 'candidate': 30.0, 'delta': 9.0},
                'final_task_set_score': {
                    'reference': 0.7, 'candidate': 1.0, 'delta': 0.3},
                'initial_capability_points': {
                    'reference': 6.0, 'candidate': 21.0, 'delta': 15.0},
                'initial_task_set_score': {
                    'reference': 0.2, 'candidate': 0.7, 'delta': 0.5},
            },
            'tasks': [{
                'task_id': 'one',
                'initial_level': ['L1', 'L2'],
                'final_level': ['L2', 'L3'],
                'initial_exclusion': [None, None],
                'final_exclusion': [None, None],
                'initial_coefficient': [0.2, 0.7],
                'final_coefficient': [0.7, 1.0],
            }],
        }

        report = render_comparison_markdown(comparison)

        self.assertIn('Final capability score (out of 30) | 21.0 | 30.0 | 9.0', report)
        self.assertIn('| one | 0.2 (L1) | 0.7 (L2) | 0.7 (L2) | 1.0 (L3) | 0.3 |', report)

    def test_missing_hash_bound_judge_keeps_official_formula_score_unknown(self):
        record = {'task_id': 'one', 'status': 'GENERATED', 'wall_s': 2,
                  'official_level': 'L3', 'llm_calls': []}

        result = aggregate([record], {})

        self.assertFalse(result['official_scoring']['final']['complete'])
        self.assertIsNone(result['totals']['final_capability_points'])

    def test_collection_handles_invalid_result_and_hashes_actual_output(self):
        out = self.root / 'task/out'
        out.mkdir(parents=True)
        (out / 'solution.v').write_text('module m; endmodule')
        (out / 'solve-result.json').write_text('[]')
        record = collect_task(Path('task'), self.root)
        self.assertEqual(record['status'], 'ERROR')
        self.assertEqual(len(record['solution_sha256']), 64)
        (out / 'solve-result.json').write_text('{"official_level":"L3","solution_sha256":"fake"}')
        record = collect_task(Path('task'), self.root)
        self.assertEqual(record['status'], 'UNCONFIRMED')
        self.assertIsNone(record['official_level'])
        self.assertNotEqual(record['solution_sha256'], 'fake')

    def test_launch_failure_is_recorded_without_aborting_batch(self):
        work = self.root / 'work'
        work.mkdir()
        with patch('scripts.batch_eval.run_runner', side_effect=FileNotFoundError):
            record = evaluate_task(Path('task'), work, Path('missing'), 1)
        self.assertEqual(record['status'], 'ERROR')
        self.assertEqual(record['runner_error'], 'FileNotFoundError')
        self.assertTrue((work / 'task/execution.json').is_file())

    def test_legacy_collection_retains_exit_evidence_not_old_classification(self):
        out = self.root / 'task/out'
        out.mkdir(parents=True)
        (out / 'solution.v').write_text('module m; endmodule')
        (self.root / 'summary.json').write_text(json.dumps({'tasks': [
            {'task_id': 'task', 'runner_exit_code': 0, 'timed_out': False,
             'wall_s': 4, 'status': 'EMPTY'}]}))
        record = collect_task(Path('task'), self.root)
        self.assertEqual(record['status'], 'GENERATED')
        self.assertEqual(record['wall_s'], 4)
        self.assertEqual(record['execution_source'], 'legacy_summary')

    def test_interrupted_call_keeps_total_usage_unknown(self):
        trace = self.root / 'trace.jsonl'
        trace.write_text('\n'.join(json.dumps(e) for e in [
            {'tool': 'llm', 'event': 'started'},
            {'tool': 'agent', 'event': 'cancelled'}]))
        record = {'task_id': 'one', 'wall_s': 5, 'status': 'CANCELLED', **parse_trace(trace)}
        successful = {'task_id': 'two', 'wall_s': 1, 'status': 'GENERATED',
                      'llm_calls': [{'tokens_in': 10, 'tokens_out': 20}]}
        totals = aggregate([record, successful], {})['totals']
        self.assertEqual(totals['llm_unfinished'], 1)
        self.assertEqual(totals['llm_calls'], 1)
        self.assertEqual(totals['known_tokens_out'], 20)
        self.assertIsNone(totals['tokens_out'])

    @unittest.skipUnless(os.name == "posix", "Shell/process-group execution is a POSIX contract")
    def test_real_local_runner_and_collection_preserve_execution_evidence(self):
        runner = self.root / 'runner.sh'
        runner.write_text('#!/bin/sh\nprintf "module m; endmodule" > "$2/solution.v"\n')
        runner.chmod(0o700)
        task = self.root / 'task'
        task.mkdir()
        work = self.root / 'work'
        work.mkdir()
        record = evaluate_task(task, work, runner, 2)
        self.assertEqual(record['status'], 'GENERATED')
        self.assertEqual(collect_task(task, work), record)
        with self.assertRaises(FileExistsError):
            evaluate_task(task, work, runner, 2)

    def test_collect_only_updates_default_candidate_catalog(self):
        task = self.root / "source-task"
        task.mkdir()
        output = self.root / "batch"
        out = output / task.name / "out"
        out.mkdir(parents=True)
        (out / "solution.v").write_text("module m; endmodule\n", encoding="utf-8")
        (output / "summary.json").write_text(json.dumps({
            "tasks": [{
                "task_id": task.name,
                "task_dir": str(task),
                "runner_exit_code": 0,
                "timed_out": False,
                "wall_s": 1,
                "status": "GENERATED",
            }],
        }), encoding="utf-8")
        review = self.root / "review"

        with patch.dict(os.environ, {"FODEX_EXPERIENCE_REVIEW_ROOT": ""}), \
                patch("scripts.batch_eval.DEFAULT_REVIEW_ROOT", review):
            code = batch_main([
                "--collect-only",
                "--output-dir", str(output),
            ])

        self.assertEqual(code, 0)
        self.assertTrue((review / "candidates.json").is_file())
        summary = json.loads((output / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["experience_candidate_collection"]["status"], "updated")
        self.assertIn(
            "## Experience candidate collection",
            (output / "report.md").read_text(encoding="utf-8"))

    @unittest.skipUnless(os.name == "posix", "Shell runner environment is a POSIX contract")
    def test_batch_passes_review_root_to_each_runner(self):
        tasks = self.root / "tasks"
        task = tasks / "one"
        task.mkdir(parents=True)
        (task / "prompt.txt").write_text("Implement module m.", encoding="utf-8")
        runner = self.root / "runner.sh"
        runner.write_text(
            "#!/bin/sh\n"
            "printf '%s' \"$FODEX_EXPERIENCE_REVIEW_ROOT\" > \"$2/review-root.txt\"\n"
            "printf 'module m; endmodule\\n' > \"$2/solution.v\"\n",
            encoding="utf-8")
        runner.chmod(0o700)
        output = self.root / "batch"
        review = self.root / "review"

        code = batch_main([
            "--tasks-dir", str(tasks), "--runner", str(runner),
            "--output-dir", str(output), "--experience-review-root", str(review),
        ])

        self.assertEqual(code, 0)
        self.assertEqual(
            (output / "one/out/review-root.txt").read_text(), str(review.resolve()))


if __name__ == '__main__':
    unittest.main()
