"""Command-line interface for ``ce-author``."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import sys
import webbrowser

from . import AUTHOR_VERSION
from .batch import run_batch
from .engine import approve_asset, reject_asset, run_asset
from .fixtures import generate_fixtures, run_fixture_suite
from .evidence import MODEL_EXT, TEXTURE_EXT
from .providers import (AgentClient, ProviderConfig, load_responses,
                        provider_from_config)
from .recipes import (export_pack, migrate_recipe, verify_pack,
                      verify_session_recipes)
from .review import build_review
from .sessions import Session

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)


def _print(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def _status_code(status) -> int:
    return 1 if str(status) in ("failed", "error") else 0


def _iter_assets(source: str) -> list[str]:
    if os.path.isfile(source):
        return [os.path.abspath(source)]
    result = []
    for root, dirs, names in os.walk(source):
        dirs.sort(key=str.lower)
        for name in sorted(names, key=str.lower):
            lower = name.lower()
            if lower.endswith(MODEL_EXT + TEXTURE_EXT):
                result.append(os.path.abspath(os.path.join(root, name)))
    return result


def _load_session(path: str) -> Session:
    return Session(path)


def _client(args) -> AgentClient | None:
    kind = str(args.provider or "null").lower()
    if kind == "null":
        return None
    command = shlex.split(args.command) if getattr(args, "command", "") else []
    config = ProviderConfig(
        name=kind,
        model=getattr(args, "model", "") or kind,
        kind=kind,
        endpoint=getattr(args, "endpoint", "") or "",
        command=command,
        timeout_s=float(getattr(args, "timeout", 30.0) or 30.0),
        max_retries=int(getattr(args, "retries", 1) or 0),
        prompt_version=getattr(args, "prompt_version", "") or "recipe-agent-v1",
        retry_on_validation_error=bool(
            getattr(args, "retry_on_invalid", False)),
        api_key_env=getattr(args, "api_key_env", "") or "",
    )
    responses = {}
    if getattr(args, "responses", ""):
        responses = load_responses(args.responses)
    agent = provider_from_config(config, responses=responses)
    return AgentClient(agent)


def cmd_init(args) -> int:
    session = Session.create(
        args.session, args.source, game=args.game, platform=args.platform,
        config={"max_candidates": args.max_candidates,
                "max_runtime_s": args.max_runtime,
                "max_ai_requests": args.max_ai_requests})
    if not args.no_scan:
        for path in _iter_assets(args.source):
            session.add_asset(path, save=False)
        session.save()
    _print({"status": "ok", "session": session.root,
            "assets": len(session.meta.get("assets") or []),
            "target": session.target})
    return 0


def cmd_scan(args) -> int:
    if args.session:
        if os.path.isfile(os.path.join(args.session, "session.json")):
            session = Session(args.session)
        else:
            session = Session.create(
                args.session, args.source, game=args.game,
                platform=args.platform)
        files = _iter_assets(args.source)
        for path in files:
            session.add_asset(path, save=False)
        session.save()
        result = {
            "status": "ok",
            "session": session.root,
            "added": len(files),
            "assets": len(session.meta.get("assets") or []),
        }
    else:
        from niflod.asset_graph import scan_assets, summary
        graph = scan_assets([args.source], game=args.game,
                            hash_files=not args.no_hash)
        out = args.out or os.path.join("build", "author_graph.json")
        os.makedirs(os.path.dirname(os.path.abspath(out)) or ".",
                    exist_ok=True)
        with open(out, "w", encoding="utf-8") as handle:
            json.dump(graph, handle, indent=2)
            handle.write("\n")
        result = {"status": "ok", "out": out, "counts": graph["counts"],
                  "summary": summary(graph)}
    if args.out and args.session:
        result["graph"] = args.out
    _print(result)
    return 0


def cmd_profile(args) -> int:
    path = args.target
    if os.path.isdir(path) and os.path.isfile(os.path.join(path,
                                                          "session.json")):
        session = Session(path)
        counts = {}
        for job in session.jobs:
            key = (job.get("category") or "unknown") + ":" + str(
                job.get("status"))
            counts[key] = counts.get(key, 0) + 1
        out = args.out or os.path.join(path, "logs", "profile.json")
        _write_json({"session": path, "counts": counts,
                     "jobs": session.jobs}, out)
        _print({"status": "ok", "out": out, "counts": counts})
        return 0
    from niflod.asset_graph import load_graph, summary
    graph = load_graph(path)
    profile = summary(graph)
    out = args.out or os.path.join("build", "author_profile.json")
    _write_json({"graph": path, "summary": profile,
                 "counts": graph.get("counts")}, out)
    _print({"status": "ok", "out": out, "summary": profile})
    return 0


def cmd_candidates(args) -> int:
    session = Session(args.session)
    jobs = [job for job in session.jobs
            if job.get("status") in ("pending", "running")][:int(args.limit)]
    results = []
    for job in jobs:
        result = run_asset(session, job["asset_id"], no_ai=True)
        results.append({"asset_id": result.get("asset_id"),
                        "status": result.get("status"),
                        "candidates": len((result.get("candidates") or {}).get(
                            "candidates") or [])})
    _print({"status": "ok", "session": session.root, "results": results})
    return 0


def cmd_analyze(args) -> int:
    session = Session(args.session)
    client = None if args.no_ai else _client(args)
    report = run_batch(
        session, client=client, limit=args.limit, dry_run=args.dry_run,
        no_ai=args.no_ai, human_only=args.human_only, jobs=args.jobs,
        force=args.force, max_ai_requests=args.max_ai_requests,
        rate_limit_per_minute=args.rate_limit,
        per_asset_timeout_s=args.timeout_per_asset)
    _print(report)
    return _status_code(report.get("status"))


def cmd_review(args) -> int:
    session = Session(args.session)
    report = build_review(session, args.out)
    if args.open:
        try:
            if os.name == "nt":
                os.startfile(report["index"])  # type: ignore[attr-defined]
            else:
                webbrowser.open("file://" + report["index"])
        except Exception:  # noqa: BLE001
            pass
    _print(report)
    return 0


def cmd_approve(args) -> int:
    session = Session(args.session)
    report = approve_asset(session, args.asset_id, actor=args.actor,
                           notes=args.notes)
    _print({"status": report["status"], "asset_id": args.asset_id,
            "recipe": report["written"]["path"],
            "sha256": report["written"]["sha256"]})
    return 0


def cmd_reject(args) -> int:
    session = Session(args.session)
    report = reject_asset(session, args.asset_id, actor=args.actor,
                          reason=args.reason)
    _print(report)
    return 0


def cmd_export(args) -> int:
    session = Session(args.session)
    report = export_pack(session, args.out, name=args.name,
                         version=args.version, author=args.author,
                         license=args.license)
    _print({
        "status": report["status"],
        "out": report["out"],
        "exported": len(report["exported"]),
        "skipped": len(report["skipped"]),
        "manifest": report["manifest"],
        "invalid": report["pack"]["invalid"],
    })
    return _status_code(report["status"])


def cmd_verify(args) -> int:
    path = args.path
    if os.path.isfile(os.path.join(path, "session.json")):
        report = verify_session_recipes(Session(path))
    else:
        report = verify_pack(path)
    _print(report)
    return _status_code(report.get("status"))


def cmd_status(args) -> int:
    session = Session(args.session)
    _print({
        "session": session.root,
        "session_id": session.meta.get("session_id"),
        "target": session.target,
        "counts": session.meta.get("counts"),
        "jobs": [{key: job.get(key) for key in (
            "asset_id", "kind", "source", "status", "state", "category")}
            for job in session.jobs],
        "decisions": len(session.decisions()),
    })
    return 0


def cmd_fixtures(args) -> int:
    if args.suite:
        report = run_fixture_suite(args.out, args.work)
    else:
        report = generate_fixtures(args.out)
    _print(report)
    return _status_code(report.get("status", "ok"))


def cmd_migrate(args) -> int:
    with open(args.recipe, "r", encoding="utf-8") as handle:
        recipe = json.load(handle)
    migrated = migrate_recipe(
        recipe, target_game=args.game, target_platform=args.platform,
        reason=args.reason, author=args.actor)
    _write_json(migrated, args.out or args.recipe + ".migrated.json")
    _print({"status": "ok", "out": args.out or args.recipe + ".migrated.json",
            "state": migrated["state"]})
    return 0


def _write_json(value, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return path


def _add_provider_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--provider", default="null",
                        choices=("null", "static", "jsonl", "http"))
    parser.add_argument("--model", default="")
    parser.add_argument("--endpoint", default="")
    parser.add_argument("--command", default="",
                        help="JSONL provider command line")
    parser.add_argument("--responses", default="",
                        help="static provider response JSON file")
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--retries", type=int, default=1)
    parser.add_argument("--prompt-version", default="recipe-agent-v1")
    parser.add_argument("--retry-on-invalid", action="store_true")
    parser.add_argument("--api-key-env", default="")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ce-author",
        description="CE-Lite AI recipe authoring: evidence, candidates, "
                    "reviewable recipes and portable packs.")
    parser.add_argument("--version", action="version",
                        version=f"ce-author {AUTHOR_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="create a resumable authoring session")
    p.add_argument("session")
    p.add_argument("source")
    p.add_argument("--game", default="fnv")
    p.add_argument("--platform", default="n3ds-fnv")
    p.add_argument("--max-candidates", type=int, default=6)
    p.add_argument("--max-runtime", type=float, default=120.0)
    p.add_argument("--max-ai-requests", type=int, default=8)
    p.add_argument("--no-scan", action="store_true")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("scan", help="scan a source folder or build a graph")
    p.add_argument("source")
    p.add_argument("--session", default=None)
    p.add_argument("--out", default=None)
    p.add_argument("--game", default="fnv")
    p.add_argument("--platform", default="n3ds-fnv")
    p.add_argument("--no-hash", action="store_true")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("profile", help="profile a graph or a session")
    p.add_argument("target")
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_profile)

    p = sub.add_parser("candidates",
                       help="generate deterministic candidates (no AI)")
    p.add_argument("session")
    p.add_argument("--limit", type=int, default=20)
    p.set_defaults(func=cmd_candidates)

    p = sub.add_parser("analyze", help="run the resumable authoring batch")
    p.add_argument("session")
    _add_provider_options(p)
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--no-ai", action="store_true")
    p.add_argument("--human-only", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--max-ai-requests", type=int, default=None)
    p.add_argument("--rate-limit", type=int, default=None)
    p.add_argument("--timeout-per-asset", type=float, default=None)
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("review", help="build the static review UI")
    p.add_argument("session")
    p.add_argument("--out", default=None)
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_review)

    p = sub.add_parser("approve", help="approve one validated recipe")
    p.add_argument("session")
    p.add_argument("asset_id")
    p.add_argument("--actor", default="human")
    p.add_argument("--notes", default="")
    p.set_defaults(func=cmd_approve)

    p = sub.add_parser("reject", help="reject one recipe")
    p.add_argument("session")
    p.add_argument("asset_id")
    p.add_argument("--actor", default="human")
    p.add_argument("--reason", required=True)
    p.set_defaults(func=cmd_reject)

    p = sub.add_parser("export-recipes",
                       help="export approved recipes as a portable pack")
    p.add_argument("session")
    p.add_argument("--out", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--version", default="1")
    p.add_argument("--author", default="")
    p.add_argument("--license", default="")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("verify", help="verify a recipe pack or session")
    p.add_argument("path")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("status", help="show session state")
    p.add_argument("session")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("fixtures", help="generate or run synthetic fixtures")
    p.add_argument("out")
    p.add_argument("--suite", action="store_true")
    p.add_argument("--work", default=os.path.join(".tmp", "author-fixtures"))
    p.set_defaults(func=cmd_fixtures)

    p = sub.add_parser("migrate", help="explicitly migrate a recipe target")
    p.add_argument("recipe")
    p.add_argument("--game", required=True)
    p.add_argument("--platform", required=True)
    p.add_argument("--reason", required=True)
    p.add_argument("--actor", default="human")
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_migrate)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args) or 0)
    except (ValueError, FileNotFoundError, RuntimeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
