"""Launcher for the locopt local dashboard."""

from __future__ import annotations

import os
import socket
import threading
import webbrowser

from .server import create_app

DEFAULT_FIXTURE_DIR = os.path.join("build", "locopt-fixture")


def free_port(host: str = "127.0.0.1") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((host, 0))
        return int(sock.getsockname()[1])


def run(*, session: str | None = None, fixture: bool = False,
        host: str = "127.0.0.1", port: int = 0,
        open_browser: bool = False) -> int:
    if host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("error: the dashboard binds to localhost only")
    if not session:
        session = DEFAULT_FIXTURE_DIR
        fixture = True
    if fixture and not os.path.isfile(os.path.join(session, "state.json")):
        from ..fixture import build_session
        build_session(session)
    app = create_app(session, fixture=fixture)
    if port <= 0:
        port = free_port("127.0.0.1" if host == "localhost" else host)
    url = f"http://{host}:{port}/"
    print(f"locopt dashboard: {url}")
    print(f"session: {os.path.abspath(session)}")
    if open_browser:
        threading.Timer(0.9, lambda: webbrowser.open(url)).start()
    import uvicorn
    uvicorn.run(app, host=host, port=port, log_level="warning",
                access_log=False)
    return 0
