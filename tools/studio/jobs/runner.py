"""Task runners: a real child process and an in-process test runner."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time

from ..util import write_json_atomic


def worker_command(*, kind: str, payload: str, result: str, events: str,
                   staging: str, cancel: str,
                   executable: str | None = None,
                   frozen: bool | None = None) -> list[str]:
    """Build the child command for a source checkout or a frozen executable.

    In a PyInstaller bundle ``sys.executable`` is CELiteStudio.exe, not a
    Python interpreter.  The packaged executable therefore has an explicit
    internal worker mode, recognised before any window/server startup.
    """
    args = [
        "--kind", kind,
        "--payload", payload,
        "--result", result,
        "--events", events,
        "--staging", staging,
        "--cancel", cancel,
    ]
    is_frozen = getattr(sys, "frozen", False) if frozen is None else bool(frozen)
    python = executable or sys.executable
    if is_frozen:
        return [python, "--studio-worker", *args]
    worker = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "worker.py")
    return [python, "-B", worker, *args]


class TaskRunError(RuntimeError):
    def __init__(self, message: str, *, cancelled: bool = False,
                 traceback_text: str = ""):
        super().__init__(message)
        self.cancelled = cancelled
        self.traceback_text = traceback_text


class ProcessRunner:
    """One bounded child process per task attempt.

    stdout/stderr go to ``worker.log`` in the attempt staging directory.  The
    process gets a new process group on Windows so a cancel can terminate the
    whole tree that the studio started, never an unrelated process by name.
    """

    def __init__(self, *, kind: str, payload: dict, staging: str,
                 on_event, timeout_s: float = 900.0,
                 cancel_grace_s: float = 2.0,
                 executable: str | None = None,
                 frozen: bool | None = None):
        self.kind = kind
        self.payload = payload
        self.staging = os.path.abspath(staging)
        self.on_event = on_event
        self.timeout_s = timeout_s
        self.cancel_grace_s = cancel_grace_s
        # ``executable``/``frozen`` let tests and the packaged smoke harness
        # ask an installed CELiteStudio.exe to act as the worker without
        # changing global ``sys.frozen`` semantics.
        self.executable = executable
        self._frozen_override = frozen
        self._process: subprocess.Popen | None = None
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._events_offset = 0
        self.events_path = os.path.join(self.staging, "events.ndjson")
        self.cancel_path = os.path.join(self.staging, "cancel.requested")

    def request_cancel(self) -> None:
        self._cancelled.set()
        try:
            with open(self.cancel_path, "w", encoding="ascii") as handle:
                handle.write("1")
        except OSError:
            pass

    def force_terminate(self) -> None:
        with self._lock:
            process = self._process
        if process is not None:
            self._terminate_tree(process)

    def run(self) -> dict:
        os.makedirs(self.staging, exist_ok=True)
        payload_path = os.path.join(self.staging, "payload.json")
        result_path = os.path.join(self.staging, "result.json")
        write_json_atomic(payload_path, self.payload)
        for stale in (result_path, self.cancel_path):
            if os.path.isfile(stale):
                try:
                    os.unlink(stale)
                except OSError:
                    pass
        if self._cancelled.is_set():
            self.request_cancel()
        command = worker_command(
            kind=self.kind,
            payload=payload_path,
            result=result_path,
            events=self.events_path,
            staging=self.staging,
            cancel=self.cancel_path,
            executable=self.executable,
            frozen=self._frozen_override)
        log_path = os.path.join(self.staging, "worker.log")
        creationflags = 0
        kwargs: dict = {}
        if os.name == "nt":
            creationflags = (subprocess.CREATE_NEW_PROCESS_GROUP
                             | getattr(subprocess, "CREATE_NO_WINDOW", 0))
            kwargs["creationflags"] = creationflags
        else:
            kwargs["start_new_session"] = True
        with open(log_path, "ab") as log:
            # The staging directory is owned and writable.  Never make the
            # bundle directory or an arbitrary caller CWD the working
            # directory (which could be read-only or invite stray writes).
            process = subprocess.Popen(
                command, cwd=self.staging,
                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                **kwargs)
            with self._lock:
                self._process = process
            deadline = time.monotonic() + self.timeout_s
            graceful_deadline = None
            while True:
                code = process.poll()
                self._drain_events()
                if code is not None:
                    break
                if self._cancelled.is_set():
                    if graceful_deadline is None:
                        graceful_deadline = time.monotonic() + \
                            self.cancel_grace_s
                    elif time.monotonic() >= graceful_deadline:
                        self._terminate_tree(process)
                        code = process.poll()
                        break
                if time.monotonic() >= deadline:
                    self._terminate_tree(process)
                    raise TaskRunError(
                        f"task exceeded its {self.timeout_s:.0f}s timeout",
                        cancelled=self._cancelled.is_set())
                time.sleep(0.08)
        self._drain_events()
        if self._cancelled.is_set():
            raise TaskRunError("cancellation requested", cancelled=True)
        if not os.path.isfile(result_path):
            tail = _tail(log_path)
            raise TaskRunError(
                f"worker exited {code} without a result file"
                + (f": {tail}" if tail else ""))
        try:
            with open(result_path, "r", encoding="utf-8") as handle:
                envelope = json.load(handle)
        except Exception as exc:  # noqa: BLE001
            raise TaskRunError(f"worker result is not JSON: {exc}") from exc
        if code != 0 and envelope.get("ok"):
            raise TaskRunError(f"worker exited {code} after reporting success")
        return envelope

    def _drain_events(self) -> None:
        if not os.path.isfile(self.events_path):
            return
        try:
            with open(self.events_path, "r", encoding="utf-8") as handle:
                handle.seek(self._events_offset)
                for line in handle:
                    if not line.endswith("\n"):
                        break
                    self._events_offset += len(line.encode("utf-8"))
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    self.on_event(event.get("type", "progress"),
                                  event.get("payload") or {})
        except OSError:
            return

    @staticmethod
    def _terminate_tree(process: subprocess.Popen) -> None:
        if process.poll() is not None:
            return
        if os.name == "nt":
            try:
                subprocess.run(
                    ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=10, check=False)
            except Exception:  # noqa: BLE001
                process.kill()
        else:
            try:
                os.killpg(process.pid, 15)
                process.wait(timeout=2)
            except Exception:  # noqa: BLE001
                try:
                    os.killpg(process.pid, 9)
                except Exception:  # noqa: BLE001
                    process.kill()


class InlineRunner:
    """Deterministic test runner. Executes the same worker entry function."""

    def __init__(self, *, kind: str, payload: dict, staging: str,
                 on_event, timeout_s: float = 900.0, **_ignored):
        self.kind = kind
        self.payload = payload
        self.staging = os.path.abspath(staging)
        self.on_event = on_event
        self.cancel_path = os.path.join(self.staging, "cancel.requested")

    def request_cancel(self) -> None:
        with open(self.cancel_path, "w", encoding="ascii") as handle:
            handle.write("1")

    def force_terminate(self) -> None:
        # The in-process runner cannot be killed safely; the worker checks the
        # cancel marker between deterministic steps.
        self.request_cancel()

    def run(self) -> dict:
        from .tasks import run_payload
        os.makedirs(self.staging, exist_ok=True)
        events_path = os.path.join(self.staging, "events.ndjson")
        envelope = run_payload(self.kind, self.payload, self.staging,
                               events_path=events_path,
                               cancel_path=self.cancel_path)
        if os.path.isfile(events_path):
            with open(events_path, "r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    self.on_event(event.get("type", "progress"),
                                  event.get("payload") or {})
        if envelope.get("cancelled"):
            raise TaskRunError("cancellation requested", cancelled=True)
        return envelope


def _tail(path: str, limit: int = 2000) -> str:
    try:
        with open(path, "rb") as handle:
            handle.seek(0, os.SEEK_END)
            size = handle.tell()
            handle.seek(max(0, size - limit))
            return handle.read().decode("utf-8", "replace").strip()
    except OSError:
        return ""
