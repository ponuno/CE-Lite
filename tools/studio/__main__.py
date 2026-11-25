"""``py -3.13 -m tools.studio`` / ``py -3.13 -m studio``.

The internal ``--studio-worker`` mode is recognised before the normal CLI so a
packaged ``CELiteStudio.exe`` can re-use itself as a task worker.
"""

from __future__ import annotations

import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if args and args[0] == "--studio-worker":
        from studio.jobs.worker import main as worker_main
        return worker_main(args[1:])
    from studio.cli import main as cli_main
    return cli_main(args)


if __name__ == "__main__":
    raise SystemExit(main())
