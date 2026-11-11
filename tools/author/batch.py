"""Resumable batch authoring controller.

The controller processes the session queue in deterministic priority order
(estimated cost, then asset id), enforces category concurrency and AI request
budgets, and can run dry, without AI, or human-only.  On provider or process
failure the queue remains resumable.
"""

from __future__ import annotations

import os
import threading
import time

from .classify import KEYWORDS
from .engine import run_asset

TERMINAL_STATUSES = ("approved", "failed", "preserved", "needs_review",
                     "validated")

# Category-specific concurrency.  Unknown categories use the global worker
# count; conservative categories are serialized.
CATEGORY_CONCURRENCY = {
    "character": 1,
    "sign_text": 1,
    "unknown": 1,
    "building": 2,
    "foliage": 2,
}


def category_hint(path: str) -> str:
    text = str(path).lower().replace("\\", "/")
    for category, words in KEYWORDS:
        if any(word in text for word in words):
            return category
    return "static_prop"


def estimate_cost(path: str) -> int:
    try:
        size = os.path.getsize(path)
    except OSError:
        return 0
    multiplier = 4 if str(path).lower().endswith(".nif") else 1
    return int(size * multiplier)


class _Limiter:
    def __init__(self, per_minute: int):
        self.per_minute = max(1, int(per_minute))
        self._times: list[float] = []
        self._lock = threading.Lock()

    def acquire(self) -> None:
        while True:
            with self._lock:
                now = time.monotonic()
                self._times = [value for value in self._times
                               if now - value < 60.0]
                if len(self._times) < self.per_minute:
                    self._times.append(now)
                    return
                wait = 60.0 - (now - self._times[0])
            time.sleep(max(0.01, wait))


class _Budget:
    def __init__(self, maximum: int):
        self.maximum = max(0, int(maximum))
        self.used = 0
        self._lock = threading.Lock()

    def take(self) -> bool:
        with self._lock:
            if self.used >= self.maximum:
                return False
            self.used += 1
            return True


def plan_batch(session, *, limit: int | None = None,
               include_terminal: bool = False) -> list[dict]:
    jobs = [job for job in session.jobs
            if include_terminal or job.get("status") not in TERMINAL_STATUSES]
    jobs.sort(key=lambda item: (int(item.get("estimated_cost") or 0),
                                str(item.get("asset_id"))))
    if limit:
        jobs = jobs[:int(limit)]
    return jobs


def run_batch(session, *, client=None, limit: int | None = None,
              dry_run: bool = False, no_ai: bool = False,
              human_only: bool = False, jobs: int = 1,
              force: bool = False, max_ai_requests: int | None = None,
              rate_limit_per_minute: int | None = None,
              per_asset_timeout_s: float | None = None,
              include_terminal: bool = False) -> dict:
    started = time.monotonic()
    if force:
        for job in session.jobs:
            if job.get("status") in TERMINAL_STATUSES:
                session.update_job(job["asset_id"], status="pending")
    for job in session.queue.get("jobs") or []:
        if not job.get("estimated_cost"):
            job["estimated_cost"] = estimate_cost(job.get("local_path") or "")
    session.save()
    selected = plan_batch(session, limit=limit, include_terminal=include_terminal)
    if not selected:
        return {"status": "ok", "processed": 0, "results": [],
                "note": "queue has no pending assets",
                "dry_run": bool(dry_run)}

    if dry_run:
        return {
            "status": "ok",
            "dry_run": True,
            "would_process": len(selected),
            "queue": [{key: job.get(key) for key in (
                "asset_id", "kind", "source", "estimated_cost", "status",
                "category")} for job in selected],
            "ai": not (no_ai or human_only),
        }

    config = session.config
    ai_budget = _Budget(
        max_ai_requests if max_ai_requests is not None
        else int(config.get("max_ai_requests") or 0))
    limiter = _Limiter(
        rate_limit_per_minute if rate_limit_per_minute is not None
        else int(config.get("ai_rate_limit_per_minute") or 30))
    timeout = (per_asset_timeout_s if per_asset_timeout_s is not None
               else float(config.get("per_asset_timeout_s") or 300.0))
    workers = max(1, int(jobs or 1))
    results: list[dict | None] = [None] * len(selected)

    def task(index: int, job: dict) -> dict:
        use_client = None
        if client is not None and not no_ai and not human_only:
            if ai_budget.take():
                limiter.acquire()
                use_client = client
        local_started = time.monotonic()
        try:
            result = run_asset(session, job["asset_id"], client=use_client,
                               no_ai=no_ai or use_client is None,
                               human_only=human_only, force=force,
                               runtime_limit_s=timeout)
        except Exception as exc:  # noqa: BLE001 - keep the session resumable
            session.update_job(job["asset_id"], status="failed",
                               error=str(exc))
            result = {"asset_id": job["asset_id"], "status": "failed",
                      "error": str(exc)}
        result["elapsed_s"] = round(time.monotonic() - local_started, 3)
        result["ai_used"] = use_client is not None
        if result.get("elapsed_s") and result["elapsed_s"] > timeout:
            result["warning"] = "per-asset runtime exceeded the timeout"
        return result

    if workers == 1:
        for index, job in enumerate(selected):
            results[index] = task(index, job)
    else:
        # A small worker queue with per-category gates.  Gates are acquired by
        # workers, never by the scheduling thread, so a category can never
        # deadlock the submission loop.
        import queue

        work: queue.Queue = queue.Queue()
        for index, job in enumerate(selected):
            work.put((index, job))
        gates = {
            category: threading.Semaphore(min(workers, cap))
            for category, cap in CATEGORY_CONCURRENCY.items()
        }

        def worker() -> None:
            while True:
                try:
                    index, job = work.get_nowait()
                except queue.Empty:
                    return
                category = category_hint(job.get("source") or "")
                gate = gates.get(category)
                if gate is not None:
                    gate.acquire()
                try:
                    results[index] = task(index, job)
                finally:
                    if gate is not None:
                        gate.release()
                    work.task_done()

        threads = [threading.Thread(target=worker, daemon=True)
                   for _ in range(workers)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

    clean = [result for result in results if result is not None]
    counts = {}
    for result in clean:
        status = str(result.get("status"))
        counts[status] = counts.get(status, 0) + 1
    summary = {
        "status": "ok",
        "processed": len(clean),
        "results": clean,
        "counts": counts,
        "ai_requests": ai_budget.used,
        "dry_run": False,
        "elapsed_s": round(time.monotonic() - started, 3),
        "queue_remaining": len(plan_batch(session)),
    }
    path = os.path.join(session.root, "logs", "batch_report.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    import json
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(summary, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return summary
