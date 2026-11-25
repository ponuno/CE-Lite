"""Connection profiles, secret isolation and endpoint policy."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.errors import Conflict, ValidationError  # noqa: E402
from studio.providers.base import ProviderError  # noqa: E402
from studio.providers.http import validate_endpoint  # noqa: E402
from studio.providers.registry import (build_profile,  # noqa: E402
                                       descriptors, opencode_go_profile)

import helpers  # noqa: E402


class _Handler(BaseHTTPRequestHandler):
    last_headers = None

    def log_message(self, *_args):
        return

    def do_GET(self):
        type(self).last_headers = dict(self.headers)
        payload = json.dumps({"data": [{"id": "mock-model"}]}).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.project = helpers.make_project(self.temp.name)
        self.addCleanup(self._close)

    def _close(self):
        try:
            self.project.close()
        except Exception:  # noqa: BLE001
            pass

    def test_two_accounts_never_share_a_key_slot(self):
        first = self.project.connections.create(
            provider="openai", model="model-a")
        second = self.project.connections.create(
            provider="openai", model="model-b")
        self.project.connections.set_credential(first["id"], "sk-first")
        self.project.connections.set_credential(second["id"], "sk-second")
        self.assertEqual(self.project.secrets.get(first["id"]), "sk-first")
        self.assertEqual(self.project.secrets.get(second["id"]), "sk-second")
        self.assertIsNone(self.project.secrets.get("openai"))
        self.assertTrue(self.project.connections.get(first["id"])[
            "configured"])
        for table, column in (("connections", "capabilities_json"),
                              ("connections", "label"),
                              ("connections", "model")):
            for row in self.project.db.query(
                    f"SELECT {column} AS value FROM {table}"):
                self.assertNotIn("sk-first", str(row["value"] or ""))
        self.project.connections.delete(first["id"])
        self.assertFalse(self.project.secrets.configured(first["id"]))
        self.assertTrue(self.project.secrets.configured(second["id"]))

    def test_capabilities_are_declared_not_guessed(self):
        connection = self.project.connections.create(
            provider="openai_compatible",
            base_url="https://example.test/v1/chat/completions",
            model="custom-model",
            capabilities={"images": True, "tool_calls": True,
                          "source": "user-declared"})
        self.assertTrue(connection["capabilities"]["images"])
        self.assertTrue(connection["capabilities"]["tool_calls"])
        self.assertEqual(connection["capabilities"]["source"],
                         "user-declared")

    def test_endpoint_policy(self):
        with self.assertRaises(ProviderError):
            validate_endpoint("http://example.com/v1", allow_http_local=True)
        with self.assertRaises(ProviderError):
            validate_endpoint("https://user:pass@example.com/v1")
        with self.assertRaises(ProviderError):
            validate_endpoint("http://169.254.169.254/latest/meta-data",
                              allow_http_local=True)
        with self.assertRaises(ProviderError):
            validate_endpoint("https://example.com/v1?api_key=secret")
        self.assertEqual(
            validate_endpoint("http://127.0.0.1:11434/v1/chat/completions",
                              allow_http_local=True),
            "http://127.0.0.1:11434/v1/chat/completions")

    def test_connection_check_uses_a_minimal_request(self):
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = f"http://127.0.0.1:{server.server_address[1]}"
            connection = self.project.connections.create(
                provider="local",
                base_url=base + "/v1/chat/completions",
                model="mock-model",
                allow_http_local=True)
            result = self.project.connections.test(connection["id"])
            self.assertTrue(result["ok"])
            self.assertEqual(result["model"], "mock-model")
            self.assertIn("capabilities", result)
            self.assertIsNotNone(_Handler.last_headers)
        finally:
            server.shutdown()
            server.server_close()

    def test_opencode_go_preset_is_honest(self):
        catalog = {item["id"]: item for item in descriptors()}
        go = catalog["opencode_go"]
        self.assertEqual(go["status"], "preset-not-live-tested")
        self.assertIn("Extra Usage", go["billing"])
        profile = opencode_go_profile(
            profile_id="conn_go", model="glm-5.3",
            session_id="session-123")
        self.assertEqual(profile.protocol, "chat_completions")
        self.assertEqual(profile.extra_headers["User-Agent"],
                         "CELiteStudio/0.1")
        self.assertEqual(profile.extra_headers["x-opencode-session"],
                         "session-123")
        self.assertIn("opencode.ai/inference/go/openai/v1",
                      profile.base_url)

    def test_secret_headers_are_rejected(self):
        with self.assertRaises(ValidationError):
            self.project.connections.create(
                provider="openai_compatible",
                base_url="https://example.test/v1/chat/completions",
                model="m", extra_headers={"Authorization": "Bearer sk-secret"})
        with self.assertRaises(ValidationError):
            self.project.connections.create(
                provider="openai_compatible",
                base_url="https://example.test/v1/chat/completions",
                model="m", extra_headers={"X-Api-Key": "sk-secret"})

    def test_unavailable_provider_cannot_be_created(self):
        with self.assertRaises(ProviderError):
            self.project.connections.create(provider="google_gemini",
                                            model="gemini")
        with self.assertRaises(ProviderError):
            build_profile(profile_id="x", provider="mock", model="m")


if __name__ == "__main__":
    unittest.main()
