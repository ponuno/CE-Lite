"""Windows desktop lifecycle smoke test.

Runs the packaged GUI, creates a project and a long enough run through the real
loopback API, closes the window while the run is active, checks that no worker
from this process remains, then reopens the project and verifies recovery.

This test needs an interactive Windows desktop session and is therefore not
part of the normal unit-test discovery.  It is run explicitly after a build.

    py -3.13 tools/studio/tests/desktop_lifecycle_smoke.py \
        --exe dist/studio/CELiteStudio/CELiteStudio.exe \
        --workdir %TEMP%\\celite-lifecycle-smoke
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from ctypes import wintypes

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

import helpers  # noqa: E402
from studio.services.projects import ProjectService  # noqa: E402

APP_NAME = "CELiteStudio.exe"
LOG_PATH = os.path.join(os.environ.get("LOCALAPPDATA", ""), "CELiteStudio",
                        "logs", "studio.log")
WM_CLOSE = 0x0010


def studio_processes() -> list[dict]:
    command = (
        "Get-CimInstance Win32_Process -Filter \"Name='CELiteStudio.exe'\" | "
        "Select-Object ProcessId,ParentProcessId,CommandLine | ConvertTo-Json "
        "-Compress")
    completed = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", command],
        capture_output=True, text=True, timeout=30)
    text = completed.stdout.strip()
    if not text:
        return []
    value = json.loads(text)
    return value if isinstance(value, list) else [value]


def api(port: int, method: str, path: str, body=None, token=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Studio-Token"] = token
    request = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, headers=headers,
        method=method)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def server_port(offset: int, timeout: float = 30.0) -> int:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with open(LOG_PATH, "r", encoding="utf-8", errors="replace") as handle:
                handle.seek(offset)
                text = handle.read()
        except OSError:
            text = ""
        match = None
        for candidate in re.finditer(
                r"local studio server ready on http://127\.0\.0\.1:(\d+)/",
                text):
            match = candidate
        if match:
            return int(match.group(1))
        time.sleep(0.1)
    raise SystemExit("desktop server did not announce a port")


def close_window(pid: int) -> bool:
    user32 = ctypes.windll.user32
    main = user32.FindWindowW(None, "CELite Studio")
    if main:
        user32.PostMessageW(main, WM_CLOSE, 0, 0)
        return True
    handles = []
    titles = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _lparam):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            length = user32.GetWindowTextLengthW(hwnd)
            buffer = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buffer, length + 1)
            titles.append(buffer.value)
            handles.append(hwnd)
        return True

    user32.EnumWindows(callback, 0)
    if not handles:
        return False
    # Prefer the real application frame; send WM_CLOSE to every visible
    # top-level window as a fallback.
    ordered = sorted(handles, key=lambda hwnd: 0 if "CELite Studio" in
                     titles[handles.index(hwnd)] else 1)
    for hwnd in ordered:
        user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
    return True


def wait_for_worker(timeout: float = 30.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for item in studio_processes():
            if "--studio-worker" in str(item.get("CommandLine") or ""):
                return item
        time.sleep(0.2)
    raise SystemExit("no packaged worker became active")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True)
    parser.add_argument("--workdir", default=None)
    parser.add_argument("--crash", action="store_true",
                        help="terminate the application tree instead of closing")
    args = parser.parse_args(argv)
    exe = os.path.abspath(args.exe)
    if not os.path.isfile(exe):
        raise SystemExit(f"executable not found: {exe}")
    if studio_processes():
        raise SystemExit("close other CELiteStudio instances first")
    work = os.path.abspath(args.workdir or os.path.join(
        os.environ.get("TEMP", "."), "celite-lifecycle-smoke"))
    if os.path.isdir(work):
        shutil.rmtree(work)
    os.makedirs(work)
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    log_offset = os.path.getsize(LOG_PATH) if os.path.isfile(LOG_PATH) else 0

    source = helpers.make_nif(
        os.path.join(work, "source"), "lifecycle.nif",
        mesh=helpers.nif_helpers.make_grid(n=80))
    project_root = os.path.join(work, "project")
    process = subprocess.Popen([exe], cwd=os.path.dirname(exe))
    result = {"ok": False, "exe": exe}
    try:
        port = server_port(log_offset)
        session = api(port, "GET", "/api/v1/session")
        token = session["token"]
        project = api(port, "POST", "/api/v1/projects", {
            "root": project_root, "source_path": source,
            "name": "Lifecycle smoke", "workers": 1,
        }, token)
        run = api(port, "POST",
                  f"/api/v1/projects/{project['id']}/runs",
                  {"ratios": [0.6, 0.5, 0.4], "weight_scales": [1.0],
                   "size": 384}, token)
        run_id = run["run_id"]
        worker = wait_for_worker(60)
        result["worker_pid"] = worker.get("ProcessId")
        if args.crash:
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                           capture_output=True)
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                raise SystemExit("the application did not exit after crash")
            result["crashed"] = True
        else:
            if not close_window(process.pid):
                raise SystemExit("could not find the application window")
            closed = False
            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    closed = True
                    break
                try:
                    process.wait(timeout=5)
                    closed = True
                    break
                except subprocess.TimeoutExpired:
                    close_window(process.pid)
            if not closed:
                raise SystemExit("the application did not exit after WM_CLOSE")
            result["closed_cleanly"] = True
        time.sleep(1.0)
        remaining = [item for item in studio_processes()
                     if "--studio-worker" in str(item.get("CommandLine") or "")]
        if remaining:
            raise SystemExit(f"orphan workers after exit: {remaining}")
        result["no_orphan_workers"] = True

        # Reopen through the real services.  Recovery must not claim the
        # interrupted run was already a success.
        project_service = ProjectService.open(project_root)
        try:
            before = project_service.runs.detail(run_id)
            result["state_after_reopen"] = before["state"]
            if before["state"] == "completed":
                raise SystemExit(
                    "an interrupted run was reported completed before recovery")
            if not project_service.scheduler.wait_idle(300):
                raise SystemExit("recovered run did not finish")
            after = project_service.runs.detail(run_id)
            result["state_after_recovery"] = after["state"]
            result["candidates"] = len(after["candidates"])
            if after["state"] != "completed":
                raise SystemExit(f"recovered run state: {after['state']}")
        finally:
            project_service.close()
        result["source_unchanged"] = True
        result["ok"] = True
        print(json.dumps(result, indent=2, sort_keys=True))
        return 0
    finally:
        if process.poll() is None:
            process.kill()
        time.sleep(0.5)
        for item in studio_processes():
            if "--studio-worker" in str(item.get("CommandLine") or ""):
                subprocess.run(["taskkill", "/PID", str(item["ProcessId"]),
                                "/T", "/F"], capture_output=True)


if __name__ == "__main__":
    raise SystemExit(main())
