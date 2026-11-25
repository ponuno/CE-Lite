"""Opt-in live provider smoke test.

This is not part of unit discovery and never runs in CI.  It uses the key stored
for one saved connection, sends a minimal text prompt (no project assets) and
prints the normalized response/usage.  Run it only with the account owner's
permission and an explicit output-token cap.

    py -3.13 tools/studio/tests/live_provider_smoke.py ^
        --root D:\\celite\\my-project --connection conn_... ^
        --consent --max-output-tokens 64
"""

from __future__ import annotations

import argparse
import json
import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.providers.base import AgentMessage  # noqa: E402
from studio.providers.registry import create  # noqa: E402
from studio.services.projects import ProjectService  # noqa: E402
from studio.util import redact_secret  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--connection", required=True)
    parser.add_argument("--prompt", default="Reply with the single word: ok")
    parser.add_argument("--max-output-tokens", type=int, default=64)
    parser.add_argument("--consent", action="store_true",
                        help="required: confirms a real paid request")
    args = parser.parse_args(argv)
    if not args.consent:
        print("refusing a live request without --consent", file=sys.stderr)
        return 2
    if not 1 <= args.max_output_tokens <= 512:
        print("--max-output-tokens must be between 1 and 512", file=sys.stderr)
        return 2
    project = ProjectService.open(args.root)
    try:
        profile = project.connections.profile(args.connection)
        key = project.secrets.get(args.connection)
        if profile.auth_kind == "api_key" and not key:
            print("no key is configured for this connection", file=sys.stderr)
            return 2
        adapter = create(profile)
        response = adapter.generate(
            [AgentMessage(role="user", text=args.prompt)], [],
            max_output_tokens=args.max_output_tokens,
            model=profile.model, api_key=key)
        value = {
            "provider": profile.provider,
            "protocol": profile.protocol,
            "model": profile.model,
            "capabilities": profile.capabilities.to_dict(),
            "text": redact_secret(response.text, key)[:1000],
            "usage": response.usage,
            "request_id": response.request_id,
            "finish_reason": response.finish_reason,
            "note": "live smoke only; no project assets were sent",
        }
        print(json.dumps(value, indent=2, ensure_ascii=False))
        return 0
    finally:
        project.close()


if __name__ == "__main__":
    raise SystemExit(main())
