"""Operator selection and live-process provenance without GPU access."""

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from serve.operators import runtime


MANIFEST = {'serving': {'port': 8000, 'llama_cpp': {'operator_profile': runtime.PROFILE}}}


class OperatorRuntimeTests(unittest.TestCase):
    def test_default_profile_is_optimized_and_unknown_profiles_fail(self):
        self.assertEqual(runtime.selected_profile(MANIFEST, {}), runtime.PROFILE)
        with self.assertRaises(ValueError):
            runtime.select(MANIFEST, {'FODEX_OPERATOR_PROFILE': 'typo'})

    def test_missing_build_and_conflicting_server_are_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(ValueError, 'missing or incomplete'):
                runtime.select(MANIFEST, {'FODEX_OPERATOR_RUNTIME': folder}, validate=True)
            with self.assertRaisesRegex(ValueError, 'conflicts'):
                runtime.select(MANIFEST, {'FODEX_OPERATOR_RUNTIME': folder,
                                          'LLAMA_SERVER': '/opt/llamacpp/llama-server'})

    def test_selected_profile_enforces_research_flags_for_shared_service(self):
        env = {name: '1' for name in runtime.DISABLED_FLAGS}
        env['LD_LIBRARY_PATH'] = '/platform/lib'
        runtime.configure_environment(env, {'profile': runtime.PROFILE, 'runtime': '/optimized'})
        self.assertEqual(env['FODEX_DENSE_Q4_UNROLL'], '2')
        self.assertTrue(env['LD_LIBRARY_PATH'].startswith('/optimized:'))
        self.assertFalse(any(name in env for name in runtime.DISABLED_FLAGS))

    def test_live_identity_requires_correct_library_and_unroll(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            process = root / '123'
            process.mkdir()
            server = root / 'runtime/llama-server'
            library = root / 'runtime/libggml-hip.so'
            process.joinpath('cmdline').write_bytes(str(server).encode() + b'\0--port\0' + b'8000\0')
            process.joinpath('maps').write_text('0000-1111 r-xp 0 00:00 1 ' + str(library) + '\n')
            process.joinpath('environ').write_bytes(b'FODEX_DENSE_Q4_UNROLL=2\0')
            record = {'profile': runtime.PROFILE, 'runtime': str(server.parent)}
            with patch.object(runtime, 'select', return_value=(str(server), record)):
                self.assertEqual(runtime.verify_running(MANIFEST, {}, proc_root=root)['model_pid'], 123)
                process.joinpath('environ').write_bytes(b'FODEX_DENSE_Q4_UNROLL=4\0')
                with self.assertRaisesRegex(ValueError, 'flags differ'):
                    runtime.verify_running(MANIFEST, {}, proc_root=root)
                process.joinpath('environ').write_bytes(b'FODEX_DENSE_Q4_UNROLL=2\0')
                process.joinpath('maps').write_text('0000-1111 r-xp 0 00:00 1 /stock/libggml-hip.so\n')
                with self.assertRaisesRegex(ValueError, 'has not loaded'):
                    runtime.verify_running(MANIFEST, {}, proc_root=root)

    def test_build_source_manifest_matches_the_selected_historical_patch(self):
        profile = json.loads((runtime.ROOT / 'profile.json').read_text())
        self.assertEqual(runtime.sha(runtime.ROOT / 'vendor/ggml-f114f91.tar.gz'),
                         profile['source_archive_sha256'])
        self.assertEqual(profile['historical_hip_sha256'],
                         '64a23479cf8ba7a1dd330f75acf16be3351c766be10fa4d3773d8dd1a3b58267')
