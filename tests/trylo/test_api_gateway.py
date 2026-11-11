import json
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import urllib.error
import urllib.request

import pytest

from fodex_trylo.api_gateway import create_server, safe_provider_error, translate_request


def test_provider_error_is_actionable_but_redacts_actual_key():
    key = "synthetic-test-key"
    raw = json.dumps({"error": {"code": "invalid_parameter", "param": "max_tokens",
                               "message": "Rejected Bearer " + key}}).encode()
    actual = safe_provider_error(raw, key)
    assert actual["provider_error"]["param"] == "max_tokens"
    assert key not in json.dumps(actual)
    assert safe_provider_error(key.encode(), key) == {}


@pytest.mark.parametrize("raw", [b"Bad Request", b'{"error":"Bad Request"}', gzip.compress(b'{"error":{"message":"Bad Request"}}')])
def test_nonstandard_upstream_errors_remain_actionable(raw):
    assert safe_provider_error(raw, "synthetic-secret")["provider_error"]["message"] == "Bad Request"


def test_gateway_rejects_control_character_before_using_credential():
    settings = {"listen_port": 0, "upstream_base_url": "https://fixture.example/v1",
                "model": "qwen3.8-27b", "compatibility": "qwen_budget", "network_mode": "direct"}
    with pytest.raises(ValueError):
        create_server(settings, "\x16synthetic-key")


def request(budget):
    return {"model": "qwen3.8-27b", "messages": [{"role": "user", "content": "fixture"}],
            "max_tokens": 12345, "stream": True, "reasoning_effort": "medium",
            "reasoning_budget_tokens": budget, "chat_template_kwargs": {"enable_thinking": True}}


@pytest.mark.parametrize("budget", [0, 1024, 16384])
def test_qwen_budget_contract_preserves_agent_capacity(budget):
    original = request(budget)
    actual = translate_request(original, "qwen3.8-27b")
    assert actual["max_tokens"] == 12345
    assert actual["stream"] is True
    assert "reasoning_effort" not in actual
    assert "reasoning_budget_tokens" not in actual
    assert "chat_template_kwargs" not in actual
    assert actual["enable_thinking"] is (budget > 0)
    assert actual.get("thinking_budget") == (budget if budget else None)
    assert original == request(budget)


def test_gateway_rejects_model_substitution():
    with pytest.raises(ValueError):
        translate_request(request(1024), "another-model")


def test_loopback_requires_ephemeral_token_and_does_not_contact_upstream():
    settings = {"listen_port": 0, "upstream_base_url": "https://fixture.invalid/v1",
                "model": "qwen3.8-27b", "compatibility": "qwen_budget", "network_mode": "direct"}
    gateway = create_server(settings, "synthetic-upstream-key", local_token="synthetic-local-token")
    thread = threading.Thread(target=gateway.serve_forever, daemon=True)
    thread.start()
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        query = urllib.request.Request(f"http://127.0.0.1:{gateway.server_port}/v1/chat/completions",
                                       data=b"{}", headers={"Content-Type": "application/json"})
        with pytest.raises(urllib.error.HTTPError) as error:
            opener.open(query, timeout=2)
        assert error.value.code == 401
    finally:
        gateway.shutdown()
        gateway.server_close()
        thread.join(timeout=2)


@pytest.mark.parametrize("stream,error", [(False, False), (True, False), (False, True)])
def test_gateway_forwarding_and_secret_boundary(stream, error, monkeypatch):
    captured = {}
    fixture_key = "synthetic-secret-never-a-real-key"

    class Upstream(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            captured["authorization"] = self.headers.get("Authorization")
            captured["body"] = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if error:
                self.send_response(401)
                self.end_headers()
                self.wfile.write(fixture_key.encode())
            else:
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
                self.end_headers()
                self.wfile.write(b'data: {"fixture":true}\n\ndata: [DONE]\n\n' if stream else b'{"fixture":true}')

    upstream = ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
    thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    thread.start()
    settings = {"listen_port": 0, "upstream_base_url": f"http://127.0.0.1:{upstream.server_port}/v1",
                "model": "qwen3.8-27b", "compatibility": "qwen_budget", "network_mode": "direct"}
    gateway = create_server(settings, fixture_key, allow_http_fixture=True)
    threading.Thread(target=gateway.serve_forever, daemon=True).start()
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:1")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        payload = request(1024)
        payload["stream"] = stream
        incoming = urllib.request.Request(f"http://127.0.0.1:{gateway.server_port}/v1/chat/completions",
            data=json.dumps(payload).encode(), headers={"Content-Type": "application/json"})
        if error:
            with pytest.raises(urllib.error.HTTPError) as failure:
                opener.open(incoming, timeout=5)
            body = failure.value.read()
            failure.value.close()
            assert fixture_key.encode() not in body
            assert json.loads(body)["status"] == 401
        else:
            with opener.open(incoming, timeout=5) as response:
                body = response.read()
            assert b"fixture" in body
            assert (b"[DONE]" in body) is stream
        assert captured["authorization"] == "Bearer " + fixture_key
        assert captured["body"]["thinking_budget"] == 1024
        assert "Authorization" not in captured["body"]
    finally:
        gateway.shutdown()
        gateway.server_close()
        upstream.shutdown()
        upstream.server_close()
