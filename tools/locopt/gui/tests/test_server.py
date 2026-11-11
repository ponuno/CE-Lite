"""Live-server GUI API tests (uvicorn + urllib; no httpx dependency)."""

from __future__ import annotations

import json
import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

import uvicorn  # noqa: E402

from locopt.fixture import build_session  # noqa: E402
from locopt.gui.server import create_app  # noqa: E402


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root = tempfile.mkdtemp(prefix="locopt-server-")
        build_session(cls.root)
        app = create_app(cls.root)
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            cls.port = sock.getsockname()[1]
        cls.server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=cls.port, log_level="error",
            access_log=False))
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        for _ in range(150):
            try:
                cls._get("/api/health")
                break
            except Exception:
                time.sleep(0.03)
        state = cls._get("/api/state")
        cls.token = state["server"]["csrf_token"]

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(timeout=5)
        shutil.rmtree(cls.root, ignore_errors=True)

    @classmethod
    def _url(cls, path: str) -> str:
        return f"http://127.0.0.1:{cls.port}{path}"

    @classmethod
    def _get(cls, path: str) -> dict:
        with urllib.request.urlopen(cls._url(path), timeout=10) as response:
            return json.loads(response.read())

    def _get_raw(self, path: str) -> bytes:
        with urllib.request.urlopen(self._url(path), timeout=10) as response:
            return response.read()

    def _post(self, path: str, payload: dict | None = None,
              token: str | None = None) -> dict:
        body = json.dumps(payload or {}).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["X-Locopt-Token"] = token
        request = urllib.request.Request(
            self._url(path), data=body, headers=headers, method="POST")
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def _wait_job(self, job_id: str, timeout: float = 10.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            job = self._get(f"/api/jobs/{job_id}")
            if job["status"] in ("done", "failed", "cancelled"):
                return job
            time.sleep(0.03)
        self.fail(f"job {job_id} did not finish")

    def test_state(self):
        state = self._get("/api/state")
        self.assertEqual(state["location"], "Goodsprings")
        self.assertIn(state["selected_candidate"], ("c001", "c002"))
        self.assertEqual(len(state["summary"]["cuts"]) > 0, True)
        self.assertTrue(state["server"]["fixture"])
        self.assertEqual(state["summary"]["summary"]["protected_refs_touched"], 0)

    def test_static_files(self):
        index = self._get_raw("/")
        self.assertIn(b"locopt", index)
        app_js = self._get_raw("/static/app.js")
        self.assertIn(b"Simplification summary", app_js)
        self.assertGreater(len(app_js), 1000)
        self.assertGreater(len(self._get_raw("/static/style.css")), 1000)

    def test_artifact_and_traversal(self):
        report = self._get("/api/artifacts/location_report.json")
        self.assertEqual(report["location"], "Goodsprings")
        with self.assertRaises(urllib.error.HTTPError) as context:
            self._get_raw("/api/artifacts/../state.json")
        self.assertEqual(context.exception.code, 404)

    def test_csrf_required(self):
        with self.assertRaises(urllib.error.HTTPError) as context:
            self._post("/api/profile", {})
        self.assertEqual(context.exception.code, 403)

    def test_profile_job(self):
        result = self._post("/api/profile", {"target_fps": 20}, self.token)
        job = self._wait_job(result["job_id"])
        self.assertEqual(job["status"], "done")
        self.assertIn("status", job["result"])

    def test_profiling_import_and_history(self):
        path = os.path.join(self.root, "perf_fixture.log")
        with open(path, "w", encoding="utf-8") as handle:
            for index in range(30):
                handle.write(f"perf: frame={index} time_ms={44 + index * 0.1} "
                             f"fps=22.0 gpu_ms=28 draw_calls=118 "
                             f"tris=105000 linear_free=1600000 "
                             f"vram_free=800000\n")
        result = self._post("/api/profiling/import",
                            {"path": path, "source": "hardware-offline"},
                            self.token)
        self.assertEqual(result["status"], "imported")
        latest = self._get("/api/profiling/latest")
        self.assertGreater(latest["measured"]["frames"], 0)
        history = self._get("/api/profiling/history")["history"]
        self.assertGreaterEqual(len(history), 3)

    def test_agent_plan_recorded(self):
        result = self._post("/api/agent/plan", {}, self.token)
        self.assertIn(result["status"], ("recorded", "recorded-fixture"))
        self.assertEqual(result["decision"]["candidate_id"], "c002")
        history = self._get("/api/agent/history")
        self.assertTrue(history["history"])

    def test_select_candidate_and_validate(self):
        result = self._post("/api/candidates/c001/select", {}, self.token)
        job = self._wait_job(result["job_id"])
        self.assertEqual(job["status"], "done")
        state = self._get("/api/state")
        self.assertEqual(state["selected_candidate"], "c001")
        self.assertIn(state["validation"]["status"], ("passed", "needs_review"))

    def test_apply_verify_rollback(self):
        apply_job = self._wait_job(
            self._post("/api/apply", {}, self.token)["job_id"])
        self.assertEqual(apply_job["status"], "done")
        verify_job = self._wait_job(
            self._post("/api/verify", {}, self.token)["job_id"])
        self.assertEqual(verify_job["status"], "done")
        self.assertEqual(verify_job["result"]["status"], "passed")
        rollback_job = self._wait_job(
            self._post("/api/rollback", {}, self.token)["job_id"])
        self.assertEqual(rollback_job["status"], "done")

    def test_summary_export(self):
        text = self._get_raw("/api/summary/export?format=md").decode()
        self.assertIn("# Simplification summary", text)
        data = self._get("/api/summary/export?format=json")
        self.assertEqual(data["schema_version"], 1)

    def test_approve_and_reject(self):
        self._post("/api/recipe/approve", {"actor": "tester"}, self.token)
        state = self._get("/api/state")
        self.assertEqual(state["approval"], "approved")
        self.assertEqual(state["recipe_state"], "approved")
        self._post("/api/recipe/reject", {"reason": "test"}, self.token)
        state = self._get("/api/state")
        self.assertEqual(state["approval"], "rejected")

    def test_job_listing(self):
        jobs = self._get("/api/jobs")["jobs"]
        self.assertTrue(jobs)
        self.assertIn("kind", jobs[0])


if __name__ == "__main__":
    unittest.main()
