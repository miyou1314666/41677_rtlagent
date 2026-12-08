"""Repair orchestration with scripted models/backends; no live tools or APIs."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.models.base import Completion
from agent.run.artifacts import RunArtifacts
from agent.run.events import Events
from agent.run.workspace import Workspace
from agent.solver.runtime import Limits, Runtime
from agent.verification.base import ToolResult
from tests.prompt_assertions import assert_numbered_source


SOURCE = ("module TopModule(input clk, input [7:0] d, output [7:0] q);\n"
          " always @(posedge clk) q <= d;\nendmodule\n")
CORRECT = SOURCE.replace('output ', 'output reg ')
BAD_LITERAL = SOURCE.replace(
    'q <= d;', "if (d[7]) q <= 8'd-128; else q <= d;")
CORRECT_LITERAL = BAD_LITERAL.replace("8'd-128", "-9'sd128")
PROMPT = 'Implement TopModule. At each rising edge of clk, q receives the 8-bit input d.'
INTERFACE = 'module TopModule(input clk, input [7:0] d, output [7:0] q);'
MISSING = 'ERROR: [VRFC 10-1280] procedural assignment to a non-register q is not permitted'
DUPLICATE = "ERROR: [VRFC 10-9336] redeclaration of ANSI port 'q' is not allowed"
SYNTAX = 'ERROR: [VRFC 10-4982] syntax error near end'


class RecordingModel:
    name = 'repair-test-model'

    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = []

    def complete(self, messages, **kwargs):
        self.calls.append((messages, kwargs))
        return Completion(next(self.replies), self.name, 'stop', 20, 10)


class RepairRuntimeTests(unittest.TestCase):
    def test_tool_repair_requires_time_to_reverify(self):
        original_runtime = Runtime
        for elapsed, expected_checks in ((100, 2), (880, 1)):
            with self.subTest(elapsed=elapsed):
                clock = [100.0]
                checks = []

                def build(model, verifier, limits, **kwargs):
                    def verify(source, **options):
                        checks.append(options['timeout'])
                        result = verifier(source, **options)
                        if len(checks) == 1:
                            clock[0] += elapsed
                        return result
                    return original_runtime(model, verify, limits, **kwargs)

                with patch(__name__ + '.Runtime', side_effect=build), \
                        patch('agent.solver.runtime.time.monotonic', side_effect=lambda: clock[0]):
                    result, output, _, model, _, _ = self.solve(
                        [SOURCE], [('compile', MISSING), (None, 'checked')],
                        limits=Limits(dynamic_budget=True, decode_tokens_per_s=50,
                                      model_context_tokens=32768, verification_reserve_s=71),
                        allow_unverified=True)
                self.assertEqual(len(checks), expected_checks)
                self.assertEqual(len(model.calls), 1)
                self.assertEqual(output.read('solution.v'),
                                 CORRECT if expected_checks == 2 else SOURCE)
                if expected_checks == 1:
                    self.assertEqual(result['stop_reason'], 'repair_budget_exhausted')

    def solve(self, replies, outcomes, *, rounds=3, skills_enabled=False,
              deadline_s=360, allow_unverified=False, limits=None, interface=INTERFACE,
              source_checker=None):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        output = Workspace(root / 'out')
        archive = RunArtifacts(root / 'runs', 'repair', {'problem': PROMPT})
        events = Events(root / 'trace.jsonl')
        self.addCleanup(events.close)
        model = RecordingModel(replies)
        calls = []
        outcomes = iter(outcomes)

        def verify(source, **kwargs):
            calls.append(source.read_text())
            outcome = next(outcomes)
            stage, diagnostic = outcome[:2]
            passed = stage is None
            evidence = root / f'verify-{len(calls)}'
            evidence.mkdir()
            records = []
            for name in ('preflight', 'compile', 'elaborate', 'synthesize'):
                log = evidence / f'{name}.log'
                log.write_text(diagnostic + '\n')
                failed = stage == name
                records.append({'name': name, 'log': str(log), 'returncode': int(failed),
                                'success': not failed, 'timed_out': False})
                if failed:
                    break
            report = {'success': passed, 'status': 'passed' if passed else 'failed',
                      'workdir': str(evidence), 'top': kwargs['top'], 'part': 'test-part',
                      'inputs': [{'role': 'rtl', 'sha256': hashlib.sha256(
                          source.read_bytes()).hexdigest()}], 'stages': records, 'artifacts': {}}
            if len(outcome) > 2:
                report['diagnostic'] = outcome[2]
            return ToolResult('passed' if passed else 'failed', diagnostic, not passed,
                              {'report': report})

        runtime = Runtime(model, verify, limits or Limits(rounds=rounds, deadline_s=deadline_s),
                          skills_enabled=skills_enabled,
                          allow_unverified=allow_unverified,
                          source_checker=source_checker)
        result = runtime.solve(prompt=PROMPT, interface=interface, output=output,
                               events=events, archive=archive)
        trace = [json.loads(line) for line in (root / 'trace.jsonl').read_text().splitlines()]
        return result, output, archive, model, calls, trace

    def test_declared_tool_child_has_fresh_evidence_without_a_model_call(self):
        for skills_enabled in (False, True):
            with self.subTest(skills_enabled=skills_enabled):
                result, output, archive, model, calls, trace = self.solve(
                    [SOURCE], [('compile', MISSING), (None, 'checked')],
                    skills_enabled=skills_enabled)
                self.assertEqual(output.read('solution.v'), CORRECT)
                self.assertEqual(result['selected_attempt'], 2)
                self.assertEqual(calls, [SOURCE, CORRECT])
                self.assertEqual(len(model.calls), 1)
                self.assertFalse((archive.path / 'calls/002.json').exists())
                generation = json.loads((archive.path /
                    'attempts/attempt_002/generation.json').read_text())
                self.assertEqual(generation['model_name'], 'not-invoked')
                self.assertEqual(generation['method'], 'declaration_tool')
                child = json.loads((archive.path /
                    'attempts/attempt_002/candidate-attempt.json').read_text())
                self.assertEqual(child['parent_attempt_id'], 'attempt_001')
                probe = json.loads((archive.path / 'repairs/002-declarations.json').read_text())
                self.assertEqual(probe['parent_hash'], 'sha256:' +
                                 hashlib.sha256(SOURCE.encode()).hexdigest())
                self.assertEqual(child['repair']['method'], 'declaration_tool')
                static = json.loads((archive.path /
                    'attempts/attempt_002/observations/static.json').read_text())
                self.assertEqual(static['status'], 'passed')
                verify = json.loads((archive.path /
                    'attempts/attempt_002/observations/vivado.json').read_text())
                self.assertEqual(verify['candidate_hash'], 'sha256:' +
                                 hashlib.sha256(CORRECT.encode()).hexdigest())
                self.assertEqual(verify['outcome'], 'passed')
                admitted = [event for event in trace
                            if event.get('phase') == 'candidate_repair' and
                            event['event'] in ('invoked', 'entered')]
                self.assertEqual(admitted[0]['execution'], 'host')
                self.assertEqual(len([event for event in trace if event['tool'] == 'llm'
                                      and event['event'] == 'started']), 1)
                projections = [event for event in trace
                               if event['tool'] == 'skill_projection'
                               and event['event'] == 'selected']
                self.assertEqual(len(projections), 1 if skills_enabled else 0)
                self.assertFalse(any(event['stage'] == 'candidate_repair'
                                     for event in projections))

    def test_negative_literal_failure_uses_model_repair_and_fresh_verification(self):
        def source_checker(path, **_kwargs):
            source = path.read_text(encoding='utf-8')
            digest = hashlib.sha256(source.encode()).hexdigest()
            if source == BAD_LITERAL:
                return ToolResult(
                    'failed', 'slang rejected a malformed decimal literal', True,
                    {'source_sha256': digest,
                     'diagnostic_code': 'DiagCode(ExpectedToken)'})
            return ToolResult('passed', 'slang accepted the repaired source',
                              evidence={'source_sha256': digest})

        result, output, archive, model, calls, trace = self.solve(
            [BAD_LITERAL, CORRECT_LITERAL], [(None, 'checked')],
            source_checker=source_checker)
        self.assertEqual(output.read('solution.v'), CORRECT_LITERAL)
        self.assertEqual(result['selected_attempt'], 2)
        self.assertEqual(calls, [CORRECT_LITERAL])
        self.assertEqual(len(model.calls), 2)
        generation = json.loads((archive.path /
            'attempts/attempt_002/generation.json').read_text())
        self.assertEqual(generation['method'], 'model')
        self.assertFalse((archive.path / 'repairs/002-negative-literals.json').exists())

    def test_duplicate_ansi_declaration_is_repaired_and_reverified(self):
        # A declaration after the process reaches the compiler: the static
        # prefix checker intentionally stops at the first executable statement.
        source = SOURCE.replace('endmodule', ' reg [7:0] q;\nendmodule')
        result, output, archive, model, calls, _ = self.solve(
            [source], [('compile', DUPLICATE), (None, 'checked')])
        self.assertEqual(result['selected_attempt'], 2)
        self.assertEqual(len(model.calls), 1)
        self.assertNotIn(' reg [7:0] q;', output.read('solution.v'))
        self.assertIn('output reg [7:0] q', calls[1])
        probe = json.loads((archive.path / 'repairs/002-declarations.json').read_text())
        self.assertEqual(len(probe['edits']), 2)

    def test_supplementary_ports_share_one_repair_and_fresh_verification(self):
        source = SOURCE.replace('output [7:0] q', 'output [7:0] q, output r').replace(
            'q <= d;', 'begin q <= d; r <= d[0]; end').replace(
            'endmodule', ' reg [7:0] q;\n reg r;\nendmodule')
        detail = {'summary': DUPLICATE, 'primary': {'summary': DUPLICATE},
                  'classification': {'category': 'rtl', 'execution_state': 'completed',
                                     'issues': [{'owner': 'candidate', 'kind': 'rtl_diagnostic',
                                                 'source_sha256': hashlib.sha256(source.encode()).hexdigest(),
                                                 'summary': DUPLICATE.replace("'q'", "'r'")}]}}
        for enabled in (False, True):
            with self.subTest(skills_enabled=enabled):
                result, output, archive, model, calls, _ = self.solve(
                    [source], [('compile', DUPLICATE, detail), (None, 'checked')],
                    rounds=2, skills_enabled=enabled,
                    interface=INTERFACE.replace('output [7:0] q', 'output [7:0] q, output r'))
                self.assertEqual(result['selected_attempt'], 2)
                self.assertEqual(len(model.calls), 1)
                self.assertEqual(len(calls), 2)
                self.assertEqual(len(archive.summary['attempts']), 2)
                repaired = output.read('solution.v')
                self.assertIn('output reg [7:0] q, output reg r', repaired)
                self.assertNotIn(' reg r;', repaired)
                self.assertNotIn(' reg [7:0] q;', repaired)
                self.assertEqual(calls[1], repaired)

    def test_failed_tool_child_is_only_a_best_effort_fallback(self):
        result, output, archive, model, calls, _ = self.solve(
            [SOURCE], [('compile', MISSING), ('compile', SYNTAX)],
            rounds=2, allow_unverified=True)
        self.assertEqual(calls, [SOURCE, CORRECT])
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(output.read('solution.v'), CORRECT)
        self.assertEqual(result['selected_attempt'], 2)
        self.assertTrue(result['unverified_publication'])
        self.assertEqual(result['verification'], 'failed')
        self.assertEqual(len(archive.summary['attempts']), 2)

    def test_tool_failure_returns_to_the_model_with_the_child_as_parent(self):
        repaired = CORRECT.replace('q <= d;', 'q <= d + 1;')
        result, output, archive, model, calls, _ = self.solve(
            [SOURCE, repaired], [('compile', MISSING), ('compile', SYNTAX), (None, 'checked')])
        self.assertEqual(result['selected_attempt'], 3)
        self.assertEqual(calls, [SOURCE, CORRECT, repaired])
        self.assertEqual(len(model.calls), 2)
        assert_numbered_source(self, model.calls[1][0][-1]['content'], CORRECT)
        child = json.loads((archive.path /
            'attempts/attempt_003/candidate-attempt.json').read_text())
        self.assertEqual(child['repair']['method'], 'model')

    def test_tool_does_not_add_rounds_beyond_existing_limit(self):
        result, output, archive, model, calls, _ = self.solve(
            [SOURCE], [('compile', MISSING)], rounds=1)
        self.assertEqual(output.read('solution.v'), '')
        self.assertEqual(len(archive.summary['attempts']), 1)
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(calls, [SOURCE])

    def test_other_errors_use_complete_source_with_stage_specific_time_caps(self):
        for stage, cap in (('compile', 45.0), ('synthesize', 90.0)):
            with self.subTest(stage=stage):
                result, _, archive, model, calls, _ = self.solve(
                    [SOURCE, CORRECT], [(stage, SYNTAX), (None, 'checked')],
                    limits=Limits(max_tokens=8192, repair_compile_timeout_s=45, repair_other_timeout_s=90))
                self.assertEqual(result['selected_attempt'], 2)
                self.assertIn('ONLY one complete verilog code fence', model.calls[1][0][0]['content'])
                # Preparing/recording the call consumes its allowance too.
                self.assertGreater(model.calls[1][1]['timeout'], 0)
                self.assertLessEqual(model.calls[1][1]['timeout'], cap)
                self.assertEqual(model.calls[1][1]['max_tokens'], 8192)
                self.assertEqual(calls, [SOURCE, CORRECT])
                record = json.loads((archive.path / 'calls/002.json').read_text())
                self.assertEqual(record['timeout_s'], model.calls[1][1]['timeout'])
                generation = json.loads((archive.path /
                    'attempts/attempt_002/generation.json').read_text())
                self.assertEqual(generation['parameters']['timeout_s'], model.calls[1][1]['timeout'])

    def test_model_repair_reserves_time_and_does_not_start_when_it_cannot(self):
        result, output, _, model, _, trace = self.solve(
            [SOURCE], [('compile', SYNTAX)], deadline_s=25)
        self.assertEqual(result['stop_reason'], 'repair_budget_exhausted')
        self.assertEqual(len(model.calls), 1)
        self.assertEqual(output.read('solution.v'), '')
        self.assertEqual(len([event for event in trace if event['tool'] == 'llm'
                              and event['event'] == 'started']), 1)

    def test_model_repair_cap_is_reduced_by_the_remaining_budget(self):
        result, _, _, model, _, _ = self.solve(
            [SOURCE, CORRECT], [('compile', SYNTAX), (None, 'checked')], deadline_s=45)
        self.assertEqual(result['selected_attempt'], 2)
        self.assertGreater(model.calls[1][1]['timeout'], 0)
        self.assertLessEqual(model.calls[1][1]['timeout'], 10)

    def test_rejected_patch_forces_complete_source_even_for_a_large_parent(self):
        source = SOURCE + '// ' + 'large parent ' * 700 + 'end of comment\n'
        corrected = source.replace('output ', 'output reg ')
        invalid = '```diff\n--- previous.sv\n+++ revised.sv\n@@ -1 +1 @@\n-missing\n+changed\n```'
        result, _, archive, model, calls, trace = self.solve(
            [source, invalid, corrected], [('compile', SYNTAX), (None, 'checked')])
        self.assertEqual(result['selected_attempt'], 2)
        self.assertIn('ONLY one complete verilog code fence', model.calls[1][0][0]['content'])
        self.assertIn('ONLY one complete verilog code fence', model.calls[2][0][0]['content'])
        assert_numbered_source(self, model.calls[2][0][-1]['content'], source)
        recovery = model.calls[2][0][-1]['content']
        self.assertIn('#### Error 1: ' + SYNTAX.removeprefix('ERROR: '), recovery)
        self.assertIn('was rejected and was not applied', recovery)
        self.assertIn('Return the complete corrected RTL', recovery)
        self.assertEqual(len(archive.summary['attempts']), 2)
        self.assertEqual(calls, [source, corrected])
        rejected = [event for event in trace if event['tool'] == 'extract_rtl'
                    and event.get('rc') == 1]
        self.assertEqual(len(rejected), 1)
