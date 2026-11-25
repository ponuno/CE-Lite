"""API contract and local-security tests without HTTP dependencies.

The helper drives the ASGI app directly, so the suite runs in CI without
TestClient/httpx.  SSE is tested through the same async generator the endpoint
uses.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import unittest
from urllib.parse import urlsplit

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.api.app import _event_stream, create_app  # noqa: E402
from studio.providers.mock import ScriptedProvider, iterative_policy  # noqa: E402
from studio.runtime import StudioRuntime  # noqa: E402
from studio.services.secrets import SecretStore  # noqa: E402

import helpers  # noqa: E402


def call(app, method: str, path: str, *, body=None, token=None,
         host: str = "testserver", origin: str | None = None,
         content_length: int | None = None, extra_headers=None):
    parsed = urlsplit(path)
    payload = b"" if body is None else json.dumps(body).encode("utf-8")
    headers = [(b"host", host.encode("ascii")),
               (b"content-type", b"application/json")]
    if token:
        headers.append((b"x-studio-token", token.encode("ascii")))
    if origin:
        headers.append((b"origin", origin.encode("ascii")))
    if content_length is not None:
        headers.append((b"content-length", str(content_length).encode()))
    for name, value in (extra_headers or {}).items():
        headers.append((name.lower().encode("ascii"), value.encode("ascii")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": parsed.path,
        "raw_path": parsed.path.encode("utf-8"),
        "query_string": parsed.query.encode("ascii"),
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 43210),
        "server": (host, 80),
        "state": {},
    }
    messages = []
    sent = {"done": False}

    async def receive():
        if not sent["done"]:
            sent["done"] = True
            return {"type": "http.request", "body": payload,
                    "more_body": False}
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    asyncio.run(app(scope, receive, send))
    status = 500
    response_headers = {}
    chunks = []
    for message in messages:
        if message["type"] == "http.response.start":
            status = message["status"]
            response_headers = {
                key.decode("latin-1").lower(): value.decode("latin-1")
                for key, value in message.get("headers", [])}
        elif message["type"] == "http.response.body":
            chunks.append(message.get("body", b""))
    data = b"".join(chunks)
    parsed_body = None
    if "json" in response_headers.get("content-type", ""):
        try:
            parsed_body = json.loads(data)
        except json.JSONDecodeError:
            parsed_body = None
    return status, response_headers, parsed_body, data


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.runtime = StudioRuntime(
            inline_workers=True,
            secrets=SecretStore(os.path.join(self.temp.name, "secrets")))
        self.addCleanup(self.runtime.close)
        self.app = create_app(self.runtime, allow_testclient=True)
        source = helpers.make_nif(os.path.join(self.temp.name, "src"))
        self.source = source
        status, _headers, body, _data = call(
            self.app, "POST", "/api/v1/projects",
            token=self.token, body={
                "root": os.path.join(self.temp.name, "project"),
                "source_path": source, "name": "<b>Test</b>",
                "workers": 1,
            })
        self.assertEqual(status, 201, body)
        self.project = body

    @property
    def token(self):
        status, _headers, body, _data = call(self.app, "GET",
                                             "/api/v1/session")
        self.assertEqual(status, 200, body)
        return body["token"]

    def test_session_hides_source_path_and_exposes_capabilities(self):
        status, _headers, body, _data = call(self.app, "GET",
                                             "/api/v1/session")
        self.assertEqual(status, 200)
        self.assertTrue(body["token"])
        self.assertEqual(len(body["projects"]), 1)
        project = body["projects"][0]
        self.assertNotIn("source_path", project)
        self.assertNotIn(self.source, json.dumps(project))
        self.assertTrue(body["capabilities"]["kinds"][1]["supported"])
        self.assertFalse(body["capabilities"]["kinds"][2]["supported"])

    def test_csrf_and_origin_and_host_are_enforced(self):
        project_id = self.project["id"]
        status, _headers, _body, _data = call(
            self.app, "POST", f"/api/v1/projects/{project_id}/scan",
            body={}, token=None)
        self.assertEqual(status, 403)
        status, _headers, _body, _data = call(
            self.app, "GET", f"/api/v1/projects/{project_id}",
            origin="https://evil.example")
        self.assertEqual(status, 403)
        status, _headers, _body, _data = call(
            self.app, "GET", "/api/v1/session", host="evil.example")
        self.assertEqual(status, 403)
        status, _headers, _body, _data = call(
            self.app, "OPTIONS", f"/api/v1/projects/{project_id}")
        self.assertEqual(status, 403)

    def test_oversized_body_is_rejected_before_reading(self):
        status, _headers, _body, _data = call(
            self.app, "POST", "/api/v1/projects", token=self.token, body={},
            content_length=3 * 1024 * 1024)
        self.assertEqual(status, 413)
        # A chunked/headerless request must be limited by the actual bytes,
        # not only by Content-Length.
        huge = {"name": "x" * (3 * 1024 * 1024)}
        status, _headers, _body, _data = call(
            self.app, "POST", "/api/v1/projects", token=self.token, body=huge)
        self.assertEqual(status, 413)

    def test_run_candidate_export_and_artifact(self):
        project_id = self.project["id"]
        token = self.token
        status, _headers, body, _data = call(
            self.app, "POST", f"/api/v1/projects/{project_id}/runs",
            token=token, body={"ratios": [0.5], "weight_scales": [1.0],
                               "size": 96},
            extra_headers={"Idempotency-Key": "api-run-1"})
        self.assertEqual(status, 202, body)
        run_id = body["run_id"]
        # Idempotent repeated POST reuses the run.
        status, _headers, same, _data = call(
            self.app, "POST", f"/api/v1/projects/{project_id}/runs",
            token=token, body={"ratios": [0.5], "weight_scales": [1.0],
                               "size": 96},
            extra_headers={"Idempotency-Key": "api-run-1"})
        self.assertEqual(same["run_id"], run_id)
        deadline = 0
        run = None
        while deadline < 200:
            status, _headers, run, _data = call(
                self.app, "GET", f"/api/v1/runs/{run_id}")
            if run["state"] != "running":
                break
            import time
            time.sleep(0.05)
            deadline += 1
        self.assertEqual(run["state"], "completed", run)
        self.assertEqual(len(run["candidates"]), 1)
        candidate = run["candidates"][0]
        self.assertEqual(candidate["validation"]["status"], "passed")
        status, _headers, _body, _data = call(
            self.app, "POST", f"/api/v1/runs/{run_id}/exports",
            token=token, body={"candidate_id": candidate["id"]})
        self.assertEqual(status, 409)  # review is required by the safe policy
        status, _headers, approved, _data = call(
            self.app, "POST",
            f"/api/v1/candidates/{candidate['id']}/decision",
            token=token, body={"action": "approve", "actor": "api-test"})
        self.assertEqual(status, 200, approved)
        self.assertEqual(approved["review"]["status"], "approved")
        status, _headers, body, _data = call(
            self.app, "POST", f"/api/v1/runs/{run_id}/exports",
            token=token, body={"candidate_id": candidate["id"]})
        self.assertEqual(status, 202, body)
        export_id = body["export_id"]
        for _ in range(200):
            status, _headers, export, _data = call(
                self.app, "GET", f"/api/v1/exports/{export_id}")
            if export["state"] != "queued":
                break
            import time
            time.sleep(0.05)
        self.assertEqual(export["state"], "ready", export)
        output = next(item for item in export["manifest"]["files"]
                      if item["kind"] == "output")
        artifact_id = output["artifact_id"]
        status, headers, _body, data = call(
            self.app, "GET", f"/api/v1/artifacts/{artifact_id}")
        self.assertEqual(status, 200)
        self.assertEqual(headers.get("content-type"), "application/octet-stream")
        self.assertTrue(data)
        status, _headers, _body, _data = call(
            self.app, "GET", "/api/v1/artifacts/..%2F..%2Fproject.json")
        self.assertEqual(status, 404)
        status, _headers, _body, _data = call(
            self.app, "GET", "/api/v1/projects/not-a-project")
        self.assertEqual(status, 404)
        from unittest import mock
        with mock.patch("studio.api.app.open_directory") as opened:
            status, _headers, body, _data = call(
                self.app, "POST",
                f"/api/v1/exports/{export_id}/open-folder",
                token=token, body={})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["opened"])
        opened.assert_called_once()
        self.assertEqual(os.path.basename(opened.call_args.args[0]),
                         export_id)

    def test_existing_project_can_be_opened_and_switched(self):
        from studio.services.projects import ProjectService
        second_root = os.path.join(self.temp.name, "second")
        source = helpers.make_nif(os.path.join(self.temp.name, "second-src"))
        second = ProjectService.create(
            second_root, name="Second", source_path=source,
            inline_workers=True,
            secrets=SecretStore(os.path.join(self.temp.name, "secrets")))
        second.close()
        token = self.token
        status, _headers, body, _data = call(
            self.app, "POST", "/api/v1/projects/open", token=token,
            body={"root": second_root})
        self.assertEqual(status, 200, body)
        self.assertEqual(body["name"], "Second")
        status, _headers, session, _data = call(
            self.app, "GET", "/api/v1/session")
        self.assertEqual(len(session["projects"]), 2)
        ids = {project["id"] for project in session["projects"]}
        self.assertIn(self.project["id"], ids)
        self.assertIn(body["id"], ids)
        # Opening the same project again returns the already-open instance.
        status, _headers, again, _data = call(
            self.app, "POST", "/api/v1/projects/open", token=token,
            body={"root": second_root})
        self.assertEqual(status, 200, again)
        self.assertEqual(again["id"], body["id"])
        # A missing project path is a clean 404, not an empty project.
        status, _headers, failure, _data = call(
            self.app, "POST", "/api/v1/projects/open", token=token,
            body={"root": os.path.join(self.temp.name, "missing")})
        self.assertEqual(status, 404, failure)
        self.assertIn("no studio project", failure["message"])

    def test_unknown_provider_cannot_store_a_key(self):
        status, _headers, body, _data = call(
            self.app, "POST", "/api/v1/providers/anthropic/credentials",
            token=self.token, body={"api_key": "sk-secret"})
        self.assertEqual(status, 422)
        self.assertNotIn("sk-secret", json.dumps(body))
        status, _headers, body, _data = call(
            self.app, "GET", "/api/v1/providers/anthropic")
        self.assertEqual(status, 200)
        self.assertFalse(body["configured"])
        self.assertIsNone(body["value"])

    def test_credentials_are_stored_but_never_returned(self):
        token = self.token
        status, _headers, body, _data = call(
            self.app, "POST", "/api/v1/providers/openai/credentials",
            token=token, body={"api_key": "sk-live-secret"})
        self.assertEqual(status, 200, body)
        self.assertTrue(body["configured"])
        self.assertIsNone(body["value"])
        self.assertNotIn("sk-live-secret", json.dumps(body))
        status, _headers, body, _data = call(
            self.app, "GET", "/api/v1/providers/openai")
        self.assertTrue(body["configured"])
        self.assertIsNone(body["value"])
        self.assertNotIn("sk-live-secret", json.dumps(body))
        status, _headers, body, _data = call(
            self.app, "DELETE", "/api/v1/providers/openai/credentials",
            token=token)
        self.assertEqual(status, 200)
        self.assertFalse(body["configured"])
        self.assertFalse(self.runtime.secrets.configured("openai"))

    def test_ai_run_is_advisory_only(self):
        project = self.runtime.get(self.project["id"])
        project.settings["provider"] = {"id": "openai", "model": "mock-model"}
        project.db.update("projects", {
            "provider_json": json.dumps(project.settings["provider"])
        }, "id = ?", (project.project_id,))
        self.runtime.secrets.set("openai", "sk-api-secret")

        class FakeProvider:
            def rank(self, evidence, labels, **_kwargs):
                from studio.providers.base import Advisory
                return Advisory(
                    "select_candidate", labels[0], "advisory only", 0.9,
                    {"input_tokens": 4, "output_tokens": 2,
                     "total_tokens": 6}, "req_api")

        project.agents.provider_factory = lambda _config: FakeProvider()
        token = self.token
        status, _headers, body, _data = call(
            self.app, "POST",
            f"/api/v1/projects/{self.project['id']}/runs",
            token=token, body={
                "ratios": [0.5], "weight_scales": [1.0], "size": 96,
                "ai": {"enabled": True, "consent": True,
                       "provider": "openai", "model": "mock-model"},
            })
        self.assertEqual(status, 202, body)
        run_id = body["run_id"]
        import time
        for _ in range(300):
            status, _headers, run, _data = call(
                self.app, "GET", f"/api/v1/runs/{run_id}")
            if run["state"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(run["state"], "completed", run)
        self.assertEqual(len(run["proposals"]), 1)
        self.assertEqual(run["usage"]["requests"], 1)
        candidate = run["candidates"][0]
        self.assertEqual(candidate["review"]["status"], "pending")
        status, _headers, proposals, _data = call(
            self.app, "GET", f"/api/v1/runs/{run_id}/proposals")
        self.assertEqual(len(proposals["proposals"]), 1)
        serialized = json.dumps(run) + json.dumps(proposals)
        self.assertNotIn("sk-api-secret", serialized)

    def test_asset_pack_api_flow(self):
        data = os.path.join(self.temp.name, "Game", "Data")
        mod = os.path.join(self.temp.name, "mods", "A")
        helpers.make_nif(os.path.join(data, "meshes"), "base.nif")
        helpers.make_nif(os.path.join(mod, "meshes"), "extra.nif")
        token = self.token
        root = os.path.join(self.temp.name, "pack-project")
        status, _headers, project, _data = call(
            self.app, "POST", "/api/v1/projects", token=token, body={
                "root": root, "kind": "asset_pack", "name": "Pack",
                "sources": {"data": data, "mods": [mod]}, "workers": 2,
            })
        self.assertEqual(status, 201, project)
        status, _headers, body, _data = call(
            self.app, "POST", f"/api/v1/projects/{project['id']}/runs",
            token=token, body={"ratios": [0.5], "weight_scales": [1.0],
                               "size": 96, "limit": 2})
        self.assertEqual(status, 202, body)
        run_id = body["run_id"]
        import time
        run = None
        for _ in range(400):
            _status, _headers, run, _data = call(
                self.app, "GET", f"/api/v1/runs/{run_id}")
            if run["state"] != "running":
                break
            time.sleep(0.05)
        self.assertEqual(run["state"], "completed", run)
        self.assertEqual(len(run["candidates"]), 2)
        for candidate in run["candidates"]:
            status, _headers, _body, _data = call(
                self.app, "POST",
                f"/api/v1/candidates/{candidate['id']}/decision",
                token=token, body={"action": "approve", "actor": "api"})
            self.assertEqual(status, 200)
        status, _headers, export, _data = call(
            self.app, "POST", f"/api/v1/runs/{run_id}/exports",
            token=token, body={"pack": True})
        self.assertEqual(status, 202, export)
        export_id = export["export_id"]
        for _ in range(300):
            _status, _headers, export, _data = call(
                self.app, "GET", f"/api/v1/exports/{export_id}")
            if export["state"] != "queued":
                break
            time.sleep(0.05)
        self.assertEqual(export["state"], "ready", export)
        self.assertEqual(len(export["manifest"]["assets"]), 2)
        status, _headers, body, _data = call(
            self.app, "POST", f"/api/v1/exports/{export_id}/verify",
            token=token, body={})
        self.assertEqual(status, 202)
        for _ in range(300):
            _status, _headers, export, _data = call(
                self.app, "GET", f"/api/v1/exports/{export_id}")
            if (export.get("verify") or {}).get("checked_at"):
                break
            time.sleep(0.05)
        self.assertEqual(export["verify"]["status"], "passed", export)

    def test_sse_replays_in_order_and_stops_at_run_end(self):
        project_id = self.project["id"]
        token = self.token
        status, _headers, body, _data = call(
            self.app, "POST", f"/api/v1/projects/{project_id}/runs",
            token=token, body={"ratios": [0.5], "weight_scales": [1.0],
                               "size": 96})
        run_id = body["run_id"]
        import time
        for _ in range(200):
            _status, _headers, run, _data = call(
                self.app, "GET", f"/api/v1/runs/{run_id}")
            if run["state"] != "running":
                break
            time.sleep(0.05)

        class Request:
            async def is_disconnected(self):
                return False

        async def collect(after):
            stream = _event_stream(self.runtime.project_for_run(run_id),
                                   run_id, after, Request())
            values = []
            async for item in stream:
                values.append(item)
                if len(values) > 500:
                    break
            return values

        first = asyncio.run(collect(0))
        self.assertTrue(first)
        ids = [int(line.split("\n")[0].split(": ")[1]) for line in first
               if line.startswith("id: ")]
        self.assertEqual(ids, sorted(ids))
        self.assertTrue(any("event: stream_end" in item for item in first))
        self.assertTrue(any("event: candidate_built" in item for item in first))
        second = asyncio.run(collect(ids[-1]))
        self.assertFalse(any("event: candidate_built" in item
                             for item in second))

    def test_pack_catalog_api(self):
        data = os.path.join(self.temp.name, "pack-data")
        helpers.make_nif(os.path.join(data, "meshes"), "catalog.nif")
        status, _headers, pack, _data = call(
            self.app, "POST", "/api/v1/projects", token=self.token, body={
                "root": os.path.join(self.temp.name, "pack-project"),
                "kind": "asset_pack",
                "name": "Pack catalog",
                "sources": {"data": data},
            })
        self.assertEqual(status, 201)
        status, _headers, catalog, _data = call(
            self.app, "GET",
            f"/api/v1/projects/{pack['id']}/catalog?query=catalog")
        self.assertEqual(status, 200)
        self.assertEqual(catalog["total"], 1)
        self.assertEqual(catalog["assets"][0]["virtual_path"],
                         "meshes/catalog.nif")
        status, _headers, _body, _data = call(
            self.app, "GET",
            f"/api/v1/projects/{self.project['id']}/catalog")
        self.assertIn(status, (400, 422))

    def test_connection_and_agent_api_flow(self):
        project_id = self.project["id"]
        token = self.token
        status, _headers, catalog, _data = call(
            self.app, "GET", "/api/v1/providers/catalog")
        self.assertEqual(status, 200)
        ids = {item["id"] for item in catalog["providers"]}
        self.assertIn("openai", ids)
        self.assertIn("opencode_go", ids)
        self.assertIn("google_gemini", ids)

        status, _headers, connection, _data = call(
            self.app, "POST", f"/api/v1/projects/{project_id}/connections",
            token=token, body={
                "provider": "openai", "model": "mock-vision-1",
                "capabilities": {"images": True, "tool_calls": True,
                                 "source": "user-declared"},
            })
        self.assertEqual(status, 201)
        connection_id = connection["id"]
        self.assertFalse(connection["configured"])

        status, _headers, _body, _data = call(
            self.app, "POST",
            f"/api/v1/connections/{connection_id}/credentials",
            token=token, body={"api_key": "sk-api-secret"})
        self.assertEqual(status, 200)

        project = self.runtime.get(project_id)
        project.agent_loop.provider_factory = \
            lambda profile: ScriptedProvider(profile, iterative_policy)
        status, _headers, run, _data = call(
            self.app, "POST", f"/api/v1/projects/{project_id}/agent-runs",
            token=token, body={
                "goal": "reduce triangles and keep the silhouette",
                "consent": True, "images_consent": True,
                "connection_id": connection_id,
                "budget": {"max_steps": 8, "max_tool_calls": 12,
                           "max_candidates": 3, "max_requests": 8,
                           "max_tokens": 50_000, "max_output_tokens": 500,
                           "max_images": 8, "max_wall_seconds": 300},
            })
        self.assertEqual(status, 202)
        self.assertTrue(helpers.wait(project, 180))
        status, _headers, detail, _data = call(
            self.app, "GET", f"/api/v1/agent-runs/{run['id']}")
        self.assertEqual(status, 200)
        self.assertEqual(detail["state"], "waiting_user")
        self.assertTrue(detail["mock"])
        self.assertGreaterEqual(len(detail["candidates"]), 2)
        self.assertTrue(detail["proposals"])
        self.assertGreater(detail["usage"]["images"], 0)
        self.assertNotIn("sk-api-secret", json.dumps(detail))

        status, _headers, _body, _data = call(
            self.app, "DELETE", f"/api/v1/connections/{connection_id}",
            token=token)
        self.assertEqual(status, 200)
        self.assertFalse(self.runtime.secrets.configured(connection_id))


if __name__ == "__main__":
    unittest.main()
