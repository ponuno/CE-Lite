#!/usr/bin/env python3
"""Entry point: ``py -3.13 tools/locopt/gui.py --fixture``."""

from __future__ import annotations

import argparse
import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from locopt.gui.main import run  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="locopt-gui",
        description="Local dashboard for the CELite location optimizer.")
    parser.add_argument("--session", default=None,
                        help="session directory (state.json)")
    parser.add_argument("--fixture", action="store_true",
                        help="build and open the synthetic Goodsprings session")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--open", action="store_true",
                        help="open the dashboard in the default browser")
    args = parser.parse_args(argv)
    return run(session=args.session, fixture=args.fixture, host=args.host,
               port=args.port, open_browser=args.open)


if __name__ == "__main__":
    raise SystemExit(main())
