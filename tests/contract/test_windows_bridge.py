"""Transport contracts independent of Windows/Vivado availability."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from adapter.windows import bridge
from adapter.windows.protocol import digest, export_report, import_report, write_json
from agent.tools.types import ToolResult
from agent.verification import base, candidate
from adapter.windows.bridge import BridgeError, WindowsConfig


class BundleTests(unittest.TestCase):
    def test_candidate_latch_policy_is_forwarded_without_adapter_policy_decisions(self):
        response = {"observation": {"status": "unavailable", "summary": "probe", "retryable": False},
                    "report": None, "transport_dir": "fixture"}
        for allowed in (False, True):
            with self.subTest(allowed=allowed), patch(
                    "adapter.windows.bridge.invoke", return_value=response) as invoke:
                bridge.verify_candidate(Path("fixture.sv"), top="TopModule", timeout=1,
                                        allow_latches=allowed)
                self.assertIs(invoke.call_args.kwargs["allow_latches"], allowed)

    def test_candidate_worker_passes_the_existing_latch_field_to_core(self):
        import json
        from adapter.windows import worker
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "inputs").mkdir()
            source = root / "inputs" / "dut.sv"
            source.write_text("module TopModule; endmodule")
            request = {"schema_version": 1, "timeout": 1, "mode": "candidate",
                       "request_id": "fixture", "vivado_root": "D:/Vivado", "top": "TopModule",
                       "part": "part", "required_version": "2026.1", "allow_latches": True,
                       "inputs": [{"name": "dut.sv", "role": "rtl", "sha256": digest(source)}]}
            (root / "request.json").write_text(json.dumps(request))
            with patch.dict(os.environ, {}), patch.object(worker, "contain_current_process"), \
                    patch.object(worker.threading, "Thread"), \
                    patch("agent.tools.vivado.candidate.verify_candidate",
                          return_value=ToolResult("unavailable", "probe")) as verify:
                worker.serve_request(root)
            self.assertIs(verify.call_args.kwargs["allow_latches"], True)

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.source = self.root / 'candidate.sv'
        self.source.write_text('module candidate; endmodule')
        self.log = self.root / 'compile.log'
        self.log.write_text('ERROR: intentional fixture')
        self.inputs = [{'role': 'rtl', 'path': str(self.source), 'sha256': digest(self.source)}]
        self.report = {'success': False, 'status': 'failed', 'current_stage': 'compile',
                       'inputs': self.inputs, 'workdir': str(self.root),
                       'result_file': str(self.root / 'result.json'),
                       'stages': [{'name': 'compile', 'log': str(self.log)}]}
        write_json(self.report['result_file'], self.report)
        self.bundle = self.root / 'bundle'
        self.payload = export_report(self.report, self.bundle)

    def test_roundtrip_preserves_failure_and_localizes_evidence(self):
        result = import_report(self.payload, self.bundle, self.inputs)
        self.assertFalse(result['success'])
        self.assertEqual(result['inputs'], self.inputs)
        self.assertEqual(Path(result['stages'][0]['log']).read_text(), 'ERROR: intentional fixture')
        self.assertEqual(result['transport'], 'wsl-windows')
        self.assertTrue(Path(result['result_file']).is_file())

    def test_rejects_changed_source_and_artifact(self):
        self.source.write_text('changed')
        with self.assertRaisesRegex(ValueError, 'Source changed'):
            import_report(self.payload, self.bundle, self.inputs)
        (self.bundle / 'stage-0.log').write_text('tampered')
        with self.assertRaisesRegex(ValueError, 'integrity'):
            import_report(self.payload, self.bundle, self.inputs)

    def test_rejects_escaped_and_undeclared_artifacts(self):
        self.payload['files']['../outside'] = 'bad'
        with self.assertRaisesRegex(ValueError, 'name'):
            import_report(self.payload, self.bundle, self.inputs)
        self.payload['files'].pop('../outside')
        self.payload['report']['stages'][0]['log'] = 'not-declared'
        with self.assertRaisesRegex(ValueError, 'Undeclared'):
            import_report(self.payload, self.bundle, self.inputs)

    def test_cannot_accept_different_input_or_success_without_inputs(self):
        self.payload['report']['inputs'][0]['sha256'] = '0' * 64
        with self.assertRaisesRegex(ValueError, 'different inputs'):
            import_report(self.payload, self.bundle, self.inputs)
        self.payload['report'].update(inputs=[], success=True)
        with self.assertRaisesRegex(ValueError, 'provenance'):
            import_report(self.payload, self.bundle, self.inputs)

    def test_candidate_latch_policy_is_forwarded_without_adapter_policy_decisions(self):
        response = {"observation": {"status": "unavailable", "summary": "probe", "retryable": False},
                    "report": None, "transport_dir": "fixture"}
        for allowed in (False, True):
            with self.subTest(allowed=allowed), patch(
                    "adapter.windows.bridge.invoke", return_value=response) as invoke:
                bridge.verify_candidate(Path("fixture.sv"), top="TopModule", timeout=1,
                                        allow_latches=allowed)
                self.assertIs(invoke.call_args.kwargs["allow_latches"], allowed)


    def test_candidate_worker_passes_the_existing_latch_field_to_core(self):
        import json
        from adapter.windows import worker
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "inputs").mkdir()
            source = root / "inputs" / "dut.sv"
            source.write_text("module TopModule; endmodule")
            request = {"schema_version": 1, "timeout": 1, "mode": "candidate",
                       "request_id": "fixture", "vivado_root": "D:/Vivado", "top": "TopModule",
                       "part": "part", "required_version": "2026.1", "allow_latches": True,
                       "inputs": [{"name": "dut.sv", "role": "rtl", "sha256": digest(source)}]}
            (root / "request.json").write_text(json.dumps(request))
            with patch.dict(os.environ, {}), patch.object(worker, "contain_current_process"), \
                    patch.object(worker.threading, "Thread"), \
                    patch("agent.tools.vivado.candidate.verify_candidate",
                          return_value=ToolResult("unavailable", "probe")) as verify:
                worker.serve_request(root)
            self.assertIs(verify.call_args.kwargs["allow_latches"], True)



class RoutingTests(unittest.TestCase):
    def test_candidate_timing_is_explicitly_forwarded(self):
        response = {'observation': {'status': 'passed', 'summary': 'checked', 'retryable': False},
                    'transport_dir': 'external-test-evidence'}
        for enabled in (False, True):
            with patch('adapter.windows.bridge.invoke', return_value=response) as invoke:
                bridge.verify_candidate(Path('rtl.sv'), top='top', timeout=10,
                                        timing_report=enabled)
            self.assertIs(invoke.call_args.kwargs['timing_report'], enabled)

    def test_backends_share_observation_type(self):
        self.assertIs(base.ToolResult, ToolResult)
        with patch('agent.tools.vivado.candidate.discover_tools', side_effect=ValueError('missing tools')):
            native_capability = candidate.availability()
            native_result = candidate.verify_candidate(Path('rtl.sv'), top='top', timeout=1)
        with patch('adapter.windows.bridge.WindowsConfig.from_env', side_effect=BridgeError('missing tools')):
            windows_capability = bridge.availability()
        response = {'observation': {'status': 'failed', 'summary': 'syntax error', 'retryable': True},
                    'transport_dir': 'external-test-evidence'}
        with patch('adapter.windows.bridge.invoke', return_value=response):
            windows_result = bridge.verify_candidate(Path('rtl.sv'), top='top', timeout=1)
        for result in (native_capability, native_result, windows_capability, windows_result):
            self.assertIs(type(result), ToolResult)
        self.assertEqual(native_capability, windows_capability)
        self.assertEqual(windows_result, base.ToolResult('failed', 'syntax error', True,
                                                      {'transport_dir': 'external-test-evidence'}))

    def test_valid_license_notice_does_not_hide_rtl_failure(self):
        from agent.tools.vivado.candidate import license_failure
        notice = ('INFO: [Common 17-3922] A valid Vivado Design Suite BASIC license has been detected. '
                  'Your current license is active and will expire on 27-sep-2027.')
        self.assertFalse(license_failure(notice + '\nERROR: [VRFC 10-4982] syntax error'))
        for failure in ('License checkout failed', 'ERROR: FlexNet Licensing error',
                        'Unable to obtain a license', 'License expired'):
            self.assertTrue(license_failure(failure), failure)

    def test_candidate_dispatch_and_availability(self):
        from agent import bootstrap
        from agent.solver.runtime import Limits
        expected = ToolResult('unavailable', 'license missing')
        with patch.dict(os.environ, {'FODEX_VIVADO_BACKEND': 'windows', 'LLM_BACKEND': 'mock'}), \
                patch('adapter.windows.bridge.availability', return_value=expected), \
                patch('adapter.windows.bridge.verify_candidate', return_value=expected) as verify:
            runtime = bootstrap.build_runtime(Limits())
            self.assertIs(runtime.availability(), expected)
            self.assertIs(runtime.verifier(Path('rtl.sv'), top='top', timeout=10), expected)
            verify.assert_called_once()

    def test_full_flow_backend_is_selected_without_incident_writer(self):
        from agent import bootstrap
        from agent.solver.runtime import Limits
        with patch.dict(os.environ, {'FODEX_VIVADO_BACKEND': 'windows', 'LLM_BACKEND': 'mock'}), \
                patch('adapter.windows.bridge.run_flow') as remote:
            selected = bootstrap.verification_backend(freeze=True)[2]
            self.assertIs(selected.func, remote)
            self.assertFalse(selected.keywords['read_environment'])

    def test_transport_failure_cannot_become_retryable_rtl_error(self):
        from adapter.windows.bridge import verify_candidate
        with patch('adapter.windows.bridge.invoke', side_effect=BridgeError('connection lost')):
            result = verify_candidate(Path('rtl.sv'), top='top', timeout=1)
        self.assertEqual(result.status, 'unavailable')
        self.assertFalse(result.retryable)

    def test_python_command_preserves_paths_as_separate_arguments(self):
        config = WindowsConfig(Path('/mnt/c/path with spaces/python.exe'), 'D:\\Vivado')
        with patch('adapter.windows.bridge.translate', side_effect=lambda p, target: str(p)):
            command = config.command(Path('/tmp/task with spaces'))
        self.assertEqual(command[0], '/mnt/c/path with spaces/python.exe')
        self.assertEqual(command[-1], '/tmp/task with spaces')
        self.assertNotIn('/c', command)


if __name__ == '__main__':
    unittest.main()
