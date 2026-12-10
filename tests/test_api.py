import json
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
import io

from atrium_client import AtriumClient, GatewayError
from atrium_client.api import _gateway_error


class GatewayHandler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def send(self, content, content_type="application/json"):
        body = content if isinstance(content, bytes) else json.dumps(content).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.server.requests.append((self.path, self.headers.get("Authorization"), None))
        if self.path == '/v1/client':
            return self.send({'name': 'world-builder', 'queue_timeout_seconds': None})
        self.send({"aliases": [
            {"id": "picture", "default_for": ["image-quick"]},
            {"id": "vision", "default_for": ["describe-image"]},
            {"id": "voice", "default_for": ["speak"]},
            {"id": "ears", "default_for": ["transcribe"]},
        ]})

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.requests.append((self.path, self.headers.get("Authorization"), body))
        if self.path in ("/v1/images/generations", "/v1/images/edits"):
            self.send({"data": [{"b64_json": "UE5H"}]})
        elif self.path == "/v1/chat/completions":
            self.send({"choices": [{"message": {"content": "A blue door."}}]})
        elif self.path == "/v1/audio/speech":
            self.send(b"RIFFexample", "audio/wav")
        elif self.path == "/v1/audio/transcriptions":
            self.send({"text": "Open the door."})


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), GatewayHandler)
        self.server.requests = []
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = AtriumClient(url=f"http://127.0.0.1:{self.server.server_port}",
                                       api_key="test-client-key")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_media_methods_use_default_aliases_and_return_consumable_data(self):
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "scene.png"
            image.write_bytes(b"PNG data")
            sound = Path(folder) / "speech.m4a"
            sound.write_bytes(b"M4A data")
            self.assertEqual(self.client.generate_image("a potion", size="512x512"), b"PNG")
            self.assertEqual(self.client.describe_image(image), "A blue door.")
            self.assertEqual(self.client.speak("Welcome"), b"RIFFexample")
            self.assertEqual(self.client.transcribe(sound), "Open the door.")

        requests = self.server.requests
        posts = [(path, json.loads(body)) for path, _, body in requests
                 if path != "/v1/audio/transcriptions" and body]
        self.assertEqual(posts[0][1]["model"], "picture")
        self.assertEqual(posts[1][1]["model"], "vision")
        self.assertEqual(posts[2][1]["model"], "voice")
        self.assertIn(b'name="model"\r\n\r\nears', requests[-1][2])
        self.assertTrue(all(key == "Bearer test-client-key" for _, key, _ in requests))

    def test_chat_completion_keeps_history_and_request_options(self):
        history = [{"role": "user", "content": "Hello"},
                   {"role": "assistant", "content": "Hi"},
                   {"role": "user", "content": "What did I say?"}]
        self.client.chat_completion("wizard", history, thinking_budget_tokens=512)
        _, _, body = self.server.requests[-1]
        sent = json.loads(body)
        self.assertEqual(sent["messages"], history)
        self.assertEqual(sent["thinking_budget_tokens"], 512)

    def test_identity_and_caller_selected_queue_deadline(self):
        self.assertEqual(self.client.identity()['name'], 'world-builder')
        with patch.object(self.client, 'request', return_value={}) as request:
            self.client.chat_completion('wizard', [])
            self.assertIsNone(request.call_args.kwargs['timeout'])
            self.client.chat_completion('wizard', [], timeout=12)
            self.assertEqual(request.call_args.kwargs['timeout'], 12)

    def test_structured_gateway_error_and_revoked_key_guidance(self):
        error = HTTPError('http://example.invalid', 504, 'timeout', {'Retry-After': '10'},
                          io.BytesIO(b'{"error":{"message":"No progress","code":"inference_stalled"}}'))
        result = _gateway_error(error)
        self.assertIsInstance(result, GatewayError)
        self.assertIsInstance(result, RuntimeError)
        self.assertEqual((result.status, result.code, result.retry_after), (504, 'inference_stalled', '10'))
        error = HTTPError('http://example.invalid', 401, 'unauthorized', {}, io.BytesIO(b'{}'))
        self.assertIn('revoked', str(_gateway_error(error)))

    def test_image_edit_sends_reference_to_explicit_alias(self):
        self.assertEqual(self.client.edit_image(b"PNG data", "Make it green", model="image-qwen",
                                                size="1024x1024"), b"PNG")
        path, _, body = self.server.requests[-1]
        self.assertEqual(path, "/v1/images/edits")
        sent = json.loads(body)
        self.assertEqual(sent["model"], "image-qwen")
        self.assertEqual(sent["prompt"], "Make it green")
        self.assertEqual(sent["image_b64"], "UE5HIGRhdGE=")

    def test_image_prompt_enhancement_is_optional_per_request(self):
        self.client.generate_image("a potion", model="image-qwen", enhance_prompt=False)
        sent = json.loads(self.server.requests[-1][2])
        self.assertIs(sent["enhance_prompt"], False)

        self.client.edit_image(b"PNG data", "Make it green", model="image-qwen",
                               enhance_prompt=True)
        sent = json.loads(self.server.requests[-1][2])
        self.assertIs(sent["enhance_prompt"], True)

        self.client.generate_image("a potion", model="picture")
        sent = json.loads(self.server.requests[-1][2])
        self.assertNotIn("enhance_prompt", sent)


if __name__ == "__main__":
    unittest.main()
