"""Child-process entry point for one studio task attempt.

Usage (the scheduler builds this)::

    python -B worker.py --kind build_candidates --payload payload.json \
        --result result.json --events events.ndjson --staging <dir> \
        --cancel <file>

The process is deliberately narrow: it reads only its payload, writes only
under ``--staging`` and never opens the canonical SQLite database.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.jobs.tasks import run_payload  # noqa: E402
from studio.util import write_json_atomic  # noqa: E402


def _ensure_streams() -> None:
    """A windowed EXE has no stdio; never fail while reporting an error."""
    try:
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        if sys.stderr is None:
            sys.stderr = open(os.devnull, "w", encoding="utf-8")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    _ensure_streams()
    parser = argparse.ArgumentParser()
    parser.add_argument("--kind", required=True)
    parser.add_argument("--payload", required=True)
    parser.add_argument("--result", required=True)
    parser.add_argument("--events")
    parser.add_argument("--staging", required=True)
    parser.add_argument("--cancel")
    args = parser.parse_args(argv)
    started = time.time()
    try:
        with open(args.payload, "r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception as exc:  # noqa: BLE001 - return a result, not a bare exit
        result = {
            "ok": False,
            "error": f"worker payload could not be read: {exc}",
            "traceback": traceback.format_exc(),
            "elapsed_s": round(time.time() - started, 3),
        }
        write_json_atomic(args.result, result)
        return 2
    result = run_payload(args.kind, payload, args.staging,
                         events_path=args.events, cancel_path=args.cancel)
    result["elapsed_s"] = round(time.time() - started, 3)
    write_json_atomic(args.result, result)
    if result.get("cancelled"):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
