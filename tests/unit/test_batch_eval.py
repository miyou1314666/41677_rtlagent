"""Offline regression for batch evidence and accounting; no model requests."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.batch_eval import (aggregate, classify, collect_task, evaluate_task,
                               fresh_dir, parse_trace, render_markdown)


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

    def test_context_manifests_aggregate_by_exact_section(self):
        manifest = {
            'schema_version': 1,
            'measurement': 'exact_rendered_message_content',
            'total_chars': 10,
            'total_utf8_bytes': 12,
            'sections': [
                {'name': 'system_policy', 'chars': 4, 'utf8_bytes': 4},
                {'name': 'original_specification', 'chars': 6, 'utf8_bytes': 8},
            ],
        }
        trace = self.root / 'trace.jsonl'
        trace.write_text('\n'.join(json.dumps(event) for event in [
            {'tool': 'agent', 'event': 'started', 'model': 'fixture',
             'limits': {'context_chars': 60000}, 'skills_enabled': True},
            {'tool': 'llm', 'event': 'started', 'context_manifest': manifest},
            {'tool': 'llm', 'event': 'result', 'tokens_in': 3, 'tokens_out': 4,
             'context_manifest': manifest},
        ]))
        parsed = parse_trace(trace)
        self.assertEqual(parsed['runtime_configuration']['model'], 'fixture')
        record = {'task_id': 'one', 'status': 'GENERATED', 'wall_s': 1, **parsed}
        totals = aggregate([record], {})['totals']
        self.assertEqual(totals['context_chars'], 10)
        self.assertEqual(totals['context_utf8_bytes'], 12)
        self.assertEqual(totals['context_measurement_missing_calls'], 0)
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


if __name__ == '__main__':
    unittest.main()
