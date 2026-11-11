#!/usr/bin/env python3
"""Entry point: ``py -3.13 tools/author/ce_author.py <command>``."""

from __future__ import annotations

import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _TOOLS)

from author.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
