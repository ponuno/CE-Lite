"""Scheduler state, pause/resume/cancel and crash recovery."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.jobs.runner import TaskRunError  # noqa: E402
from studio.services.projects import ProjectService  # noqa: E402
from studio.util import new_id, utcnow  # noqa: E402

import helpers  # noqa: E402


class GateRunner:
    gate = threading.Event()
    cancel_seen = threading.Event()
    instances = []

    def __init__(self, *, kind, payload, staging, on_event, **_kwargs):
        self.kind = kind
        self.payload = payload
        self.staging = staging
        self.on_event = on_event
        self.cancelled = False
        GateRunner.instances.append(self)

    def request_cancel(self):
        self.cancelled = True
        GateRunner.cancel_seen.set()

    def run(self):
        deadline = time.monotonic() + 20
        while not GateRunner.gate.is_set():
            if self.cancelled:
                raise TaskRunError("cancel requested", cancelled=True)
            if time.monotonic() > deadline:
                raise TaskRunError("test gate timeout")
            time.sleep(0.01)
        if self.cancelled:
            raise TaskRunError("cancel requested", cancelled=True)
        return {"ok": True, "result": {"kind": self.kind, "files": []}}


def wait_until(predicate, timeout=15.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        GateRunner.gate = threading.Event()
        GateRunner.cancel_seen = threading.Event()
        GateRunner.instances = []
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.project = helpers.make_project(self.temp.name)
        self.addCleanup(self._close)
        self.project.scheduler.runner_factory = GateRunner

    def _close(self):
        try:
            self.project.close()
        except Exception:  # noqa: BLE001
            pass

    def test_pause_stops_new_work_and_resume_continues(self):
        run = self.project.runs.create(ratios=[0.5], weight_scales=[1.0],
                                       size=96)
        self.assertTrue(wait_until(lambda: self.project.db.one(
            "SELECT state FROM tasks WHERE run_id = ? AND kind = "
            "'analyze_asset'", (run["id"],))["state"] == "running"))
        paused = self.project.runs.pause(run["id"])
        self.assertEqual(paused["state"], "paused")
        GateRunner.gate.set()
        self.assertTrue(wait_until(lambda: not self.project.scheduler._active))
        candidates = self.project.db.one(
            "SELECT state FROM tasks WHERE run_id = ? AND kind = "
            "'build_candidates'", (run["id"],))
        self.assertEqual(candidates["state"], "queued")
        detail = self.project.runs.detail(run["id"])
        self.assertEqual(detail["state"], "paused")
        self.assertEqual(detail["tasks"][0]["state"], "completed")
        self.project.runs.resume(run["id"])
        self.assertTrue(self.project.scheduler.wait_idle(20))
        detail = self.project.runs.detail(run["id"])
        self.assertEqual(detail["state"], "completed")

    def test_cancel_does_not_publish_partial_work(self):
        run = self.project.runs.create(ratios=[0.5], weight_scales=[1.0],
                                       size=96)
        self.assertTrue(wait_until(lambda: bool(
            self.project.scheduler._active)))
        self.assertTrue(wait_until(lambda: GateRunner.cancel_seen.is_set()
                                   is False))
        cancelled = self.project.runs.cancel(run["id"])
        self.assertEqual(cancelled["state"], "cancelled")
        self.assertTrue(wait_until(lambda: not self.project.scheduler._active))
        detail = self.project.runs.detail(run["id"])
        self.assertEqual(detail["state"], "cancelled")
        self.assertEqual(detail["candidates"], [])
        self.assertTrue(all(task["state"] == "cancelled"
                            for task in detail["tasks"]))
        staging = os.path.join(self.project.root, "staging")
        leftovers = [] if not os.path.isdir(staging) else os.listdir(staging)
        self.assertEqual(leftovers, [])

    def test_recovery_completes_a_run_with_only_optional_failure(self):
        run_id = new_id("run")
        task_id = new_id("task")
        now = utcnow()
        snapshot = self.project.refresh_snapshot()
        with self.project.db.transaction() as db:
            db.insert("runs", {
                "id": run_id, "project_id": self.project.project_id,
                "kind": "single_asset", "state": "running", "paused": 0,
                "input_snapshot_json": json.dumps(snapshot),
                "target_json": "{}", "policy_json": "{}",
                "manifest_json": None, "summary_json": None,
                "created_at": now, "started_at": now, "finished_at": None,
                "error": None, "revision": 1, "idempotency_key": None,
                "ai_json": "{}",
            })
            db.insert("tasks", {
                "id": task_id, "run_id": run_id, "kind": "rank_candidates",
                "state": "failed", "deps_json": "[]",
                "payload_json": "{}", "input_hash": None,
                "output_json": None, "progress": 1.0, "message": "failed",
                "attempts": 1, "max_attempts": 1,
                "idempotency_key": "agent", "created_at": now,
                "started_at": now, "finished_at": now, "error": "down",
                "optional": 1,
            })
        root = self.project.root
        self.project.close()
        self.project = ProjectService.open(root, inline_workers=True,
                                           start_workers=False)
        run = self.project.runs.detail(run_id)
        self.assertEqual(run["state"], "completed")
        self.assertEqual(run["tasks"][0]["state"], "failed")

    def test_recovery_never_reports_false_success(self):
        run_id = new_id("run")
        task_id = new_id("task")
        attempt_id = new_id("att")
        snapshot = self.project.refresh_snapshot()
        now = utcnow()
        staging_rel = f"staging/{attempt_id}"
        staging = os.path.join(self.project.root, "staging", attempt_id)
        os.makedirs(staging)
        payload = {
            "source_path": self.project.source_path,
            "profile": "static_prop",
            "views": ["three_quarter"],
            "size": 96,
            "game": "",
            "asset_id": snapshot["asset_id"],
        }
        with self.project.db.transaction() as db:
            db.insert("runs", {
                "id": run_id, "project_id": self.project.project_id,
                "kind": "single_asset", "state": "running", "paused": 0,
                "input_snapshot_json": json.dumps(snapshot),
                "target_json": "{}", "policy_json": "{}",
                "manifest_json": None, "summary_json": None,
                "created_at": now, "started_at": now, "finished_at": None,
                "error": None, "revision": 1, "idempotency_key": None,
            })
            db.insert("tasks", {
                "id": task_id, "run_id": run_id, "kind": "analyze_asset",
                "state": "running", "deps_json": "[]",
                "payload_json": json.dumps(payload),
                "input_hash": snapshot["source"]["sha256"],
                "output_json": None, "progress": 0.0, "message": "running",
                "attempts": 1, "max_attempts": 2,
                "idempotency_key": "analyze", "created_at": now,
                "started_at": now, "finished_at": None, "error": None,
            })
            db.insert("attempts", {
                "id": attempt_id, "task_id": task_id, "state": "running",
                "worker": "process", "pid": 999999,
                "staging_rel": staging_rel, "started_at": now,
                "finished_at": None, "lease_until": None, "error": None,
            })
        root = self.project.root
        self.project.close()
        self.project = ProjectService.open(root, inline_workers=True,
                                           start_workers=False)
        task = self.project.db.one("SELECT * FROM tasks WHERE id = ?",
                                   (task_id,))
        attempt = self.project.db.one("SELECT * FROM attempts WHERE id = ?",
                                      (attempt_id,))
        self.assertEqual(attempt["state"], "interrupted")
        self.assertEqual(task["state"], "queued")
        self.assertIsNone(task["finished_at"])
        self.assertFalse(os.path.isdir(staging))
        self.project.scheduler.start()
        self.assertTrue(self.project.scheduler.wait_idle(30))
        task = self.project.db.one("SELECT * FROM tasks WHERE id = ?",
                                   (task_id,))
        self.assertEqual(task["state"], "completed")
        run = self.project.runs.detail(run_id)
        self.assertEqual(run["state"], "completed")
        self.assertIn("three_quarter/shaded", run["baseline"])


if __name__ == "__main__":
    unittest.main()
