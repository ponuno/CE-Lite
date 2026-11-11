"""Provider-neutral adapter and strict response tests."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from author.providers import (AgentClient, JsonlProvider, NullProvider,  # noqa: E402
                              ProviderConfig, ProviderError, RecipeAgent,
                              StaticProvider)
from support import request_payload, response_payload  # noqa: E402


class FlakyAgent(RecipeAgent):
    def __init__(self, response: dict, failures: int = 1):
        self.config = ProviderConfig(name="flaky", kind="static",
                                     model="flaky", max_retries=1)
        self.response = response
        self.failures = failures

    def _call(self, operation: str, request: dict) -> dict:
        if self.failures > 0:
            self.failures -= 1
            raise ProviderError("temporary transport failure")
        return self.response


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.request = request_payload()

    def test_static_select_is_accepted_and_hashed(self):
        response = response_payload(request=self.request)
        config = ProviderConfig(name="static", kind="static",
                                model="fixture-model",
                                prompt_version="test-v1")
        client = AgentClient(StaticProvider({"rank_candidates": response},
                                            config))
        call = client.call("rank_candidates", self.request)
        self.assertTrue(call.ok, call.errors)
        self.assertEqual(call.response["decision"], "select_candidate")
        self.assertEqual(len(call.request_sha256), 64)
        self.assertEqual(len(call.response_sha256), 64)
        self.assertEqual(call.prompt_version, "test-v1")

    def test_unknown_response_key_is_rejected(self):
        response = response_payload(request=self.request)
        response["apply_directly"] = True
        client = AgentClient(StaticProvider({"rank_candidates": response}))
        call = client.call("rank_candidates", self.request)
        self.assertFalse(call.ok)
        self.assertIsNone(call.response)
        self.assertTrue(any("unknown keys" in error for error in call.errors))

    def test_failed_candidate_cannot_be_selected(self):
        request = request_payload()
        request["candidates"][0]["status"] = "failed"
        request["candidates"][0]["hard_gates"] = {"validation_passed": False}
        response = response_payload(request=request)
        client = AgentClient(StaticProvider({"rank_candidates": response}))
        call = client.call("rank_candidates", request)
        self.assertFalse(call.ok)
        self.assertIn("hard gates", call.error)

    def test_null_provider_fails_without_partial_result(self):
        call = AgentClient(NullProvider()).call("rank_candidates",
                                                self.request)
        self.assertFalse(call.ok)
        self.assertIsNone(call.response)
        self.assertTrue(call.errors)

    def test_transport_retry(self):
        response = response_payload(request=self.request)
        client = AgentClient(FlakyAgent(response, failures=1))
        call = client.call("rank_candidates", self.request)
        self.assertTrue(call.ok, call.errors)
        self.assertEqual(call.attempts, 2)

    def test_absolute_path_request_is_never_sent(self):
        request = request_payload()
        request["metrics"]["debug_path"] = "C:/Users/secret/data"
        client = AgentClient(StaticProvider(
            {"rank_candidates": response_payload(request=request)}))
        call = client.call("rank_candidates", request)
        self.assertFalse(call.ok)
        self.assertIn("absolute path", call.error)

    def test_jsonl_provider(self):
        response = response_payload(request=self.request)
        response_path = os.path.join(self.temp.name, "response.json")
        import json
        with open(response_path, "w", encoding="utf-8") as handle:
            json.dump(response, handle)
        script = os.path.join(self.temp.name, "agent.py")
        with open(script, "w", encoding="utf-8") as handle:
            handle.write(
                "import json, sys, os\n"
                "json.loads(sys.stdin.readline())\n"
                "path = os.path.join(os.path.dirname(__file__), "
                "'response.json')\n"
                "with open(path) as handle:\n"
                "    print(json.dumps(json.load(handle)))\n")
        config = ProviderConfig(name="jsonl", kind="jsonl", model="local",
                                command=[sys.executable, script],
                                timeout_s=30)
        call = AgentClient(JsonlProvider(config)).call(
            "rank_candidates", self.request)
        self.assertTrue(call.ok, call.errors)
        self.assertEqual(call.response["provider"], "static")


if __name__ == "__main__":
    unittest.main()
