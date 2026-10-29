"""Local HTTP simulations; no credentials, paid API, model, or Vivado."""

import json
import io
import threading
import time
import unittest
from unittest.mock import Mock, patch
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from agent.models.base import ModelError
from agent.models import chat
from agent.models.chat import ChatClient


class ModelResponseSizeTests(unittest.TestCase):
    """Response parser checks; no server, model, or tool invocation."""

    def read(self, raw, *, stream=True):
        client = ChatClient('http://unused.invalid', 'fixture', stream=stream)
        return client._read_response(io.BytesIO(raw), time.monotonic()+10)

    @staticmethod
    def event(delta, **metadata):
        return ('data: '+json.dumps({**metadata, 'choices': [
            {'index': 0, 'delta': delta}]} )+'\n\n').encode()

    def test_large_wire_envelopes_do_not_reject_small_content(self):
        part = self.event({'content': 'x', 'reasoning_content': 'r'}, id='i'*300)
        raw = part*6000
        self.assertGreater(len(raw), 2_000_000)
        raw += b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        reply = self.read(raw)
        self.assertEqual(reply['choices'][0]['message']['content'], 'x'*6000)

    def test_reasoning_and_answer_share_utf8_content_limit(self):
        # Each line is below the limit, but decoded content crosses it.
        raw = self.event({'reasoning_content': '\u4e2d'*200_000})*3
        raw += self.event({'content': 'x'*200_001})
        with self.assertRaisesRegex(ModelError, 'Model response exceeds 2 MB'):
            self.read(raw)

    def test_oversized_complete_and_unterminated_lines_are_rejected(self):
        for suffix in (b'', b'\n'):
            with self.subTest(suffix=suffix):
                with self.assertRaisesRegex(ModelError, 'stream line exceeds 2 MB'):
                    self.read(b':'+b'x'*2_000_000+suffix)

    def test_large_wire_without_done_is_still_incomplete(self):
        raw = self.event({'reasoning_content': 'r'}, id='i'*300)*6000
        self.assertGreater(len(raw), 2_000_000)
        with self.assertRaisesRegex(ModelError, 'Incomplete model stream'):
            self.read(raw)

    def test_nonstream_size_protection_is_unchanged(self):
        with self.assertRaisesRegex(ModelError, 'Model response exceeds 2 MB'):
            self.read(b' '*2_000_001, stream=False)


