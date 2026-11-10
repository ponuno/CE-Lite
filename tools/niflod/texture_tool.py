#!/usr/bin/env python3
"""Entry point: ``py -3.13 tools/niflod/texture_tool.py <command>``."""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from niflod.texture.cli import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
