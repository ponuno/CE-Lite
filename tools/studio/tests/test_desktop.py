"""Desktop shell contracts: worker dispatch, readiness and UI wiring."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.request
from importlib.util import find_spec

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.api.app import create_app  # noqa: E402
from studio.jobs.runner import worker_command  # noqa: E402
from studio.runtime import StudioRuntime  # noqa: E402


class WorkerCommandTests(unittest.TestCase):
    def test_source_command_uses_the_worker_script(self):
        command = worker_command(
            kind="analyze_asset", payload="p.json", result="r.json",
            events="e.ndjson", staging="stage", cancel="cancel",
            executable=r"C:\Python313\python.exe", frozen=False)
        self.assertEqual(command[0], r"C:\Python313\python.exe")
        self.assertEqual(command[1], "-B")
        self.assertTrue(command[2].endswith("worker.py"))
        self.assertNotIn("--studio-worker", command)
        self.assertEqual(command[-2:], ["--cancel", "cancel"])

    def test_frozen_command_reuses_the_packaged_executable(self):
        exe = r"C:\Program Files\CELite Studio\CELiteStudio.exe"
        command = worker_command(
            kind="build_candidates", payload="p.json", result="r.json",
            events="e.ndjson", staging="stage", cancel="cancel",
            executable=exe, frozen=True)
        self.assertEqual(command[:2], [exe, "--studio-worker"])
        self.assertNotIn("-B", command)
        self.assertNotIn("worker.py", command)

    def test_packaged_cli_mode_does_not_import_the_window(self):
        with tempfile.TemporaryDirectory() as temp:
            entry = os.path.join(_TOOLS, "studio", "desktop_entry.py")
            completed = subprocess.run(
                [sys.executable, "-B", entry, "--studio-cli",
                 "capabilities"],
                capture_output=True, text=True, timeout=120,
                cwd=temp)
            self.assertEqual(completed.returncode, 0, completed.stderr)
            value = json.loads(completed.stdout)
            self.assertEqual(value["ai"]["mode"], "bounded-agent")
            self.assertNotIn("webview", completed.stderr.lower())

    def test_dispatcher_recognises_worker_mode_before_the_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            payload = os.path.join(temp, "payload.json")
            result = os.path.join(temp, "result.json")
            events = os.path.join(temp, "events.ndjson")
            cancel = os.path.join(temp, "cancel")
            staging = os.path.join(temp, "staging")
            with open(payload, "w", encoding="utf-8") as handle:
                json.dump({"unused": True}, handle)
            entry = os.path.join(_TOOLS, "studio", "desktop_entry.py")
            command = [
                sys.executable, "-B", entry, "--studio-worker",
                "--kind", "not_a_task",
                "--payload", payload, "--result", result,
                "--events", events, "--staging", staging,
                "--cancel", cancel,
            ]
            environment = dict(os.environ)
            environment["PYTHONPATH"] = _TOOLS
            completed = subprocess.run(
                command, cwd=_TOOLS, env=environment, timeout=60,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self.assertEqual(completed.returncode, 0,
                             completed.stderr + completed.stdout)
            self.assertTrue(os.path.isfile(result), completed.stderr)
            with open(result, "r", encoding="utf-8") as handle:
                envelope = json.load(handle)
            self.assertFalse(envelope["ok"])
            self.assertIn("unknown worker task", envelope["error"])
            # No window/server modules should be needed in worker mode.
            self.assertNotIn("webview", completed.stderr.lower())

    def test_malformed_payload_returns_an_error_result(self):
        with tempfile.TemporaryDirectory() as temp:
            payload = os.path.join(temp, "payload.json")
            result = os.path.join(temp, "result.json")
            with open(payload, "w", encoding="utf-8") as handle:
                handle.write("{not json")
            entry = os.path.join(_TOOLS, "studio", "desktop_entry.py")
            command = [
                sys.executable, "-B", entry, "--studio-worker",
                "--kind", "analyze_asset", "--payload", payload,
                "--result", result, "--staging",
                os.path.join(temp, "staging"),
            ]
            completed = subprocess.run(
                command, cwd=_TOOLS, timeout=60, capture_output=True,
                text=True, env={**os.environ, "PYTHONPATH": _TOOLS})
            self.assertEqual(completed.returncode, 2, completed.stderr)
            with open(result, "r", encoding="utf-8") as handle:
                envelope = json.load(handle)
            self.assertFalse(envelope["ok"])
            self.assertIn("payload could not be read", envelope["error"])
            self.assertIn("JSONDecodeError", envelope["traceback"])


@unittest.skipUnless(find_spec("uvicorn") is not None,
                     "uvicorn is not installed")
class ServerReadinessTests(unittest.TestCase):
    def test_server_binds_an_ephemeral_loopback_port_and_stops(self):
        from studio.desktop import StudioServer
        runtime = StudioRuntime()
        try:
            app = create_app(runtime, allowed_hosts={"127.0.0.1"},
                             desktop={"enabled": True})
            server = StudioServer(app)
            server.start(timeout=30)
            self.assertIsNotNone(server.port)
            self.assertGreater(server.port, 0)
            self.assertTrue(server.url.startswith("http://127.0.0.1:"))
            with urllib.request.urlopen(
                    server.url + "api/v1/session", timeout=10) as response:
                payload = json.loads(response.read().decode("utf-8"))
            self.assertTrue(payload["token"])
            self.assertTrue(payload["desktop"]["enabled"])
            server.stop(timeout=10)
            self.assertTrue(server._thread is None or
                            not server._thread.is_alive())
        finally:
            runtime.close()


class DialogBridgeTests(unittest.TestCase):
    class _Window:
        def __init__(self, value):
            self.value = value
            self.calls = []

        def create_file_dialog(self, dialog_type, **kwargs):
            self.calls.append((dialog_type, kwargs))
            return self.value

    def test_cancel_returns_an_empty_path_without_an_error(self):
        from studio.desktop import DesktopBridge
        bridge = DesktopBridge(StudioRuntime())
        bridge._window_handle = self._Window(None)
        bridge._on_gui_thread = lambda function: function()
        self.assertEqual(bridge.pick_nif(), "")
        self.assertEqual(bridge.pick_project_folder(), "")

    def test_selected_path_is_absolutized(self):
        from studio.desktop import DesktopBridge
        with tempfile.TemporaryDirectory() as temp:
            bridge = DesktopBridge(StudioRuntime())
            bridge._window_handle = self._Window((temp,))
            bridge._on_gui_thread = lambda function: function()
            self.assertEqual(bridge.pick_project_folder(),
                             os.path.abspath(temp))


class ResourceCheckTests(unittest.TestCase):
    def test_missing_or_damaged_ui_resources_are_reported(self):
        from studio.desktop import missing_ui_resources
        with tempfile.TemporaryDirectory() as temp:
            self.assertIn("index.html", missing_ui_resources(temp))
            os.makedirs(os.path.join(temp, "static"))
            for relative in ("index.html", "static/app.js",
                             "static/style.css", "static/studio.css"):
                with open(os.path.join(temp, relative), "w",
                          encoding="utf-8") as handle:
                    handle.write("x")
            self.assertEqual(missing_ui_resources(temp), [])


class WebView2ErrorTests(unittest.TestCase):
    def test_missing_runtime_shows_a_short_message_and_log_path(self):
        from unittest import mock
        from studio import desktop
        with mock.patch.object(desktop, "windows_supported", return_value=True), \
                mock.patch.object(desktop, "webview2_available",
                                  return_value=False), \
                mock.patch.object(desktop, "show_error") as shown:
            code = desktop.main([])
        self.assertEqual(code, 1)
        shown.assert_called_once()
        title, message = shown.call_args.args
        self.assertEqual(title, desktop.APP_TITLE)
        self.assertIn("WebView2", message)
        self.assertIn("developer.microsoft.com", message)
        self.assertIn("studio.log", message)


class DesktopUiWiringTests(unittest.TestCase):
    def test_preview_size_is_read_from_the_input(self):
        path = os.path.join(_TOOLS, "studio", "ui", "static", "app.js")
        with open(path, "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertNotIn("size: 384", source)
        self.assertIn("requestedSize", source)
        self.assertIn("Math.max(128, Math.min(1024", source)

    def test_ui_can_open_a_project_and_an_export_folder(self):
        path = os.path.join(_TOOLS, "studio", "ui", "static", "app.js")
        with open(path, "r", encoding="utf-8") as handle:
            source = handle.read()
        self.assertIn("/api/v1/projects/open", source)
        self.assertIn("open-folder", source)
        self.assertIn("pick_project_folder", source)
        self.assertIn("pick_nif", source)


if __name__ == "__main__":
    unittest.main()
