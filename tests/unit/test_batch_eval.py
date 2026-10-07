"""Offline regression for batch evidence and accounting; no model requests."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.batch_eval import (aggregate, classify, collect_task, evaluate_task,
                               fresh_dir, main as batch_main, parse_trace,
                               render_markdown, tail_lines)


class BatchEvaluationTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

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

    def test_unknown_usage_and_official_score_are_not_fabricated(self):
        record = {'task_id': 'one', 'status': 'GENERATED', 'wall_s': 2,
                  'official_level': 'L3', 'llm_calls': [
                      {'tokens_in': 3, 'tokens_out': 4},
                      {'tokens_in': None, 'tokens_out': None}]}
        result = aggregate([record], {'generated_at': 'test', 'runner': 'test',
                                     'tasks_dir': 'test', 'output_dir': 'test'})
        self.assertIsNone(result['totals']['tokens_out'])
        self.assertEqual(result['totals']['known_tokens_out'], 4)
        self.assertEqual(result['totals']['usage_missing_calls'], 1)
        self.assertIsNone(result['score_hint']['capability_points'])
        self.assertNotIn('Pass@1', render_markdown(result))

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
