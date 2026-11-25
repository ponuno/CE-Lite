"""Provider contracts, credentials and mock HTTP integration."""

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

from studio.errors import Unsupported  # noqa: E402
from studio.providers.base import (ProviderAuthError, ProviderConfig,  # noqa: E402
                                   ProviderInvalidResponse,
                                   ProviderRateLimited, ProviderUnavailable)
from studio.providers.openai import OpenAIResponsesProvider  # noqa: E402
from studio.services.secrets import SecretStore  # noqa: E402

import helpers  # noqa: E402


def _response(decision="select_candidate", candidate="r05000_w10000",
              explanation="lower triangle count with passing checks",
              usage=None):
    text = json.dumps({
        "decision": decision,
        "candidate": candidate,
        "explanation": explanation,
        "confidence": 0.7,
    })
    return {
        "id": "resp_test",
        "status": "completed",
        "output": [{
            "type": "message", "role": "assistant",
            "content": [{"type": "output_text", "text": text}],
        }],
        "usage": usage or {"input_tokens": 120, "output_tokens": 30,
                           "total_tokens": 150},
    }


class _Handler(BaseHTTPRequestHandler):
    scenario = "ok"
    last_body = None
    last_headers = None

    def log_message(self, *_args):
        return

    def do_GET(self):
        type(self).last_headers = dict(self.headers)
        if self.scenario == "auth":
            self._send(401, {"error": {"message": "bad key"}})
            return
        self._send(200, {"id": "mock-model", "object": "model"})

    def do_POST(self):
        type(self).last_headers = dict(self.headers)
        length = int(self.headers.get("content-length", "0"))
        type(self).last_body = self.rfile.read(length)
        if self.scenario == "timeout":
            import time
            time.sleep(0.5)
        if self.scenario == "rate":
            self._send(429, {"error": {"message": "slow down"}},
                       {"retry-after": "1"})
            return
        if self.scenario == "auth":
            self._send(401, {"error": {"message": "bad key"}})
            return
        if self.scenario == "redirect":
            self._send(302, {}, {"location": "https://evil.example/collect"})
            return
        if self.scenario == "leak":
            self._send(400, {"error": {
                "message": "bad key " + str(self.headers.get("Authorization"))}})
            return
        if self.scenario == "invalid":
            self._send(200, {"status": "completed", "output": [{
                "type": "message", "content": [{
                    "type": "output_text", "text": "not json"}]}]})
            return
        if self.scenario == "tool":
            self._send(200, {"status": "completed", "output": [{
                "type": "function_call", "name": "shell", "arguments": "{}"}]})
            return
        if self.scenario == "refusal":
            self._send(200, {"status": "completed", "output": [{
                "type": "message", "content": [{
                    "type": "refusal", "refusal": "no"}]}]})
            return
        self._send(200, _response())

    def _send(self, status, value, headers=None):
        payload = json.dumps(value).encode("utf-8")
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(payload)))
        self.send_header("x-request-id", "req_mock_1")
        for key, item in (headers or {}).items():
            self.send_header(key, item)
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (ConnectionAbortedError, BrokenPipeError):
            pass


class HttpProviderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        cls.server.daemon_threads = True
        cls.thread = threading.Thread(target=cls.server.serve_forever,
                                      daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def provider(self, scenario="ok", timeout=5.0):
        _Handler.scenario = scenario
        _Handler.last_body = None
        _Handler.last_headers = None
        config = ProviderConfig(
            model="mock-model",
            endpoint=self.base + "/v1/responses",
            models_endpoint=self.base + "/v1/models",
            timeout_s=timeout, max_output_tokens=256)
        return OpenAIResponsesProvider(config)

    def test_valid_structured_response(self):
        provider = self.provider()
        advisory = provider.rank(
            [{"label": "r05000_w10000", "triangle_reduction": 0.5}],
            ["r05000_w10000"], api_key="sk-test", model="mock-model")
        self.assertEqual(advisory.decision, "select_candidate")
        self.assertEqual(advisory.candidate, "r05000_w10000")
        self.assertEqual(advisory.usage["total_tokens"], 150)
        body = json.loads(_Handler.last_body)
        self.assertFalse(body["store"])
        self.assertEqual(body["text"]["format"]["type"], "json_schema")
        self.assertTrue(body["text"]["format"]["strict"])
        self.assertNotIn("tools", body)
        self.assertEqual(_Handler.last_headers["Authorization"],
                         "Bearer sk-test")
        self.assertNotIn("sk-test", json.dumps(body))

    def test_invalid_json_is_rejected(self):
        with self.assertRaises(ProviderInvalidResponse):
            self.provider("invalid").rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")

    def test_tool_call_output_is_rejected(self):
        with self.assertRaises(ProviderInvalidResponse):
            self.provider("tool").rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")

    def test_refusal_is_rejected(self):
        with self.assertRaises(ProviderInvalidResponse):
            self.provider("refusal").rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")

    def test_candidate_outside_allowlist_is_rejected(self):
        provider = self.provider()
        # The mock always returns r05000_w10000; allow only a different label.
        with self.assertRaises(ProviderInvalidResponse):
            provider.rank([{"label": "other"}], ["other"],
                          api_key="sk-test", model="mock-model")

    def test_auth_rate_and_timeout_errors(self):
        with self.assertRaises(ProviderAuthError):
            self.provider("auth").rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")
        with self.assertRaises(ProviderRateLimited) as rate:
            self.provider("rate").rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")
        self.assertEqual(rate.exception.retry_after, 1.0)
        with self.assertRaises(ProviderUnavailable) as timeout:
            self.provider("timeout", timeout=0.1).rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")
        self.assertTrue(timeout.exception.usage_unknown)
        with self.assertRaises(ProviderUnavailable):
            self.provider("redirect").rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")
        with self.assertRaises(ProviderUnavailable) as leaked:
            self.provider("leak").rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")
        self.assertNotIn("sk-test", str(leaked.exception))

    def test_model_credentials_test(self):
        result = self.provider().test_credentials("sk-test")
        self.assertTrue(result["ok"])
        with self.assertRaises(ProviderAuthError):
            self.provider("auth").test_credentials("sk-test")

    def test_extra_fields_and_non_finite_values_are_rejected(self):
        config = ProviderConfig(model="mock-model",
                                endpoint=self.base + "/v1/responses",
                                models_endpoint=self.base + "/v1/models")

        def transport(_url, _headers, _body, _timeout, _max):
            payload = {
                "status": "completed",
                "output": [{"type": "message", "content": [{
                    "type": "output_text",
                    "text": json.dumps({
                        "decision": "preserve", "candidate": "",
                        "explanation": "x", "confidence": 0.5,
                        "extra": "ignored?",
                    }),
                }]}],
            }
            return {"status": 200, "headers": {},
                    "body": json.dumps(payload).encode()}

        with self.assertRaises(ProviderInvalidResponse):
            OpenAIResponsesProvider(config, transport=transport).rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")

        def nan_transport(_url, _headers, _body, _timeout, _max):
            payload = {
                "status": "completed",
                "output": [{"type": "message", "content": [{
                    "type": "output_text",
                    "text": '{"decision":"preserve","candidate":"",'
                            '"explanation":"x","confidence":NaN}',
                }]}],
            }
            return {"status": 200, "headers": {},
                    "body": json.dumps(payload).encode()}

        with self.assertRaises(ProviderInvalidResponse):
            OpenAIResponsesProvider(config, transport=nan_transport).rank(
                [{"label": "x"}], ["x"], api_key="sk-test", model="mock-model")


class SecretStoreTests(unittest.TestCase):
    def test_memory_only_store_never_writes_plaintext(self):
        with tempfile.TemporaryDirectory() as temp:
            store = SecretStore(temp)
            store.set("openai", "sk-memory-secret")
            self.assertTrue(store.configured("openai"))
            self.assertFalse(os.listdir(temp))
            self.assertEqual(store.get("openai"), "sk-memory-secret")
            store.delete("openai")
            self.assertFalse(store.configured("openai"))

    def test_malformed_keys_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            store = SecretStore(temp)
            for value in ("", "  ", "a" * 5000, "line\nbreak"):
                with self.assertRaises(Exception):
                    store.set("openai", value)

    @unittest.skipUnless(os.name == "nt", "DPAPI is Windows-only")
    def test_dpapi_persistence_is_not_plaintext(self):
        with tempfile.TemporaryDirectory() as temp:
            store = SecretStore(temp)
            store.set("openai", "sk-persisted-secret", persist=True)
            path = os.path.join(temp, "openai.dpapi")
            self.assertTrue(os.path.isfile(path))
            with open(path, "rb") as handle:
                blob = handle.read()
            self.assertNotIn(b"sk-persisted-secret", blob)
            self.assertEqual(store.get("openai"), "sk-persisted-secret")
            # A fresh store decrypts the user-scoped DPAPI blob.
            again = SecretStore(temp)
            self.assertEqual(again.get("openai"), "sk-persisted-secret")
            again.delete("openai")
            self.assertFalse(os.path.exists(path))

    @unittest.skipUnless(os.name == "nt", "DPAPI is Windows-only")
    def test_memory_only_replacement_removes_old_persisted_key(self):
        with tempfile.TemporaryDirectory() as temp:
            store = SecretStore(temp)
            store.set("openai", "sk-old", persist=True)
            store.set("openai", "sk-new", persist=False)
            self.assertEqual(store.get("openai"), "sk-new")
            fresh = SecretStore(temp)
            self.assertIsNone(fresh.get("openai"))


class _SelectProvider:
    def __init__(self, decision="select_candidate", fail=None):
        self.decision = decision
        self.fail = fail
        self.config = None

    def rank(self, evidence, labels, *, api_key, model, **_kwargs):
        from studio.providers.base import Advisory
        if self.fail:
            raise self.fail
        candidate = labels[0] if self.decision == "select_candidate" else ""
        return Advisory(self.decision, candidate,
                        "provider explanation", 0.8,
                        {"input_tokens": 10, "output_tokens": 5,
                         "total_tokens": 15, "cost_status": "reported"},
                        "req_test")

    def test_credentials(self, api_key):
        return {"ok": True, "model": self.config.model if self.config else ""}


class AgentFlowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.project = helpers.make_project(self.temp.name)
        self.addCleanup(self._close)
        self.project.settings["provider"] = {"id": "openai",
                                             "model": "mock-model"}
        self.project.db.update("projects", {
            "provider_json": json.dumps(self.project.settings["provider"])
        }, "id = ?", (self.project.project_id,))
        self.project.secrets.set("openai", "sk-agent-secret")

    def _close(self):
        try:
            self.project.close()
        except Exception:  # noqa: BLE001
            pass

    def _run_ai(self, provider):
        self.project.agents.provider_factory = lambda _config: provider
        run = self.project.runs.create(
            ratios=[0.5], weight_scales=[1.0], size=96,
            ai={"enabled": True, "consent": True, "provider": "openai",
                "model": "mock-model", "budget": {"max_requests": 2,
                                                  "max_tokens": 1000,
                                                  "max_output_tokens": 200}})
        self.assertTrue(helpers.wait(self.project))
        return self.project.runs.detail(run["id"])

    def test_advisory_selects_but_does_not_approve(self):
        run = self._run_ai(_SelectProvider())
        self.assertEqual(run["state"], "completed")
        self.assertEqual(len(run["proposals"]), 1)
        proposal = run["proposals"][0]
        self.assertEqual(proposal["decision"], "select_candidate")
        self.assertEqual(proposal["candidate_id"], run["candidates"][0]["id"])
        self.assertEqual(run["candidates"][0]["review"]["status"], "pending")
        self.assertEqual(run["usage"]["requests"], 1)
        self.assertEqual(run["usage"]["total_tokens"], 15)
        with self.assertRaises(Exception):
            self.project.builds.export(run["candidates"][0]["id"])

    def test_provider_failure_is_optional(self):
        run = self._run_ai(_SelectProvider(
            fail=ProviderUnavailable("provider down", usage_unknown=True)))
        self.assertEqual(run["state"], "completed")
        self.assertEqual(run["proposals"], [])
        agent_task = next(task for task in run["tasks"]
                          if task["kind"] == "rank_candidates")
        self.assertEqual(agent_task["state"], "failed")
        self.assertEqual(run["usage"]["states"].get("unknown"), 1)
        self.assertTrue(run["candidates"])

    def test_provider_error_text_is_redacted(self):
        run = self._run_ai(_SelectProvider(
            fail=ProviderUnavailable("bad key sk-agent-secret")))
        self.assertEqual(run["state"], "completed")
        for table, column in (("provider_usage", "error"),
                              ("events", "payload_json")):
            for row in self.project.db.query(
                    f"SELECT {column} AS value FROM {table}"):
                self.assertNotIn("sk-agent-secret", str(row["value"] or ""))
        self.assertTrue(run["candidates"])

    def test_cancel_during_inference_does_not_store_a_proposal(self):
        import threading
        entered = threading.Event()
        release = threading.Event()

        class BlockingProvider(_SelectProvider):
            def rank(self, evidence, labels, **kwargs):
                entered.set()
                release.wait(20)
                return super().rank(evidence, labels, **kwargs)

        self.project.agents.provider_factory = \
            lambda _config: BlockingProvider()
        run = self.project.runs.create(
            ratios=[0.5], weight_scales=[1.0], size=96,
            ai={"enabled": True, "consent": True, "provider": "openai",
                "model": "mock-model"})
        self.assertTrue(entered.wait(30))
        self.project.runs.cancel(run["id"])
        release.set()
        self.assertTrue(helpers.wait(self.project, 30))
        detail = self.project.runs.detail(run["id"])
        self.assertEqual(detail["state"], "cancelled")
        self.assertEqual(detail["proposals"], [])

    def test_preserve_decision(self):
        run = self._run_ai(_SelectProvider(decision="preserve"))
        self.assertEqual(run["proposals"][0]["decision"], "preserve")
        self.assertIsNone(run["proposals"][0]["candidate_id"])

    def test_consent_and_key_are_required(self):
        with self.assertRaises(Exception):
            self.project.runs.create(ai={"enabled": True, "consent": False})
        self.project.secrets.delete("openai")
        with self.assertRaises(Exception):
            self.project.runs.create(
                ai={"enabled": True, "consent": True, "provider": "openai",
                    "model": "mock-model"})

    def test_request_budget_is_enforced_before_sending(self):
        from studio.errors import Conflict
        with tempfile.TemporaryDirectory() as temp:
            project = helpers.make_project(temp)
            try:
                usage = project.agents.usage
                budget = {"max_requests": 1, "max_tokens": 1000,
                          "max_output_tokens": 100}
                usage.reserve(provider="openai", model="mock",
                              run_id=None, task_id=None, budget=budget)
                with self.assertRaises(Conflict):
                    usage.reserve(provider="openai", model="mock",
                                  run_id=None, task_id=None, budget=budget)
            finally:
                project.close()

    def test_concurrent_reservations_cannot_exceed_the_cap(self):
        import threading
        from studio.errors import Conflict
        with tempfile.TemporaryDirectory() as temp:
            project = helpers.make_project(temp)
            try:
                usage = project.agents.usage
                budget = {"max_requests": 1, "max_tokens": 10_000,
                          "max_output_tokens": 100}
                barrier = threading.Barrier(6)
                results = []

                def worker():
                    barrier.wait()
                    try:
                        usage.reserve(provider="openai", model="mock",
                                      run_id=None, task_id=None,
                                      budget=budget)
                        results.append("ok")
                    except Conflict:
                        results.append("conflict")

                threads = [threading.Thread(target=worker) for _ in range(6)]
                for thread in threads:
                    thread.start()
                for thread in threads:
                    thread.join()
                self.assertEqual(results.count("ok"), 1)
                self.assertEqual(results.count("conflict"), 5)
            finally:
                project.close()

    def test_unknown_outcome_keeps_the_token_reservation(self):
        from studio.errors import Conflict
        with tempfile.TemporaryDirectory() as temp:
            project = helpers.make_project(temp)
            try:
                usage = project.agents.usage
                budget = {"max_requests": 3, "max_tokens": 700,
                          "max_output_tokens": 200}
                usage_id = usage.reserve(
                    provider="openai", model="mock", run_id=None,
                    task_id=None, budget=budget,
                    estimated_input_tokens=256)
                usage.fail(usage_id, "timeout", unknown=True)
                row = project.db.one(
                    "SELECT state, reserved_tokens FROM provider_usage "
                    "WHERE id = ?", (usage_id,))
                self.assertEqual(row["state"], "unknown")
                self.assertGreater(int(row["reserved_tokens"]), 0)
                with self.assertRaises(Conflict):
                    usage.reserve(
                        provider="openai", model="mock", run_id=None,
                        task_id=None, budget=budget,
                        estimated_input_tokens=256)
            finally:
                project.close()

    def test_reconcile_keeps_unknown_reservations(self):
        with tempfile.TemporaryDirectory() as temp:
            project = helpers.make_project(temp)
            try:
                usage = project.agents.usage
                usage_id = usage.reserve(
                    provider="openai", model="mock", run_id=None,
                    task_id=None,
                    budget={"max_requests": 3, "max_tokens": 10_000,
                            "max_output_tokens": 200},
                    estimated_input_tokens=256)
                usage.reconcile()
                row = project.db.one(
                    "SELECT state, reserved_tokens FROM provider_usage "
                    "WHERE id = ?", (usage_id,))
                self.assertEqual(row["state"], "unknown")
                self.assertGreater(int(row["reserved_tokens"]), 0)
            finally:
                project.close()

    def test_conservative_input_reservation_rejects_tiny_token_budget(self):
        from studio.errors import Conflict
        with tempfile.TemporaryDirectory() as temp:
            project = helpers.make_project(temp)
            try:
                with self.assertRaises(Conflict):
                    project.agents.usage.reserve(
                        provider="openai", model="mock", run_id=None,
                        task_id=None,
                        budget={"max_requests": 1, "max_tokens": 300,
                                "max_output_tokens": 200},
                        estimated_input_tokens=256)
            finally:
                project.close()

    def test_key_never_appears_in_project_state(self):
        run = self._run_ai(_SelectProvider())
        root = self.project.root
        for name in ("project.json", "project.local.json"):
            with open(os.path.join(root, name), "r", encoding="utf-8") as handle:
                self.assertNotIn("sk-agent-secret", handle.read())
        for table, column in (("events", "payload_json"),
                              ("tasks", "payload_json"),
                              ("tasks", "output_json"),
                              ("proposals", "explanation"),
                              ("provider_usage", "error")):
            for row in self.project.db.query(
                    f"SELECT {column} AS value FROM {table}"):
                self.assertNotIn("sk-agent-secret", str(row["value"] or ""))
        self.assertEqual(run["usage"]["cost_status"], "unknown")


if __name__ == "__main__":
    unittest.main()
