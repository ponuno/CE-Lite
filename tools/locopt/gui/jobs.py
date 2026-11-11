"""Background job runner for the locopt GUI.

Every long action is a job.  The HTTP request returns a job id immediately; the
UI polls ``/api/jobs/{id}`` and receives log lines over SSE.  A job can be
cancelled cooperatively; the worker checks ``job.cancelled`` between steps.
"""

from __future__ import annotations

import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable

STATES = ("queued", "running", "done", "failed", "cancelled")
TERMINAL = ("done", "failed", "cancelled")


class JobCancelled(RuntimeError):
    pass


@dataclass
class Job:
    id: str
    kind: str
    status: str = "queued"
    progress: float = 0.0
    message: str = ""
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    result: Any = None
    error: str = ""
    logs: list[dict] = field(default_factory=list)
    _cancel: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock)

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        self._cancel.set()
        self.log("cancellation requested")
        if self.status == "queued":
            self.status = "cancelled"
            self.finished_at = time.time()

    def log(self, message: str, *, level: str = "info") -> None:
        with self._lock:
            sequence = len(self.logs) + 1
            self.logs.append({
                "seq": sequence,
                "time": round(time.time(), 3),
                "level": level,
                "message": str(message),
            })

    def set_progress(self, value: float, message: str = "") -> None:
        self.progress = max(0.0, min(1.0, float(value)))
        if message:
            self.message = str(message)
            self.log(message)

    def check_cancelled(self) -> None:
        if self.cancelled:
            raise JobCancelled("job cancelled")

    def to_dict(self, *, include_logs: bool = True) -> dict:
        value = {
            "id": self.id,
            "kind": self.kind,
            "status": self.status,
            "progress": round(self.progress, 4),
            "message": self.message,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "error": self.error,
            "result": self.result,
            "log_count": len(self.logs),
        }
        if include_logs:
            value["logs"] = list(self.logs)
        return value


class JobRunner:
    def __init__(self):
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._lock = threading.Lock()

    def submit(self, kind: str, fn: Callable[[Job], Any]) -> Job:
        job = Job(id="job_" + uuid.uuid4().hex[:16], kind=str(kind))
        with self._lock:
            self._jobs[job.id] = job
            self._order.append(job.id)
        job.log(f"queued {kind}")
        thread = threading.Thread(
            target=self._run, args=(job, fn), name=f"locopt-{kind}",
            daemon=True)
        job._thread = thread
        thread.start()
        return job

    def _run(self, job: Job, fn: Callable[[Job], Any]) -> None:
        if job.cancelled:
            job.status = "cancelled"
            job.finished_at = time.time()
            return
        job.status = "running"
        job.started_at = time.time()
        job.log(f"started {job.kind}")
        try:
            result = fn(job)
            job.check_cancelled()
            job.result = result
            job.status = "done"
            job.progress = 1.0
            job.log("done")
        except JobCancelled:
            job.status = "cancelled"
            job.log("cancelled", level="warning")
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI
            job.status = "failed"
            job.error = f"{type(exc).__name__}: {exc}"
            job.log(job.error, level="error")
            job.log(traceback.format_exc(limit=6), level="debug")
        finally:
            job.finished_at = time.time()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self, *, limit: int = 50) -> list[dict]:
        with self._lock:
            ids = self._order[-limit:]
            jobs = [self._jobs[job_id].to_dict(include_logs=False)
                    for job_id in ids]
        return list(reversed(jobs))

    def cancel(self, job_id: str) -> dict:
        job = self.get(job_id)
        if job is None:
            return {"status": "not_found", "id": job_id}
        job.cancel()
        return {"status": job.status, "id": job_id}

    def wait(self, job_id: str, timeout: float = 30.0) -> Job | None:
        job = self.get(job_id)
        if job is None:
            return None
        deadline = time.time() + timeout
        while time.time() < deadline:
            if job.status in TERMINAL:
                return job
            time.sleep(0.01)
        return job
