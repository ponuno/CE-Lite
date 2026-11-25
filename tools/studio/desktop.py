"""Windows desktop shell for CELite Studio.

The window is a thin pywebview/WebView2 host around the existing loopback
FastAPI application.  It does not replace the services, scheduler or UI.  The
server binds to an OS-assigned loopback port; the page is loaded only after
uvicorn reports that startup completed.  Closing the window stops the server
and the project scheduler before the process exits.
"""

from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import sys
import threading
import time
import webbrowser
from urllib.parse import urlsplit

from .api.app import UI_DIR, create_app
from .paths import (app_data_dir, default_project_root, log_path, logs_dir,
                    recent_projects, remember_project, stdio_log_path)
from .runtime import StudioRuntime
from .util import export_directory, open_directory

APP_TITLE = "CELite Studio"
WINDOW_WIDTH = 1280
WINDOW_HEIGHT = 860
WINDOW_MIN_SIZE = (980, 680)
WEBVIEW2_DOWNLOAD_URL = (
    "https://developer.microsoft.com/microsoft-edge/webview2/")
MIN_WINDOWS_BUILD = 17763  # Windows 10 version 1809
SERVER_READY_TIMEOUT = 30.0
SERVER_STOP_TIMEOUT = 10.0

logger = logging.getLogger("studio.desktop")


class DesktopError(RuntimeError):
    """A startup/runtime error that should be shown to the user."""


def _ensure_stdio() -> None:
    """Windowed executables have no stdio; keep logging from crashing."""
    try:
        if sys.stdout is None:
            sys.stdout = open(stdio_log_path(), "a", encoding="utf-8",
                              buffering=1)
        if sys.stderr is None:
            sys.stderr = open(stdio_log_path(), "a", encoding="utf-8",
                              buffering=1)
    except OSError:
        # Last resort: a stream that accepts writes and discards them.  File
        # logging below still records real errors.
        import io
        if sys.stdout is None:
            sys.stdout = io.StringIO()
        if sys.stderr is None:
            sys.stderr = io.StringIO()


