#!/usr/bin/env python3
"""Entry point: ``py -3.13 tools/niflod/asset_tool_entry.py <command>``."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from niflod.asset_tool import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
