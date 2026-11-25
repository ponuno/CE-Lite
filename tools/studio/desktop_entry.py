"""Entry point for the Windows desktop build and for development.

* ``CELiteStudio.exe --studio-worker ...`` runs one task attempt and never
  touches the GUI/server.
* without that flag it starts the desktop window and the loopback server.

PyInstaller analyses this file, so the worker branch must stay cheap: it is
checked before importing the window toolkit or FastAPI.
"""

from __future__ import annotations

import os
import sys


def _ensure_package_path() -> None:
    if getattr(sys, "frozen", False):
        return
    tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if tools not in sys.path:
        sys.path.insert(0, tools)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--studio-worker":
        _ensure_package_path()
        from studio.jobs.worker import main as worker_main
        return worker_main(args[1:])
    if args and args[0] == "--studio-cli":
        # Advanced/support mode: run the same CLI as the source checkout from
        # the frozen distribution.  It does not open a window.
        _ensure_package_path()
        from studio.cli import main as cli_main
        return cli_main(args[1:])
    _ensure_package_path()
    from studio.desktop import main as desktop_main
    return desktop_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