def configure_logging(debug: bool = False) -> None:
    os.makedirs(logs_dir(), exist_ok=True)
    root = logging.getLogger()
    if not any(isinstance(handler, logging.handlers.RotatingFileHandler)
               for handler in root.handlers):
        handler = logging.handlers.RotatingFileHandler(
            log_path(), maxBytes=2 * 1024 * 1024, backupCount=3,
            encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s: %(message)s"))
        root.addHandler(handler)
    root.setLevel(logging.DEBUG if debug else logging.INFO)
    logging.captureWarnings(True)


def windows_supported() -> bool:
    if os.name != "nt":
        return False
    try:
        return sys.getwindowsversion().build >= MIN_WINDOWS_BUILD
    except AttributeError:
        return False


def webview2_available() -> bool:
    """Check the installed Evergreen WebView2 runtime without starting UI."""
    if os.name != "nt":
        return False
    try:
        import winreg
    except ImportError:
        return False
    keys = (
        (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\EdgeUpdate\Clients"),
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\EdgeUpdate\Clients"),
        (winreg.HKEY_LOCAL_MACHINE,
         r"SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients"),
    )
    runtime_ids = (
        "{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}",  # Evergreen runtime
        "{2CD8A007-E189-409D-A2C8-9AF4EF3C72AA}",  # Beta
        "{0D50BFEC-CD6A-4F9A-964C-C7416E3ACB10}",  # Developer
        "{65C35B14-6C1D-4122-AC46-7148CC9D6497}",  # Canary
    )
    for hive, base in keys:
        for runtime_id in runtime_ids:
            try:
                with winreg.OpenKey(hive, base + "\\" + runtime_id) as key:
                    version, _kind = winreg.QueryValueEx(key, "pv")
            except OSError:
                continue
            if str(version).strip() not in ("", "0"):
                return True
    # A fixed/embedded runtime may be configured by the user; pywebview will
    # use it if WEBVIEW2_RUNTIME_PATH points at an existing directory.
    try:
        import webview
        configured = webview.settings.get("WEBVIEW2_RUNTIME_PATH")
        return bool(configured and os.path.isdir(configured))
    except Exception:  # noqa: BLE001
        return False


def show_error(title: str, message: str) -> None:
    logger.error("%s: %s", title, message)
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(
                None, message, title, 0x00000010)  # MB_ICONERROR
            return
        except Exception:  # noqa: BLE001
            pass
    try:
        print(f"{title}: {message}", file=sys.stderr)
    except Exception:  # noqa: BLE001
        pass


class StudioServer:
    """Run uvicorn on a pre-bound loopback socket with an OS-assigned port."""

    def __init__(self, app, host: str = "127.0.0.1"):
        self.app = app
        self.host = host
        self.port: int | None = None
        self._server = None
        self._thread: threading.Thread | None = None
        self._error: BaseException | None = None

    @property
    def url(self) -> str:
        if self.port is None:
            raise DesktopError("the local server has no port yet")
        return f"http://{self.host}:{self.port}/"

    @property
    def origin(self) -> str:
        return f"http://{self.host}:{self.port}"

    def start(self, timeout: float = SERVER_READY_TIMEOUT) -> "StudioServer":
        import uvicorn

        config = uvicorn.Config(
            self.app, host=self.host, port=0, log_config=None,
            access_log=False, server_header=False, date_header=False,
            lifespan="on")
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(
            target=self._run, name="studio-http", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._server.started:
                sockets = self._server.servers[0].sockets
                if not sockets:
                    raise DesktopError("the local server did not bind a socket")
                self.port = int(sockets[0].getsockname()[1])
                logger.info("local studio server ready on %s", self.url)
                return self
            if not self._thread.is_alive():
                detail = f": {self._error}" if self._error else ""
                raise DesktopError(
                    f"the local server stopped during startup{detail}")
            time.sleep(0.05)
        self.stop()
        raise DesktopError(
            f"the local server did not become ready within {timeout:.0f}s")

    def _run(self) -> None:
        try:
            self._server.run()
        except BaseException as exc:  # noqa: BLE001 - reported to the caller
            self._error = exc
            logger.exception("local studio server failed")

    def stop(self, timeout: float = SERVER_STOP_TIMEOUT) -> None:
        server = self._server
        if server is None:
            return
        server.should_exit = True
        thread = self._thread
        if thread is not None:
            thread.join(timeout)
            if thread.is_alive():
                server.force_exit = True
                thread.join(min(5.0, timeout))
        if thread is not None and thread.is_alive():
            logger.error("the local studio server did not stop in time")
        else:
            logger.info("local studio server stopped")


class DesktopBridge:
    """Narrow native methods exposed to the trusted local page.

    There is deliberately no generic "run", "read file" or "open path" method.
    Dialogs return a path chosen by the user; the only folder-opening method
    accepts an export id owned by an open project.
    """

    def __init__(self, runtime: StudioRuntime):
        # Keep runtime state private: pywebview treats public attributes as
        # part of the JS API and would otherwise try to serialise the .NET
        # window object recursively.
        self._runtime = runtime
        self._window_handle = None
        self._last_directory = os.path.expanduser("~")

    # -- dialog plumbing -------------------------------------------------
    def _window(self):
        if self._window_handle is not None:
            return self._window_handle
        try:
            import webview
            return webview.windows[0] if webview.windows else None
        except Exception:  # noqa: BLE001
            return None

    def _on_gui_thread(self, function):
        """Run a WinForms dialog on the GUI thread when possible."""
        if os.name != "nt":
            return function()
        window = self._window()
        native = getattr(window, "native", None) if window else None
        if native is None:
            return function()
        result: dict = {}
        done = threading.Event()

        def invoke() -> None:
            try:
                result["value"] = function()
            except BaseException as exc:  # noqa: BLE001
                result["error"] = exc
            finally:
                done.set()

        try:
            from System import Action
            native.Invoke(Action(invoke))
            done.wait(120)
        except Exception:  # noqa: BLE001 - fall back to a direct native call
            return function()
        if "error" in result:
            raise result["error"]
        return result.get("value")

    def _pick(self, dialog_type, file_types=()) -> str:
        window = self._window()
        if window is None:
            return ""
        try:
            def choose():
                return window.create_file_dialog(
                    dialog_type, directory=self._last_directory,
                    allow_multiple=False, file_types=file_types)

            selected = self._on_gui_thread(choose)
        except Exception:  # noqa: BLE001
            logger.exception("native file dialog failed")
            return ""
        if not selected:
            return ""
        value = selected[0] if isinstance(selected, (list, tuple)) else selected
        path = os.path.abspath(str(value))
        self._last_directory = (path if os.path.isdir(path)
                                else os.path.dirname(path))
        return path

    # -- methods exposed to JavaScript -----------------------------------
    def pick_nif(self) -> str:
        import webview
        return self._pick(webview.FileDialog.OPEN,
                          ("NIF model (*.nif)", "All files (*.*)"))

    def pick_project_folder(self) -> str:
        import webview
        return self._pick(webview.FileDialog.FOLDER)

    def pick_data_folder(self) -> str:
        import webview
        return self._pick(webview.FileDialog.FOLDER)

    def pick_mod_folder(self) -> str:
        import webview
        return self._pick(webview.FileDialog.FOLDER)

    def pick_mo2_profile(self) -> str:
        import webview
        return self._pick(webview.FileDialog.FOLDER)

    def open_export_folder(self, export_id: str) -> dict:
        project, export = self._runtime.export(str(export_id))
        path = export_directory(project.root, export["path"])
        open_directory(path)
        return {"opened": True, "export_id": export["id"]}

    def open_log_folder(self) -> dict:
        os.makedirs(logs_dir(), exist_ok=True)
        open_directory(logs_dir())
        return {"opened": True}

    def open_external(self, url: str) -> bool:
        parsed = urlsplit(str(url or ""))
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            return False
        if parsed.username or parsed.password:
            return False
        webbrowser.open(parsed.geturl(), new=2)
        return True


_NAVIGATION_GUARD = r"""
(function () {
  if (window.__celiteNavigationGuard) return;
  window.__celiteNavigationGuard = true;
  document.addEventListener('click', function (event) {
    var link = event.target && event.target.closest
      ? event.target.closest('a[href]') : null;
    if (!link) return;
    var href = link.href || '';
    if (!href || href.charAt(0) === '#') return;
    if (href.indexOf(location.origin + '/') === 0) return;
    event.preventDefault();
    if (window.pywebview && window.pywebview.api &&
        window.pywebview.api.open_external) {
      window.pywebview.api.open_external(href);
    }
  }, true);
})();
"""


def _install_navigation_guard(window, origin: str) -> None:
    try:
        current = window.get_current_url() or ""
        if current and not current.startswith(origin + "/"):
            logger.warning("blocking navigation away from the local studio")
            window.load_url(origin + "/")
            return
        window.run_js(_NAVIGATION_GUARD)
    except Exception:  # noqa: BLE001 - the page must still work
        logger.exception("could not install the navigation guard")


def missing_ui_resources(ui_dir: str | None = None) -> list[str]:
    base = os.path.abspath(ui_dir or UI_DIR)
    required = (
        "index.html",
        os.path.join("static", "app.js"),
        os.path.join("static", "style.css"),
        os.path.join("static", "studio.css"),
    )
    return [relative for relative in required
            if not os.path.isfile(os.path.join(base, relative))]


def _desktop_info() -> dict:
    return {
        "enabled": True,
        "app_data_dir": app_data_dir(),
        "log_path": log_path(),
        "default_project_root": default_project_root(),
        "recent_projects": recent_projects(),
        "native_dialogs": True,
        "min_windows": "Windows 10 version 1809 (build 17763) x64",
        "webview2": "installed",
        "external_links": "system browser",
    }


def run(*, project_root: str | None = None, debug: bool = False) -> int:
    _ensure_stdio()
    configure_logging(debug)
    if not windows_supported():
        raise DesktopError(
            "CELite Studio requires Windows 10 version 1809 (build 17763) or "
            "newer, 64-bit.")
    try:
        import webview
    except Exception as exc:  # noqa: BLE001
        raise DesktopError(
            "The desktop window component could not be loaded. "
            f"{type(exc).__name__}: {exc}") from exc
    if not webview2_available():
        raise DesktopError(
            "Microsoft Edge WebView2 Runtime is required but was not found. "
            "Install the official Evergreen Runtime from "
            f"{WEBVIEW2_DOWNLOAD_URL} and start CELite Studio again. "
            "Offline machines can use the offline Evergreen installer "
            "provided by Microsoft.")
    missing = missing_ui_resources()
    if missing:
        raise DesktopError(
            "The application resources are incomplete or damaged. Missing: "
            + ", ".join(missing) + ". Reinstall CELite Studio from a trusted "
            "archive.")

    webview.settings["ALLOW_DOWNLOADS"] = False
    webview.settings["ALLOW_FILE_URLS"] = False
    webview.settings["IGNORE_SSL_ERRORS"] = False
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"] = True

    runtime = StudioRuntime()
    if project_root:
        try:
            runtime.open(project_root)
            remember_project(project_root)
        except Exception as exc:  # noqa: BLE001 - the window can still start
            logger.warning("could not open the requested project: %s", exc)
    info = _desktop_info()
    app = create_app(
        runtime, allowed_hosts={"127.0.0.1", "localhost", "::1"},
        desktop=info, on_project_open=remember_project)
    server = StudioServer(app)
    window = None
    try:
        server.start()
        bridge = DesktopBridge(runtime)
        window = webview.create_window(
            APP_TITLE, server.url, js_api=bridge,
            width=WINDOW_WIDTH, height=WINDOW_HEIGHT,
            min_size=WINDOW_MIN_SIZE, background_color="#101418",
            text_select=True)
        bridge._window_handle = window
        origin = server.origin

        def on_loaded() -> None:
            _install_navigation_guard(window, origin)

        window.events.loaded += on_loaded
        logger.info("starting desktop window")
        webview_storage = os.path.join(app_data_dir(), "webview")
        os.makedirs(webview_storage, exist_ok=True)
        webview.start(debug=debug, private_mode=True,
                      storage_path=webview_storage)
        return 0
    finally:
        server.stop()
        try:
            runtime.close()
        except Exception:  # noqa: BLE001 - keep the failure in the log
            logger.exception("project shutdown did not complete cleanly")
        logger.info("desktop shutdown complete")


def main(argv: list[str] | None = None) -> int:
    _ensure_stdio()
    parser = argparse.ArgumentParser(
        prog="CELiteStudio",
        description="CELite Studio desktop application")
    parser.add_argument("--project", default=None,
                        help="open an existing studio project at startup")
    parser.add_argument("--debug", action="store_true",
                        help="enable WebView debugging and verbose logs")
    args = parser.parse_args(argv)
    configure_logging(args.debug)
    try:
        return run(project_root=args.project, debug=args.debug)
    except KeyboardInterrupt:
        return 130
    except Exception as exc:  # noqa: BLE001 - windowed app has no console
        logger.exception("CELite Studio failed to start")
        message = (f"{type(exc).__name__}: {exc}\n\n"
                   f"Log: {log_path()}")
        show_error(APP_TITLE, message)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
