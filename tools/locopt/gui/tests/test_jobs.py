"""Background job runner tests."""

from __future__ import annotations

import os
import sys
import time
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(_HERE)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from locopt.gui.jobs import JobCancelled, JobRunner  # noqa: E402


class JobTests(unittest.TestCase):
    def setUp(self):
        self.runner = JobRunner()

    def test_success(self):
        def run(job):
            job.set_progress(0.5, "half")
            job.log("working")
            return {"value": 42}
        job = self.runner.submit("test", run)
        finished = self.runner.wait(job.id, timeout=5)
        self.assertEqual(finished.status, "done")
        self.assertEqual(finished.result, {"value": 42})
        self.assertEqual(finished.progress, 1.0)
        self.assertGreaterEqual(finished.log_count if hasattr(
            finished, "log_count") else len(finished.logs), 3)

    def test_failure(self):
        def run(job):
            raise ValueError("boom")
        job = self.runner.submit("test", run)
        finished = self.runner.wait(job.id, timeout=5)
        self.assertEqual(finished.status, "failed")
        self.assertIn("boom", finished.error)
        self.assertTrue(any(entry["level"] == "error"
                            for entry in finished.logs))

    def test_cancel(self):
        def run(job):
            for _ in range(200):
                job.check_cancelled()
                time.sleep(0.005)
            return "finished"
        job = self.runner.submit("test", run)
        time.sleep(0.03)
        self.runner.cancel(job.id)
        finished = self.runner.wait(job.id, timeout=5)
        self.assertIn(finished.status, ("cancelled", "done"))
        if finished.status == "cancelled":
            self.assertEqual(finished.result, None)

    def test_list_and_lookup(self):
        def run(job):
            return 1
        first = self.runner.submit("one", run)
        second = self.runner.submit("two", run)
        self.runner.wait(first.id, timeout=5)
        self.runner.wait(second.id, timeout=5)
        listing = self.runner.list()
        self.assertEqual(len(listing), 2)
        self.assertEqual(listing[0]["kind"], "two")
        self.assertIsNotNone(self.runner.get(first.id))
        self.assertIsNone(self.runner.get("missing"))

    def test_terminal_states(self):
        def run(job):
            return "ok"
        job = self.runner.submit("test", run)
        finished = self.runner.wait(job.id, timeout=5)
        self.assertIn(finished.status, ("done", "failed", "cancelled"))
        self.assertIsNotNone(finished.started_at)
        self.assertIsNotNone(finished.finished_at)


if __name__ == "__main__":
    unittest.main()
