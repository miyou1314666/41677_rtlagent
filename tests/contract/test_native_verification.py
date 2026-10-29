"""Native verification result and license classification contracts; no live tools."""
from pathlib import Path
import unittest
from unittest.mock import patch

from agent.tools.types import ToolResult
from agent.verification import base, candidate


class NativeVerificationContractTests(unittest.TestCase):
    def test_native_backend_uses_shared_observation_type(self):
        self.assertIs(base.ToolResult, ToolResult)
        with patch('agent.tools.vivado.candidate.discover_tools', side_effect=ValueError('missing tools')):
            capability = candidate.availability()
            result = candidate.verify_candidate(Path('rtl.sv'), top='top', timeout=1)
        for observation in (capability, result):
            self.assertIs(type(observation), ToolResult)
            self.assertEqual(observation.status, 'unavailable')

    def test_valid_license_notice_does_not_hide_rtl_failure(self):
        from agent.tools.vivado.candidate import license_failure
        notice = ('INFO: [Common 17-3922] A valid Vivado Design Suite BASIC license has been detected. '
                  'Your current license is active and will expire on 27-sep-2027.')
        self.assertFalse(license_failure(notice + '\nERROR: [VRFC 10-4982] syntax error'))
        for failure in ('License checkout failed', 'ERROR: FlexNet Licensing error',
                        'Unable to obtain a license', 'License expired'):
            self.assertTrue(license_failure(failure), failure)
