#!/usr/bin/env python3
"""Entry point: ``py -3.13 tools/locopt/cli.py <command>``."""

from __future__ import annotations

import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from locopt.commands import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
