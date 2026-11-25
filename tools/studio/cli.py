"""Command line interface.  Calls the same services as the HTTP API."""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
import threading
import webbrowser

from .capabilities import capabilities
from .errors import StudioError
from .services.projects import ProjectService
from .services.secrets import SecretStore


def _print(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def _project(root: str) -> ProjectService:
    return ProjectService.open(root)


def cmd_init(args) -> int:
    sources = None
    source_path = args.source
    if args.kind == "asset_pack":
        sources = {
            "data": args.data or args.source,
            "mods": list(args.mod or []),
            "mo2": args.mo2,
            "include_bsa": args.include_bsa,
        }
        source_path = None
    elif not source_path:
        raise StudioError("--source is required for a single-asset project")
    project = ProjectService.create(
        args.root, name=args.name or "", source_path=source_path,
        kind=args.kind, profile=args.profile,
        policy={"name": args.policy}, target=args.target,
        workers=args.workers, sources=sources)
    try:
        _print(project.info())
    finally:
        project.close()
    return 0


def cmd_scan(args) -> int:
    project = _project(args.root)
    try:
        _print(project.scan())
    finally:
        project.close()
    return 0


def cmd_run(args) -> int:
    if not args.wait:
        raise StudioError(
            "CLI tasks are synchronous; use `studio serve` for background runs")
    project = _project(args.root)
    try:
        ratios = _floats(args.ratios)
        scales = _floats(args.scales)
        run = project.runs.create(
            ratios=ratios, weight_scales=scales,
            profile=args.profile, idempotency_key=args.key,
            limit=args.limit, assets=args.asset or None,
            ai=_cli_ai(args) if args.ai else None)
        if args.wait:
            if not project.scheduler.wait_idle(args.timeout):
                raise StudioError("run did not finish before the timeout")
            run = project.runs.detail(run["id"])
        _print(run)
        return 0 if not args.wait or run["state"] == "completed" else 1
    finally:
        project.close()


def cmd_status(args) -> int:
    project = _project(args.root)
    try:
        if args.run:
            _print(project.runs.detail(args.run))
        else:
            _print({"project": project.info(),
                    "runs": project.runs.list(limit=args.limit),
                    "exports": project.builds.list(limit=args.limit)})
        return 0
    finally:
        project.close()


def cmd_candidates(args) -> int:
    project = _project(args.root)
    try:
        _print({"candidates": project.candidates.list(run_id=args.run)})
        return 0
    finally:
        project.close()


def cmd_decide(args) -> int:
    project = _project(args.root)
    try:
        _print(project.candidates.decide(
            args.candidate, args.action, actor=args.actor, note=args.note))
        return 0
    finally:
        project.close()


def cmd_export(args) -> int:
    if not args.wait:
        raise StudioError(
            "CLI tasks are synchronous; use `studio serve` for background runs")
    project = _project(args.root)
    try:
        export = project.builds.export(args.candidate,
                                       idempotency_key=args.key)
        if args.wait:
            if not project.scheduler.wait_idle(args.timeout):
                raise StudioError("export did not finish before the timeout")
            export = project.builds.get(export["id"])
        _print(export)
        return 0 if not args.wait or export["state"] == "ready" else 1
    finally:
        project.close()


def cmd_export_pack(args) -> int:
    if not args.wait:
        raise StudioError(
            "CLI tasks are synchronous; use `studio serve` for background runs")
    project = _project(args.root)
    try:
        export = project.builds.export_pack(args.run,
                                            idempotency_key=args.key)
        if args.wait:
            if not project.scheduler.wait_idle(args.timeout):
                raise StudioError("pack export did not finish before the timeout")
            export = project.builds.get(export["id"])
        _print(export)
        return 0 if export["state"] == "ready" else 1
    finally:
        project.close()


def cmd_verify(args) -> int:
    if not args.wait:
        raise StudioError(
            "CLI tasks are synchronous; use `studio serve` for background runs")
    project = _project(args.root)
    try:
        project.builds.verify(args.export)
        if args.wait:
            if not project.scheduler.wait_idle(args.timeout):
                raise StudioError("verification did not finish before the timeout")
        export = project.builds.get(args.export)
        _print(export)
        verify = export.get("verify") or {}
        return 0 if (not args.wait or verify.get("status") == "passed") else 1
    finally:
        project.close()


def cmd_exports(args) -> int:
    project = _project(args.root)
    try:
        _print({"exports": project.builds.list(limit=args.limit)})
        return 0
    finally:
        project.close()


def cmd_capabilities(_args) -> int:
    _print(capabilities())
    return 0


def cmd_provider(args) -> int:
    project = _project(args.root)
    try:
        if args.action == "status":
            _print(project.info()["provider"])
            return 0
        if args.action == "set":
            provider = "openai"
            model = args.model
            if not model:
                raise StudioError("--model is required")
            key = sys.stdin.readline().strip() if args.key_stdin else \
                getpass.getpass("OpenAI API key (input hidden): ").strip()
            if not key:
                raise StudioError("no API key was entered")
            project.secrets.set(provider, key, persist=args.persist)
            project.update_settings(provider={"id": provider, "model": model})
            _print({"provider": provider, "model": model,
                    "configured": True, "persisted": args.persist,
                    "note": "the key is never printed"})
            return 0
        if args.action == "test":
            provider = (project.settings.get("provider") or {}).get("id")
            model = (project.settings.get("provider") or {}).get("model")
            if provider in (None, "none", "null"):
                raise StudioError("no provider is configured")
            _print(project.agents.test_credentials(provider, model or ""))
            return 0
        if args.action == "delete":
            _print(project.secrets.delete("openai"))
            return 0
        raise StudioError(f"unknown provider action {args.action!r}")
    finally:
        project.close()


def cmd_connection(args) -> int:
    project = _project(args.root)
    try:
        if args.action == "list":
            _print({"connections": project.connections.list()})
            return 0
        if args.action == "add":
            if not args.model:
                raise StudioError("--model is required")
            capabilities = {
                "images": bool(args.images),
                "tool_calls": bool(args.tools),
                "source": "user-declared",
            }
            connection = project.connections.create(
                provider=args.provider, model=args.model,
                base_url=args.base_url, auth_kind=args.auth,
                capabilities=capabilities, label=args.label or "",
                allow_http_local=args.allow_http_local)
            key = None
            if args.key_stdin:
                key = sys.stdin.readline().strip()
            elif args.prompt_key:
                key = getpass.getpass("API key (input hidden): ").strip()
            if key:
                project.connections.set_credential(
                    connection["id"], key, persist=args.persist)
            _print(project.connections.get(connection["id"]))
            return 0
        if args.action == "key":
            if not args.connection:
                raise StudioError("a connection id is required")
            key = sys.stdin.readline().strip() if args.key_stdin else \
                getpass.getpass("API key (input hidden): ").strip()
            if not key:
                raise StudioError("no API key was entered")
            _print(project.connections.set_credential(
                args.connection, key, persist=args.persist))
            return 0
        if args.action == "test":
            if not args.connection:
                raise StudioError("a connection id is required")
            _print(project.connections.test(args.connection))
            return 0
        if args.action == "delete":
            if not args.connection:
                raise StudioError("a connection id is required")
            _print(project.connections.delete(args.connection))
            return 0
        raise StudioError(f"unknown connection action {args.action!r}")
    finally:
        project.close()


def cmd_agent(args) -> int:
    project = _project(args.root)
    try:
        if args.action == "pack":
            run = project.agent_loop.create_pack_run({
                "goal": args.goal,
                "consent": True,
                "images_consent": bool(args.images_consent),
                "json_actions_consent": bool(args.json_consent),
                "connection_id": args.connection,
                "provider": args.provider,
                "model": args.model,
                "base_url": args.base_url,
                "assets": args.asset or None,
                "limit": args.asset_limit,
                "budget": {
                    "max_steps": args.steps,
                    "max_tool_calls": args.tool_calls,
                    "max_candidates": args.candidates,
                    "max_images": args.images,
                    "max_requests": args.requests,
                    "max_tokens": args.tokens,
                    "max_output_tokens": args.output_tokens,
                    "max_wall_seconds": args.timeout,
                },
            })
            if not project.scheduler.wait_idle(args.timeout + 30):
                raise StudioError("the batch agent did not finish before the "
                                  "timeout")
            detail = project.agent_loop.detail(run["id"])
            _print(detail)
            return 0 if detail["state"] in ("waiting_user", "completed") else 1
        if args.action == "run":
            run = project.agent_loop.create_run({
                "goal": args.goal,
                "consent": True,
                "images_consent": bool(args.images_consent),
                "json_actions_consent": bool(args.json_consent),
                "connection_id": args.connection,
                "provider": args.provider,
                "model": args.model,
                "base_url": args.base_url,
                "budget": {
                    "max_steps": args.steps,
                    "max_tool_calls": args.tool_calls,
                    "max_candidates": args.candidates,
                    "max_images": args.images,
                    "max_requests": args.requests,
                    "max_tokens": args.tokens,
                    "max_output_tokens": args.output_tokens,
                    "max_wall_seconds": args.timeout,
                },
            })
            if not project.scheduler.wait_idle(args.timeout + 30):
                raise StudioError("the agent did not finish before the timeout")
            detail = project.agent_loop.detail(run["id"])
            _print(detail)
            return 0 if detail["state"] in ("waiting_user", "completed") else 1
        if args.action == "status":
            _print(project.agent_loop.detail(args.agent))
            return 0
        if args.action == "events":
            _print(project.agent_loop.events(args.agent, after=args.after,
                                             limit=args.limit))
            return 0
        if args.action in ("pause", "resume", "cancel"):
            _print(getattr(project.agent_loop, args.action)(args.agent))
            return 0
        raise StudioError(f"unknown agent action {args.action!r}")
    finally:
        project.close()


def _cli_ai(args) -> dict:
    if not args.ai_consent:
        raise StudioError("--ai requires --ai-consent")
    return {"enabled": True, "consent": True, "provider": "openai"}


def cmd_serve(args) -> int:
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        raise StudioError("the studio only binds to loopback addresses")
    from .api.app import create_app
    from .runtime import StudioRuntime
    runtime = StudioRuntime()
    if args.root:
        runtime.open(args.root)
    try:
        import uvicorn
    except ImportError as exc:  # noqa: BLE001
        raise StudioError(
            "uvicorn is required for the local UI: pip install uvicorn") from exc
    app = create_app(runtime, allowed_hosts={args.host})
    url = f"http://{args.host}:{args.port}/"
    if not args.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    print(f"CELite Studio: {url}  (loopback only)")
    try:
        uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    finally:
        runtime.close()
    return 0


def cmd_events(args) -> int:
    project = _project(args.root)
    try:
        _print(project.runs.events(args.run, after=args.after,
                                   limit=args.limit))
        return 0
    finally:
        project.close()


def _floats(value):
    if not value:
        return None
    return [float(part) for part in str(value).split(",") if part.strip()]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="studio", description="CELite Studio application layer")
    sub = parser.add_subparsers(dest="command", required=True)

    init = sub.add_parser("init", help="create a project")
    init.add_argument("root")
    init.add_argument("--source", default=None)
    init.add_argument("--data", default=None)
    init.add_argument("--mod", action="append", default=[])
    init.add_argument("--mo2", default=None)
    init.add_argument("--include-bsa", action="store_true")
    init.add_argument("--name", default="")
    init.add_argument("--kind", default="single_asset",
                      choices=("single_asset", "asset_pack"))
    init.add_argument("--profile", default="static_prop")
    init.add_argument("--policy", default="safe", choices=("safe", "auto-safe"))
    init.add_argument("--target", default="new3ds")
    init.add_argument("--workers", type=int, default=1)
    init.set_defaults(func=cmd_init)

    scan = sub.add_parser("scan", help="inspect the current source")
    scan.add_argument("root")
    scan.set_defaults(func=cmd_scan)

    run = sub.add_parser("run", help="analyse and build candidates")
    run.add_argument("root")
    run.add_argument("--ratios", default="0.6,0.5,0.4")
    run.add_argument("--scales", default="1.0")
    run.add_argument("--profile", default="static_prop")
    run.add_argument("--key", default=None)
    run.add_argument("--wait", dest="wait", action="store_true", default=True,
                     help="wait for completion (default)")
    run.add_argument("--no-wait", dest="wait", action="store_false",
                     help="rejected by the CLI; use `serve` instead")
    run.add_argument("--ai", action="store_true",
                     help="request an advisory from the configured provider")
    run.add_argument("--ai-consent", action="store_true",
                     help="consent to sending numeric evidence to the provider")
    run.add_argument("--limit", type=int, default=8,
                     help="asset-pack batch limit (1-32)")
    run.add_argument("--asset", action="append", default=[],
                     help="explicit winning virtual path (repeatable)")
    run.add_argument("--timeout", type=float, default=600.0)
    run.set_defaults(func=cmd_run)

    status = sub.add_parser("status", help="show project/run state")
    status.add_argument("root")
    status.add_argument("--run", default=None)
    status.add_argument("--limit", type=int, default=20)
    status.set_defaults(func=cmd_status)

    candidates = sub.add_parser("candidates", help="list candidates")
    candidates.add_argument("root")
    candidates.add_argument("--run", required=True)
    candidates.set_defaults(func=cmd_candidates)

    decide = sub.add_parser("decide", help="approve/reject/preserve a candidate")
    decide.add_argument("root")
    decide.add_argument("candidate")
    decide.add_argument("action", choices=("approve", "reject", "preserve"))
    decide.add_argument("--actor", default="local-user")
    decide.add_argument("--note", default="")
    decide.set_defaults(func=cmd_decide)

    export = sub.add_parser("export", help="export an approved candidate")
    export.add_argument("root")
    export.add_argument("candidate")
    export.add_argument("--key", default=None)
    export.add_argument("--wait", dest="wait", action="store_true",
                        default=True, help="wait for completion (default)")
    export.add_argument("--no-wait", dest="wait", action="store_false",
                        help="rejected by the CLI; use `serve` instead")
    export.add_argument("--timeout", type=float, default=600.0)
    export.set_defaults(func=cmd_export)

    verify = sub.add_parser("verify", help="verify an export tree")
    verify.add_argument("root")
    verify.add_argument("export")
    verify.add_argument("--wait", dest="wait", action="store_true",
                        default=True, help="wait for completion (default)")
    verify.add_argument("--no-wait", dest="wait", action="store_false",
                        help="rejected by the CLI; use `serve` instead")
    verify.add_argument("--timeout", type=float, default=300.0)
    verify.set_defaults(func=cmd_verify)

    export_pack = sub.add_parser("export-pack",
                                 help="export approved asset-pack candidates")
    export_pack.add_argument("root")
    export_pack.add_argument("--run", required=True)
    export_pack.add_argument("--key", default=None)
    export_pack.add_argument("--wait", dest="wait", action="store_true",
                             default=True)
    export_pack.add_argument("--no-wait", dest="wait", action="store_false")
    export_pack.add_argument("--timeout", type=float, default=600.0)
    export_pack.set_defaults(func=cmd_export_pack)

    exports = sub.add_parser("exports", help="list exports")
    exports.add_argument("root")
    exports.add_argument("--limit", type=int, default=20)
    exports.set_defaults(func=cmd_exports)

    events = sub.add_parser("events", help="dump the event journal")
    events.add_argument("root")
    events.add_argument("--run", required=True)
    events.add_argument("--after", type=int, default=0)
    events.add_argument("--limit", type=int, default=500)
    events.set_defaults(func=cmd_events)

    serve = sub.add_parser("serve", help="serve the local UI")
    serve.add_argument("root", nargs="?", default=None)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    serve.add_argument("--no-browser", action="store_true")
    serve.set_defaults(func=cmd_serve)

    caps = sub.add_parser("capabilities", help="print declared capabilities")
    caps.set_defaults(func=cmd_capabilities)

    provider = sub.add_parser("provider", help="manage the advisory provider")
    provider.add_argument("action", choices=("status", "set", "test", "delete"))
    provider.add_argument("root")
    provider.add_argument("--model", default="")
    provider.add_argument("--persist", action="store_true",
                          help="store the key with Windows DPAPI")
    provider.add_argument("--key-stdin", action="store_true",
                          help="read the key from one stdin line instead of a "
                               "hidden prompt")
    provider.set_defaults(func=cmd_provider)

    connection = sub.add_parser("connection",
                                help="manage provider connections")
    connection.add_argument(
        "action", choices=("list", "add", "key", "test", "delete"))
    connection.add_argument("root")
    connection.add_argument("connection", nargs="?", default=None)
    connection.add_argument("--provider", default="openai")
    connection.add_argument("--model", default="")
    connection.add_argument("--base-url", default=None)
    connection.add_argument("--auth", default=None,
                            choices=("api_key", "none"))
    connection.add_argument("--label", default="")
    connection.add_argument("--images", action="store_true")
    connection.add_argument("--tools", action="store_true")
    connection.add_argument("--allow-http-local", action="store_true")
    connection.add_argument("--persist", action="store_true")
    connection.add_argument("--key-stdin", action="store_true")
    connection.add_argument("--prompt-key", action="store_true")
    connection.set_defaults(func=cmd_connection)

    agent = sub.add_parser("agent", help="run and inspect the bounded agent")
    agent.add_argument(
        "action", choices=("run", "pack", "status", "events", "pause",
                           "resume", "cancel"))
    agent.add_argument("root")
    agent.add_argument("agent", nargs="?", default=None)
    agent.add_argument("--goal", default="")
    agent.add_argument("--connection", default=None)
    agent.add_argument("--provider", default=None)
    agent.add_argument("--model", default=None)
    agent.add_argument("--base-url", default=None)
    agent.add_argument("--images-consent", action="store_true")
    agent.add_argument("--json-consent", action="store_true")
    agent.add_argument("--asset", action="append", default=[],
                       help="explicit winning virtual path for a pack run")
    agent.add_argument("--asset-limit", type=int, default=8,
                       help="pack batch safety cap (1-32)")
    agent.add_argument("--steps", type=int, default=12)
    agent.add_argument("--tool-calls", type=int, default=20)
    agent.add_argument("--candidates", type=int, default=4)
    agent.add_argument("--images", type=int, default=12)
    agent.add_argument("--requests", type=int, default=12)
    agent.add_argument("--tokens", type=int, default=120_000)
    agent.add_argument("--output-tokens", type=int, default=1_500)
    agent.add_argument("--timeout", type=float, default=900.0)
    agent.add_argument("--after", type=int, default=0)
    agent.add_argument("--limit", type=int, default=500)
    agent.set_defaults(func=cmd_agent)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except StudioError as exc:
        print(f"error: {exc}", file=sys.stderr)
        if exc.detail:
            print(json.dumps(exc.detail, indent=2, ensure_ascii=False),
                  file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
