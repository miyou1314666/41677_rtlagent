"""HTTP readiness must not advertise an unusable worker configuration."""

import os
import unittest
from unittest.mock import Mock, patch

from agent import config
from serve.api import prepare_client, main


class APIPreflightTests(unittest.TestCase):
    def setUp(self):
        self.manifest = config.load_manifest()
        self.environment = config.resolve_environment({}, manifest=self.manifest)

    def test_prepares_the_declared_client_and_existing_worker_tokenizer(self):
        client = Mock()
        with patch('serve.api.ChatClient.from_env', return_value=client) as factory, \
                patch('serve.api.configured_token_counter') as tokenizer:
            self.assertIs(prepare_client(self.manifest, self.environment), client)
        factory.assert_called_once_with(environment=self.environment,
                                        generation=self.manifest['generation'])
        tokenizer.assert_called_once_with(client, self.manifest['context']['tokenizer'],
                                           root=config.MANIFEST_PATH.parent)

    def test_invalid_worker_budget_is_rejected_before_loading_the_client(self):
        with patch('serve.api.ChatClient.from_env') as factory:
            with self.assertRaises(ValueError):
                prepare_client(self.manifest, {**self.environment, 'AGENT_DECODE_TOKENS_PER_S': '-1'})
        factory.assert_not_called()

    def test_mock_backend_is_rejected_for_formal_http(self):
        with self.assertRaisesRegex(ValueError, 'LLM_BACKEND=openai'):
            prepare_client(self.manifest, {**self.environment, 'LLM_BACKEND': 'mock'})

    def test_tokenizer_failure_prevents_binding_the_http_port(self):
        with patch.dict(os.environ, {'FPGACHINA_TOKEN': 'fixture-token'}, clear=True), \
                patch('serve.api.configured_token_counter', side_effect=ValueError('invalid tokenizer')), \
                patch('serve.api.create_server') as bind, patch('sys.stderr'), \
                self.assertRaises(SystemExit) as error:
            main([])
        self.assertEqual(error.exception.code, 2)
        bind.assert_not_called()
