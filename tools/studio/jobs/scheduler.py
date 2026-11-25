"""Persistent, bounded task scheduler.

The scheduler is the only writer of task state.  Workers run in child processes
with a concurrency cap; results come back as JSON, and the main process verifies
and publishes artifacts before a task becomes ``completed``.

Crash recovery is pessimistic: a task that was ``running`` at process exit
becomes ``queued`` again (or ``failed`` once attempts are exhausted) and its old
attempt is marked ``interrupted``.  No crash can turn into a false success.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time

from ..errors import NotFound, ValidationError
from ..services.events import append_in_transaction
from ..util import new_id, strip_host_paths, utcnow
from .runner import InlineRunner, ProcessRunner, TaskRunError


class Scheduler:
    def __init__(self, *, db, root: str, project_id: str, artifacts,
                 events, max_workers: int = 1, inline: bool = False,
                 on_task_result=None, on_task_failed=None):
        self.db = db
        self.root = os.path.abspath(root)
        self.project_id = project_id
        self.artifacts = artifacts
        self.events = events
        self.max_workers = max(1, min(4, int(max_workers)))
        self.inline = bool(inline)
        self.on_task_result = on_task_result
        self.on_task_failed = on_task_failed
        self.runner_factory = None
        self.special_runners = {}
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._active: dict[str, tuple] = {}
        self._lock = threading.RLock()
        self._publish_lock = threading.RLock()
        self._recover()

    # -- lifecycle -------------------------------------------------------
    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._loop, name="studio-scheduler", daemon=True)
            self._thread.start()

    def stop(self, timeout: float = 15.0) -> None:
        with self._lock:
            thread = self._thread
        self._stop.set()
        self._wake.set()
        if thread:
            thread.join(timeout)
        with self._lock:
            runners = [entry[1] for entry in self._active.values()]
        for runner in runners:
            try:
                runner.request_cancel()
            except Exception:  # noqa: BLE001
                pass
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            with self._lock:
                if not self._active:
                    return
            time.sleep(0.05)
        # Last resort: terminate only the child processes this studio started.
        with self._lock:
            runners = [entry[1] for entry in self._active.values()]
        for runner in runners:
            force = getattr(runner, "force_terminate", None)
            if force is not None:
                try:
                    force()
                except Exception:  # noqa: BLE001
                    pass
        deadline = time.monotonic() + min(5.0, timeout)
        while time.monotonic() < deadline:
            with self._lock:
                if not self._active:
                    return
            time.sleep(0.05)
        raise RuntimeError(
            "studio workers did not stop; the project lock is retained")

    def wake(self) -> None:
        self._wake.set()

    def wait_idle(self, timeout: float = 120.0) -> bool:
        deadline = time.monotonic() + timeout
        self.start()
        while time.monotonic() < deadline:
            with self._lock:
                active = bool(self._active)
            pending = self.db.one(
                "SELECT COUNT(*) AS n FROM tasks WHERE state IN "
                "('queued','running')")
            if not active and not (pending and pending["n"]):
                self._finalize_runs()
                return True
            time.sleep(0.05)
        return False

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.pump()
            except Exception:  # noqa: BLE001 - keep the scheduler alive
                time.sleep(0.25)
            self._wake.wait(0.25)
            self._wake.clear()

    def pump(self) -> None:
        """Reap finished attempts and claim work. Safe to call repeatedly."""
        self._reap()
        while True:
            with self._lock:
                capacity = self.max_workers - len(self._active)
            if capacity <= 0:
                break
            claimed = self._claim_one()
            if claimed is None:
                break
            self._submit(claimed)
        self._finalize_runs()

    # -- claim/submit ----------------------------------------------------
    def _claimable(self) -> bool:
        row = self.db.one(
            "SELECT COUNT(*) AS n FROM tasks t JOIN runs r ON r.id = t.run_id "
            "WHERE t.state = 'queued' AND r.state = 'running' AND r.paused = 0")
        return bool(row and row["n"])

    def _claim_one(self):
        with self.db.transaction() as db:
            rows = db.query(
                "SELECT t.* FROM tasks t JOIN runs r ON r.id = t.run_id "
                "WHERE t.state = 'queued' AND r.state = 'running' "
                "AND r.paused = 0 ORDER BY t.created_at, t.rowid")
            for task in rows:
                deps = json.loads(task["deps_json"] or "[]")
                if deps:
                    placeholders = ",".join("?" for _ in deps)
                    done = db.query(
                        f"SELECT id FROM tasks WHERE id IN ({placeholders}) "
                        f"AND state = 'completed'", deps)
                    if len(done) != len(deps):
                        continue
                attempt_id = new_id("att")
                staging_rel = f"staging/{attempt_id}"
                now = utcnow()
                attempts = int(task["attempts"]) + 1
                db.update("tasks", {
                    "state": "running", "attempts": attempts,
                    "started_at": now, "progress": 0.0,
                    "message": "worker started", "error": None,
                }, "id = ?", (task["id"],))
                db.insert("attempts", {
                    "id": attempt_id,
                    "task_id": task["id"],
                    "state": "running",
                    "worker": "inline" if self.inline else "process",
                    "pid": None,
                    "staging_rel": staging_rel,
                    "started_at": now,
                    "finished_at": None,
                    "lease_until": None,
                    "error": None,
                })
                append_in_transaction(
                    db, task["run_id"], "task_started",
                    {"kind": task["kind"], "attempt": attempts},
                    task_id=task["id"], attempt_id=attempt_id)
                claimed = dict(task)
                claimed["attempts"] = attempts
                claimed["attempt_id"] = attempt_id
                claimed["staging_rel"] = staging_rel
                return claimed
        return None

    def _submit(self, task: dict) -> None:
        staging = os.path.join(self.root, *task["staging_rel"].split("/"))
        os.makedirs(staging, exist_ok=True)
        payload = json.loads(task["payload_json"])
        payload.setdefault("task_id", task["id"])
        payload.setdefault("run_id", task["run_id"])

        def on_event(event_type: str, event_payload: dict) -> None:
            self._worker_event(task, event_type, event_payload)

        special = self.special_runners.get(task["kind"])
        if special is not None:
            runner = special(kind=task["kind"], payload=payload,
                             staging=staging, on_event=on_event)
        else:
            factory = self.runner_factory or (
                InlineRunner if self.inline else ProcessRunner)
            runner = factory(kind=task["kind"], payload=payload,
                             staging=staging, on_event=on_event)
        future_holder = {}

        def target():
            try:
                envelope = runner.run()
            except TaskRunError as exc:
                envelope = {"ok": False, "cancelled": exc.cancelled,
                            "error": str(exc),
                            "traceback": exc.traceback_text}
            except Exception as exc:  # noqa: BLE001
                envelope = {"ok": False,
                            "error": f"{type(exc).__name__}: {exc}"}
            future_holder["envelope"] = envelope
            future_holder["done"] = True

        future_holder["done"] = False
        thread = threading.Thread(target=target,
                                  name=f"studio-task-{task['id'][-6:]}",
                                  daemon=True)
        with self._lock:
            self._active[task["id"]] = (future_holder, runner, task)
        thread.start()

    def _reap(self) -> None:
        finished = []
        with self._lock:
            for task_id, entry in list(self._active.items()):
                holder, runner, task = entry
                if holder.get("done") and not holder.get("handled"):
                    holder["handled"] = True
                    finished.append((task_id, entry))
        for task_id, (holder, runner, task) in finished:
            try:
                self._complete(task, holder.get("envelope") or {
                    "ok": False, "error": "worker produced no envelope"})
            except Exception as exc:  # noqa: BLE001
                self._fail(task, f"scheduler failed to publish result: {exc}")
            finally:
                with self._lock:
                    self._active.pop(task_id, None)

    def _worker_event(self, task: dict, event_type: str,
                      payload: dict) -> None:
        text = payload.get("message")
        progress = payload.get("progress")
        values = {}
        if text:
            values["message"] = str(text)[:500]
        if isinstance(progress, (int, float)):
            values["progress"] = max(0.0, min(1.0, float(progress)))
        if values:
            self.db.update("tasks", values, "id = ?", (task["id"],))
        self.events.append(
            task["run_id"], event_type, payload, task_id=task["id"],
            attempt_id=task["attempt_id"])

    # -- completion ------------------------------------------------------
    def _complete(self, task: dict, envelope: dict) -> None:
        if envelope.get("cancelled"):
            self._cancel_attempt(task, envelope.get("error")
                                 or "cancellation requested")
            return
        if not envelope.get("ok"):
            self._fail(task, envelope.get("error") or "worker failed")
            return
        result = envelope.get("result") or {}
        run = self.db.one("SELECT * FROM runs WHERE id = ?", (task["run_id"],))
        if run is None:
            raise NotFound(f"run {task['run_id']} disappeared")
        staging = os.path.join(self.root, *task["staging_rel"].split("/"))
        try:
            expected = task.get("input_hash")
            actual = result.get("source_sha256")
            if expected and actual and expected != actual:
                raise ValidationError(
                    "the source asset changed while the task was running; "
                    "the result was discarded")
            artifact_map = {}
            for item in result.get("files") or []:
                artifact = self.artifacts.ingest(
                    item["path"], kind=item.get("kind", "file"),
                    name=item.get("label") or item.get("name") or "file",
                    staging_dir=staging, run_id=task["run_id"],
                    task_id=task["id"])
                artifact_map[item.get("label") or item.get("name")] = \
                    artifact["id"]
            with self._publish_lock:
                # A cancel that arrived while the worker result was being
                # ingested must discard the result. Holding the publication
                # lock makes the cancel check and the publish atomic relative
                # to cancel_run().
                run = self.db.one("SELECT * FROM runs WHERE id = ?",
                                  (task["run_id"],))
                if run is None or run["state"] == "cancelled":
                    raise TaskRunError("run was cancelled", cancelled=True)
                output = strip_host_paths(dict(result), root=self.root)
                output["artifacts"] = artifact_map
                if task["kind"] == "build_candidates":
                    self._insert_candidates(task, run, result, artifact_map)
                if self.on_task_result is not None:
                    self.on_task_result(task, output)
                with self.db.transaction() as db:
                    db.update("tasks", {
                        "state": "completed", "finished_at": utcnow(),
                        "progress": 1.0, "message": "completed",
                        "output_json": json.dumps(output, ensure_ascii=False,
                                                  sort_keys=True),
                        "error": None,
                    }, "id = ?", (task["id"],))
                    db.update("attempts", {
                        "state": "completed", "finished_at": utcnow(),
                    }, "id = ?", (task["attempt_id"],))
                    append_in_transaction(
                        db, task["run_id"], "task_completed",
                        {"kind": task["kind"]}, task_id=task["id"],
                        attempt_id=task["attempt_id"])
        except TaskRunError as exc:
            self._cancel_attempt(task, str(exc))
            return
        except Exception as exc:  # noqa: BLE001
            self._fail(task, f"result rejected: {exc}")
            return
        finally:
            self._cleanup_staging(staging)

    def _insert_candidates(self, task: dict, run: dict, result: dict,
                           artifact_map: dict) -> None:
        policy = json.loads(run["policy_json"])
        from .publish import insert_candidates
        insert_candidates(
            self.db, run_id=task["run_id"], policy=policy, result=result,
            artifact_map=artifact_map, task_id=task["id"],
            attempt_id=task["attempt_id"])

    def _fail(self, task: dict, message: str) -> None:
        staging = os.path.join(self.root, *task["staging_rel"].split("/"))
        optional = bool(task.get("optional"))
        with self.db.transaction() as db:
            db.update("tasks", {
                "state": "failed", "finished_at": utcnow(),
                "message": "optional task failed" if optional else "failed",
                "error": str(message)[:4000],
            }, "id = ?", (task["id"],))
            db.update("attempts", {
                "state": "failed", "finished_at": utcnow(),
                "error": str(message)[:4000],
            }, "id = ?", (task["attempt_id"],))
            if not optional:
                db.update("runs", {
                    "state": "failed", "finished_at": utcnow(),
                    "error": str(message)[:4000],
                }, "id = ?", (task["run_id"],))
            append_in_transaction(
                db, task["run_id"], "task_failed",
                {"kind": task["kind"], "optional": optional,
                 "error": str(message)[:1000]},
                task_id=task["id"], attempt_id=task["attempt_id"])
            if not optional:
                append_in_transaction(
                    db, task["run_id"], "run_interrupted",
                    {"state": "failed", "error": str(message)[:1000]})
        if self.on_task_failed is not None:
            try:
                self.on_task_failed(task, str(message))
            except Exception:  # noqa: BLE001
                pass
        if not optional:
            self._block_dependents(task["run_id"])
        self._cleanup_staging(staging)

    def cancel_run(self, run_id: str) -> None:
        """Cancel queued work and ask active workers to stop cooperatively."""
        with self._publish_lock:
            current = self.db.one("SELECT * FROM runs WHERE id = ?", (run_id,))
            if current is None:
                raise NotFound(f"run {run_id} disappeared")
            if current["state"] in ("completed", "failed", "cancelled"):
                raise ValidationError(
                    f"run already finished ({current['state']})")
            with self.db.transaction() as db:
                db.update("runs", {
                    "state": "cancelled", "paused": 0, "finished_at": utcnow(),
                }, "id = ?", (run_id,))
                queued = db.query(
                    "SELECT * FROM tasks WHERE run_id = ? AND state = 'queued'",
                    (run_id,))
                for task in queued:
                    db.update("tasks", {
                        "state": "cancelled", "finished_at": utcnow(),
                        "message": "run cancelled",
                    }, "id = ?", (task["id"],))
                    append_in_transaction(
                        db, run_id, "task_cancelled",
                        {"kind": task["kind"], "state": "cancelled"},
                        task_id=task["id"])
        with self._lock:
            runners = [entry[1] for entry in self._active.values()
                       if entry[2]["run_id"] == run_id]
        for runner in runners:
            runner.request_cancel()
        self.wake()

    def _block_dependents(self, run_id: str) -> None:
        """Fail queued tasks whose dependency can never complete."""
        while True:
            changed = False
            with self.db.transaction() as db:
                queued = db.query(
                    "SELECT * FROM tasks WHERE run_id = ? AND state = 'queued'",
                    (run_id,))
                for task in queued:
                    deps = json.loads(task["deps_json"] or "[]")
                    if not deps:
                        continue
                    placeholders = ",".join("?" for _ in deps)
                    rows = db.query(
                        f"SELECT id, state, optional FROM tasks WHERE id IN "
                        f"({placeholders})", deps)
                    blocked = any(
                        row["state"] in ("failed", "cancelled", "interrupted")
                        for row in rows)
                    if blocked:
                        db.update("tasks", {
                            "state": "cancelled", "finished_at": utcnow(),
                            "message": "dependency failed",
                        }, "id = ?", (task["id"],))
                        append_in_transaction(
                            db, run_id, "task_cancelled",
                            {"kind": task["kind"],
                             "reason": "dependency failed"},
                            task_id=task["id"])
                        changed = True
            if not changed:
                break

    def _cancel_attempt(self, task: dict, message: str) -> None:
        staging = os.path.join(self.root, *task["staging_rel"].split("/"))
        run = self.db.one("SELECT * FROM runs WHERE id = ?", (task["run_id"],))
        task_state = "cancelled"
        with self.db.transaction() as db:
            db.update("attempts", {
                "state": "cancelled", "finished_at": utcnow(),
                "error": str(message)[:4000],
            }, "id = ?", (task["attempt_id"],))
            if run and run["state"] not in ("cancelled",):
                attempts = int(task.get("attempts") or 1)
                if attempts < int(self.db.one(
                        "SELECT max_attempts FROM tasks WHERE id = ?",
                        (task["id"],))["max_attempts"]):
                    task_state = "queued"
            db.update("tasks", {
                "state": task_state, "finished_at": utcnow(),
                "message": "cancelled" if task_state == "cancelled"
                           else "retry queued",
                "error": None if task_state == "queued" else str(message)[:4000],
            }, "id = ?", (task["id"],))
            append_in_transaction(
                db, task["run_id"], "task_cancelled",
                {"kind": task["kind"], "state": task_state},
                task_id=task["id"], attempt_id=task["attempt_id"])
        self._cleanup_staging(staging)

    def _finalize_runs(self) -> None:
        runs = self.db.query("SELECT * FROM runs WHERE state = 'running'")
        for run in runs:
            self._block_dependents(run["id"])
            active = self.db.one(
                "SELECT COUNT(*) AS n FROM tasks WHERE run_id = ? "
                "AND state IN ('queued', 'running')", (run["id"],))
            if active and active["n"]:
                continue
            failed = self.db.one(
                "SELECT COUNT(*) AS n FROM tasks WHERE run_id = ? "
                "AND state = 'failed' AND optional = 0", (run["id"],))
            cancelled = self.db.one(
                "SELECT COUNT(*) AS n FROM tasks WHERE run_id = ? "
                "AND state = 'cancelled'", (run["id"],))
            state = "failed" if failed and failed["n"] else "completed"
            if cancelled and cancelled["n"] and run["kind"] != "asset_pack":
                state = "cancelled"
            summary = self._run_summary(run["id"])
            with self.db.transaction() as db:
                db.update("runs", {
                    "state": state, "finished_at": utcnow(),
                    "summary_json": json.dumps(summary, sort_keys=True),
                }, "id = ?", (run["id"],))
                append_in_transaction(
                    db, run["id"], "run_completed",
                    {"state": state, "summary": summary})
            self.write_manifest(run["id"])

    def _run_summary(self, run_id: str) -> dict:
        candidates = self.db.query(
            "SELECT status, validation_json, metrics_json FROM candidates "
            "WHERE run_id = ?", (run_id,))
        changed = 0
        preserved = 0
        failed = 0
        for row in candidates:
            if row["status"] == "ready":
                changed += 1
            elif row["status"] == "failed":
                failed += 1
            else:
                preserved += 1
        return {"candidates": len(candidates), "ready": changed,
                "preserved": preserved, "failed": failed,
                "note": "counts describe candidates, not hardware acceptance"}

    def write_manifest(self, run_id: str) -> dict | None:
        run = self.db.one("SELECT * FROM runs WHERE id = ?", (run_id,))
        if run is None:
            return None
        tasks = self.db.query(
            "SELECT id, kind, state, output_json FROM tasks WHERE run_id = ? "
            "ORDER BY created_at", (run_id,))
        candidates = self.db.query(
            "SELECT id, label, status, evidence, validation_json "
            "FROM candidates WHERE run_id = ? ORDER BY created_at", (run_id,))
        manifest = {
            "schema_version": 1,
            "run_id": run_id,
            "project_id": run["project_id"],
            "kind": run["kind"],
            "state": run["state"],
            "created_at": run["created_at"],
            "finished_at": run["finished_at"],
            "input_snapshot": json.loads(run["input_snapshot_json"]),
            "target": json.loads(run["target_json"]),
            "policy": json.loads(run["policy_json"]),
            "tasks": [{"id": t["id"], "kind": t["kind"], "state": t["state"]}
                      for t in tasks],
            "candidates": [
                {"id": c["id"], "label": c["label"], "status": c["status"],
                 "evidence": c["evidence"],
                 "checks": (json.loads(c["validation_json"]).get("status"))}
                for c in candidates],
        }
        path = os.path.join(self.root, "runs", run_id, "manifest.json")
        from ..util import write_json_atomic
        write_json_atomic(path, manifest)
        with self.db.transaction() as db:
            db.update("runs", {"manifest_json": json.dumps(manifest,
                                                           sort_keys=True)},
                      "id = ?", (run_id,))
        return manifest

    def _recover_runs(self) -> None:
        with self.db.transaction() as db:
            runs = db.query("SELECT id, kind FROM runs WHERE state = 'running'")
            for run in runs:
                active = db.one(
                    "SELECT COUNT(*) AS n FROM tasks WHERE run_id = ? "
                    "AND state IN ('queued', 'running')", (run["id"],))
                if active and active["n"]:
                    continue
                failed = db.one(
                    "SELECT COUNT(*) AS n FROM tasks WHERE run_id = ? "
                    "AND state = 'failed' AND optional = 0", (run["id"],))
                state = "failed" if failed and failed["n"] else "completed"
                db.update("runs", {
                    "state": state, "finished_at": utcnow(),
                    "error": None if state == "completed"
                             else "recovered after process exit",
                }, "id = ?", (run["id"],))
                append_in_transaction(
                    db, run["id"], "run_completed", {
                        "state": state, "recovered": True,
                    })

    # -- recovery --------------------------------------------------------
    def _recover(self) -> None:
        interrupted = self.db.query(
            "SELECT a.*, t.run_id, t.kind FROM attempts a "
            "JOIN tasks t ON t.id = a.task_id WHERE a.state = 'running'")
        if interrupted:
            with self.db.transaction() as db:
                for attempt in interrupted:
                    db.update("attempts", {
                        "state": "interrupted", "finished_at": utcnow(),
                        "error": "studio exited while the attempt was running",
                    }, "id = ?", (attempt["id"],))
                    task = db.one("SELECT * FROM tasks WHERE id = ?",
                                  (attempt["task_id"],))
                    if task and task["state"] == "running":
                        attempts = int(task["attempts"])
                        max_attempts = int(task["max_attempts"])
                        new_state = ("queued" if attempts < max_attempts
                                     else "failed")
                        db.update("tasks", {
                            "state": new_state, "started_at": None,
                            "finished_at": utcnow() if new_state == "failed"
                                          else None,
                            "message": "recovered after interruption",
                            "error": None if new_state == "queued"
                                     else "attempts exhausted after crash",
                        }, "id = ?", (task["id"],))
                        append_in_transaction(
                            db, attempt["run_id"], "run_interrupted", {
                                "task_id": task["id"],
                                "attempt_id": attempt["id"],
                                "state": new_state,
                                "reason": "process exit",
                            }, task_id=task["id"],
                            attempt_id=attempt["id"])
        self._recover_runs()
        # Remove staging trees that no live attempt owns.  The lock guarantees
        # no other studio process is writing them.
        live = {row["staging_rel"] for row in self.db.query(
            "SELECT staging_rel FROM attempts WHERE state = 'running'")}
        staging_root = os.path.join(self.root, "staging")
        if os.path.isdir(staging_root):
            for name in os.listdir(staging_root):
                # Never touch user files that happen to live under staging/.
                # Studio-owned attempts always use the att_ prefix.
                if not name.startswith("att_"):
                    continue
                rel = f"staging/{name}"
                if rel in live:
                    continue
                target = os.path.join(staging_root, name)
                if os.path.isdir(target):
                    shutil.rmtree(target, ignore_errors=True)
                else:
                    try:
                        os.unlink(target)
                    except OSError:
                        pass

    def _cleanup_staging(self, staging: str) -> None:
        if os.path.isdir(staging):
            shutil.rmtree(staging, ignore_errors=True)
