"""Opt-in WSL/Windows integration: real Vivado feedback and Windows cancellation."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch
import uuid

from agent.models.base import Completion
from agent.run.workspace import Workspace
from adapter.windows import bridge
from adapter.windows.bridge import WindowsConfig, translate
from agent.run.artifacts import RunArtifacts
from agent.run.events import Events
from agent.solver.runtime import Limits, Runtime
from agent.verification.selftest_flow import verify_selftest

check_candidate = bridge.verify_candidate

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.environ.get('FODEX_TEST_WINDOWS_VIVADO_ROOT'),
                     'Set FODEX_TEST_WINDOWS_VIVADO_ROOT for real Windows bridge tests')
class RealWindowsBridgeTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            'FODEX_VIVADO_BACKEND': 'windows',
            'FODEX_WINDOWS_VIVADO_ROOT': os.environ['FODEX_TEST_WINDOWS_VIVADO_ROOT']})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_dut_only_candidate_returns_logs_and_synthesis_artifacts(self):
        result = check_candidate(ROOT / 'examples/counter/counter.v', top='counter', timeout=120)
        self.assertEqual(result.status, 'passed', result.summary)
        report = result.evidence['report']
        self.assertEqual(report['simulation'], 'not_run')
        self.assertIsNone(report['official_level'])
        self.assertEqual([s['name'] for s in report['stages']],
                         ['preflight', 'compile', 'elaborate', 'synthesize'])
        self.assertTrue(Path(report['artifacts']['synthesized.dcp']).is_file())
        print(f'\nWindows DUT evidence: {report["result_file"]}', flush=True)

    def test_real_compile_feedback_repairs_then_archives_full_flow(self):
        example = ROOT / 'examples/counter'
        good = (example / 'counter.v').read_text()
        bad = good.replace('endmodule', 'assign broken = ;\nendmodule')
        bench = (example / 'tb_counter.sv').read_text().replace('tb_counter', 'tb_fodex')
        content = json.dumps({'requirements': [{'id': 'counter', 'requirement':
            'Synchronous reset, enable, hold and 4-bit wraparound',
            'checks': ['reset', 'enable', 'hold', 'wrap']}], 'testbench': bench})

        class ScriptedModel:
            name = 'scripted-bridge-integration'
            def __init__(self):
                self.requests = []
            def complete(self, messages, **kwargs):
                self.requests.append(messages)
                return Completion([content, bad, good][len(self.requests) - 1], self.name, 'stop')

        model = ScriptedModel()
        folder = Path(os.environ.get('FODEX_TEST_ARTIFACT_ROOT', tempfile.gettempdir())) / 'windows-feedback' / uuid.uuid4().hex
        folder.mkdir(parents=True)
        output = Workspace(folder)
        archive = RunArtifacts(folder / 'runs', 'integration', {'test_id': self.id()})
        events = Events(folder / 'trace.jsonl')
        try:
            from functools import partial
            summary = Runtime(model, check_candidate, Limits(deadline_s=300),
                              selftest_mode='generate', availability=bridge.availability,
                              simulation_verifier=partial(verify_selftest, run_design=bridge.run_flow,
                                                          check_availability=bridge.availability)).solve(
                prompt='Implement counter: 4-bit synchronous active-high reset, enable increments; otherwise hold.',
                interface='module counter(input wire clk, input wire rst, input wire en, output reg [3:0] count);',
                output=output, events=events, archive=archive)
        finally:
            events.close()
        self.assertEqual(summary['stop_reason'], 'checks_passed', summary)
        self.assertEqual(summary['selected_attempt'], 2)
        self.assertIsNone(summary['official_level'])
        self.assertEqual(len(model.requests), 3)
        self.assertIn('VRFC', json.dumps(model.requests[-1]))
        reports = [json.loads(p.read_text()) for p in sorted(archive.path.glob('attempts/*/verification/vivado-result.json'))]
        self.assertEqual(len(reports), 2)
        failed, passed = reports
        self.assertEqual(failed['current_stage'], 'compile')
        self.assertFalse(failed['success'])
        self.assertTrue(passed['success'])
        self.assertEqual(passed['vivado_version'], '2026.1')
        self.assertEqual(passed['part'], 'xczu3eg-sbva484-1-e')
        self.assertEqual([s['name'] for s in passed['stages']],
                         ['preflight', 'compile', 'elaborate', 'simulate', 'synthesize'])
        simulation = next(s for s in passed['stages'] if s['name'] == 'simulate')
        self.assertIn('CHECKS=67', Path(simulation['log']).read_text())
        for report in reports:
            self.assertTrue(all(Path(s['log']).is_file() for s in report['stages']))
        self.assertTrue(all(Path(p).is_file() for p in passed['artifacts'].values()))
        self.assertEqual([i['sha256'] for i in failed['inputs'] if i['role'] == 'tb'],
                         [i['sha256'] for i in passed['inputs'] if i['role'] == 'tb'])
        self.assertNotIn('error_memory', failed)
        print(f'\nWindows repair evidence: {folder}', flush=True)

    def test_windows_job_kills_descendant_on_cancel_and_lost_lease(self):
        config = WindowsConfig.from_env()
        for mode in ('cancel', 'lost_lease'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory(prefix='fodex-job-probe-') as directory:
                folder = Path(directory)
                (folder / 'heartbeat').write_text('1')
                command = config.command(folder)
                command[-2] = 'tests.fixtures.windows_job_probe'
                process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
                try:
                    until = time.monotonic() + 8
                    while not (folder / 'pid.json').is_file() and process.poll() is None and time.monotonic() < until:
                        time.sleep(0.05)
                    self.assertTrue((folder / 'pid.json').is_file())
                    child = json.loads((folder / 'pid.json').read_text())['child']
                    if mode == 'cancel':
                        (folder / 'cancel').touch()
                    output, _ = process.communicate(timeout=12)
                    self.assertEqual(process.returncode, 124, output.decode(errors='replace'))
                    # Inspect the actual Windows child, not the WSL launcher PID.
                    inspector = folder / 'inspect.py'
                    inspector.write_text(
                        'import ctypes\nfrom ctypes import wintypes\n'
                        'k=ctypes.WinDLL("kernel32",use_last_error=True)\n'
                        'k.OpenProcess.argtypes=[wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]\n'
                        'k.OpenProcess.restype=wintypes.HANDLE\n'
                        'k.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD]\n'
                        'k.CloseHandle.argtypes=[wintypes.HANDLE]\n'
                        f'h=k.OpenProcess(0x100000,False,{child})\n'
                        'if h:\n result=k.WaitForSingleObject(h,2000); k.CloseHandle(h); assert result==0,result\n'
                        'else:\n assert ctypes.get_last_error()==87,ctypes.get_last_error()\n', encoding='utf-8')
                    inspected = subprocess.run([str(config.python), '-B', translate(inspector, 'w')],
                                               capture_output=True, timeout=8)
                    self.assertEqual(inspected.returncode, 0, inspected.stderr.decode(errors='replace'))
                finally:
                    (folder / 'cancel').touch()
                    if process.poll() is None:
                        process.wait(timeout=12)
                    if process.stdout is not None:
                        process.stdout.close()
