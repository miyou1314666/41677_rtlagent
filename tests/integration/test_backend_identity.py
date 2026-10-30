"""A responding alias must not hide a different loaded weight or context."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agent.models.chat import ChatClient
from serve.backend import BackendIdentity
from serve.health import Readiness
from tests.integration.test_service import FakeOpener


class BackendIdentityTests(unittest.TestCase):
    def setUp(self):
        self.identity = BackendIdentity(Path("/weights/chosen.gguf"), "chosen", 32768, 1)
        self.props = {"model_path": "/weights/chosen.gguf", "model_alias": "chosen",
                      "total_slots": 1, "default_generation_settings": {"n_ctx": 32768}}

    def test_same_configuration_and_symlink_path_are_accepted(self):
        self.assertIsNone(self.identity.check(self.props))
        with tempfile.TemporaryDirectory() as folder:
            weights = Path(folder) / "weights.gguf"
            weights.touch()
            alias = Path(folder) / "alias.gguf"
            alias.symlink_to(weights)
            identity = BackendIdentity(weights.resolve(), "chosen", 32768, 1)
            self.assertIsNone(identity.check({**self.props, "model_path": str(alias)}))

    def test_changed_weight_alias_context_or_parallel_is_rejected(self):
        for field, value in (("model_path", "/weights/another.gguf"),
                             ("model_alias", "another"), ("total_slots", 2),
                             ("default_generation_settings", {"n_ctx": 65536})):
            with self.subTest(field=field):
                self.assertEqual(self.identity.check({**self.props, field: value}),
                                 "model_identity_mismatch")

    def test_missing_or_invalid_identity_is_not_ready(self):
        for properties in (None, [], {}, {**self.props, "model_path": "relative.gguf"},
                           {**self.props, "default_generation_settings": None}):
            with self.subTest(properties=properties):
                self.assertEqual(self.identity.check(properties), "model_identity_unavailable")

    def test_probe_uses_local_props_without_proxy_or_redirect(self):
        opener = FakeOpener(self.props)
        with patch("serve.backend.urllib.request.build_opener", return_value=opener) as factory:
            self.assertIsNone(self.identity.probe("http://127.0.0.1:8000/v1"))
        request = opener.requests[0][0]
        self.assertEqual(getattr(request, "full_url", request), "http://127.0.0.1:8000/props")
        proxy, redirect = factory.call_args.args
        self.assertEqual(proxy.proxies, {})
        handler = redirect() if isinstance(redirect, type) else redirect
        self.assertIsNone(handler.redirect_request(None, None, 302, "", {}, "http://other/"))

    def test_health_rejects_same_alias_with_wrong_weights_before_gpu_sample(self):
        client = ChatClient("http://127.0.0.1:8000/v1", "chosen")
        identity = BackendIdentity(Path("/weights/another.gguf"), "chosen", 32768, 1)
        with patch("serve.health.urllib.request.build_opener",
                   return_value=FakeOpener({"data": [{"id": "chosen"}]})), \
                patch("serve.backend.BackendIdentity.probe", return_value=identity.check(self.props)), \
                patch("serve.health.measure_vram_gb") as gpu:
            health = Readiness(client, identity=identity)()
        self.assertFalse(health["ready"])
        self.assertEqual(health["reason"], "model_identity_mismatch")
        gpu.assert_not_called()