class ModelDeadlineTests(unittest.TestCase):
    def test_tls_handshake_gets_only_remaining_connection_budget(self):
        clock = [100.0]
        sock = Mock()
        context = Mock()
        def connect(connection):
            clock[0] += 0.4
            connection.sock = sock
        def handshake(*args, **kwargs):
            clock[0] += 0.2
            return sock
        context.wrap_socket.side_effect = handshake
        with patch('agent.models.chat.time.monotonic', side_effect=lambda: clock[0]), \
                patch('http.client.HTTPConnection.connect', connect):
            opener = chat._deadline_opener(101.0)
            handler = next(x for x in opener.handlers if isinstance(x, urllib.request.HTTPSHandler))
            handler.do_open = lambda factory, request, **kwargs: factory('localhost', context=context)
            connection = handler.https_open(urllib.request.Request('https://localhost/v1'))
            connection.connect()
        self.assertAlmostEqual(sock.settimeout.call_args.args[0], 0.6)
        context.wrap_socket.assert_called_once_with(sock, server_hostname='localhost')

    def test_multiple_addresses_share_connection_deadline(self):
        clock = [100.0]
        first, second = Mock(), Mock()
        def failed_connect(address):
            clock[0] += 0.4
            raise OSError('first address unavailable')
        first.connect.side_effect = failed_connect
        addresses = [(2, 1, 6, '', ('127.0.0.1', 1)), (2, 1, 6, '', ('127.0.0.1', 2))]
        with patch('agent.models.chat.time.monotonic', side_effect=lambda: clock[0]), \
                patch('agent.models.chat.socket.getaddrinfo', return_value=addresses), \
                patch('agent.models.chat.socket.socket', side_effect=[first, second]):
            opener = chat._deadline_opener(101.0)
            handler = next(x for x in opener.handlers if isinstance(x, urllib.request.HTTPHandler))
            handler.do_open = lambda factory, request: factory('localhost')
            connection = handler.http_open(urllib.request.Request('http://localhost/v1'))
            connection.connect()
        self.assertEqual(first.settimeout.call_args.args[0], 1)
        self.assertAlmostEqual(second.settimeout.call_args_list[0].args[0], 0.6)
        first.close.assert_called_once()

    def setUp(self):
        # Keep local deadline assertions independent of ambient proxy routing.
        # A wildcard no_proxy such as 127.* is not a urllib loopback bypass.
        proxy_environment = patch.dict('os.environ', {
            'no_proxy': '127.0.0.1,localhost', 'NO_PROXY': '127.0.0.1,localhost'})
        proxy_environment.start()
        self.addCleanup(proxy_environment.stop)
        self.mode = "complete"
        self.disconnected = threading.Event()
        self.requests = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                outer.requests.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                if outer.mode == 'headers':
                    try:
                        self.wfile.write(b'HTTP/1.0 200 OK\r\nX-Slow: ')
                        self.wfile.flush()
                        for _ in range(100):
                            self.wfile.write(b'x')
                            self.wfile.flush()
                            time.sleep(0.01)
                    except OSError:
                        outer.disconnected.set()
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.end_headers()
                try:
                    if outer.mode == "silent":
                        time.sleep(0.4)
                    if outer.mode == "trickle":
                        for _ in range(100):
                            self.wfile.write(b'data: {"choices":[{"index":0,"delta":{"reasoning_content":"thinking"}}]}\n\n')
                            self.wfile.flush()
                            time.sleep(0.01)
                        return
                    events = [
                        {"choices": [{"index": 0, "delta": {"reasoning_content": "private reasoning"}}]},
                        {"choices": [{"index": 0, "delta": {"content": "module "}}]},
                        {"choices": [{"index": 0, "delta": {"content": "TopModule; endmodule"}, "finish_reason": "stop"}]},
                        {"choices": [], "usage": {"prompt_tokens": 3, "completion_tokens": 9}},
                    ]
                    for event in events:
                        self.wfile.write(('data: ' + json.dumps(event) + '\r\n\r\n').encode())
                    if outer.mode != "incomplete":
                        self.wfile.write(b'data: [DONE]\n\n')
                    self.wfile.flush()
                except (BrokenPipeError, ConnectionResetError, OSError):
                    outer.disconnected.set()

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = ChatClient(f'http://127.0.0.1:{self.server.server_port}/v1', 'fixture', stream=True)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_complete_stream_keeps_source_and_usage_without_reasoning(self):
        reply = self.client.complete([], timeout=2, max_tokens=100)
        self.assertEqual(reply.content, 'module TopModule; endmodule')
        self.assertEqual((reply.tokens_in, reply.tokens_out), (3, 9))
        self.assertEqual(reply.finish_reason, 'stop')
        self.assertTrue(self.requests[0]['stream'])

    def test_configured_sampling_is_sent_without_changing_defaults(self):
        with patch.dict('os.environ', {'LLM_BASE_URL': self.client.base_url,
                'LLM_MODEL': 'fixture', 'LLM_STREAM': 'on',
                'LLM_TEMPERATURE': '0.6', 'LLM_TOP_P': '0.95',
                'LLM_TOP_K': '20', 'LLM_MIN_P': '0'}, clear=True):
            ChatClient.from_env().complete([], timeout=2, max_tokens=100)
        self.assertEqual({key:self.requests[0][key] for key in
                          ('temperature', 'top_p', 'top_k', 'min_p')},
                         dict(temperature=0.6, top_p=0.95, top_k=20, min_p=0))
        self.client.complete([], timeout=2, max_tokens=100)
        self.assertEqual(self.requests[1]['temperature'], 0)
        self.assertEqual(self.requests[1]['top_p'], 1)
        self.assertNotIn('top_k', self.requests[1])
        self.assertNotIn('min_p', self.requests[1])

    def test_invalid_sampling_is_rejected_before_request(self):
        for values in (dict(temperature=float('nan')), dict(temperature=-1),
                       dict(top_p=0), dict(top_p=2), dict(min_p=-0.1),
                       dict(top_k=0), dict(top_k=True), dict(temperature=True)):
            with self.subTest(values=values), self.assertRaises(ValueError):
                ChatClient(self.client.base_url, 'fixture', **values)
        self.assertEqual(self.requests, [])

    def test_per_call_thinking_budget_does_not_mutate_client_default(self):
        self.client.enable_thinking = True
        self.client.thinking_format = 'top_level'
        self.client.thinking_budget = 4096
        self.client.complete([], timeout=2, max_tokens=100, thinking_budget=2048)
        self.client.complete([], timeout=2, max_tokens=100)
        self.assertEqual([q['thinking_budget'] for q in self.requests], [2048, 4096])
        self.assertEqual(self.client.thinking_budget, 4096)

    def test_reasoning_does_not_refresh_total_deadline(self):
        self.mode = 'trickle'
        started = time.monotonic()
        with self.assertRaises(ModelError):
            self.client.complete([], timeout=0.15, max_tokens=100)
        self.assertLess(time.monotonic() - started, 0.8)
        self.assertTrue(self.disconnected.wait(0.6))

    def test_llamacpp_request_budget_and_zero_thinking_keep_answer_allowance(self):
        self.client.enable_thinking = True
        self.client.thinking_budget_field = 'reasoning_budget_tokens'
        for budget in (12000, 0):
            self.client.complete([], timeout=2, max_tokens=budget + 8192,
                                 thinking_budget=budget)
        self.assertEqual([r['reasoning_budget_tokens'] for r in self.requests], [12000, 0])
        self.assertEqual([r['max_tokens'] for r in self.requests], [20192, 8192])
        self.assertTrue(all('thinking_budget' not in r for r in self.requests))

    def test_thinking_off_request_omits_budget_and_preserves_limits(self):
        self.client.enable_thinking = False
        self.client.thinking_budget_field = 'reasoning_budget_tokens'
        reply = self.client.complete([], timeout=2, max_tokens=8192)
        request = self.requests[0]
        self.assertIs(request['chat_template_kwargs']['enable_thinking'], False)
        self.assertNotIn('reasoning_budget_tokens', request)
        self.assertNotIn('thinking_budget', request)
        self.assertEqual(request['max_tokens'], 8192)
        self.assertEqual(reply.finish_reason, 'stop')

    def test_waiting_for_data_is_bounded(self):
        self.mode = 'silent'
        started = time.monotonic()
        with self.assertRaises(ModelError):
            self.client.complete([], timeout=0.15, max_tokens=100)
        self.assertLess(time.monotonic() - started, 0.8)

    def test_eof_without_done_rejects_partial_response(self):
        self.mode = 'incomplete'
        with self.assertRaisesRegex(ModelError, 'Incomplete model stream'):
            self.client.complete([], timeout=2, max_tokens=100)

    def test_trickling_headers_do_not_refresh_deadline(self):
        self.mode = 'headers'
        started = time.monotonic()
        with self.assertRaises(ModelError):
            self.client.complete([], timeout=0.15, max_tokens=100)
        self.assertLess(time.monotonic() - started, 0.8)
        self.assertTrue(self.disconnected.wait(0.6))
