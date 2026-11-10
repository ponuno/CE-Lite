"""Command-line interface for the CE-Lite converter."""

from __future__ import annotations

import argparse
import json
import os
import sys
import webbrowser

from . import CONVERTER_VERSION, TARGET_PROFILES
from .build import build_summary, load_build, run_build
from .checks import validate_build, verify_build
from .graph import build_graph, summary as graph_summary
from .package import package_build
from .plan import make_plan
from .profiles import list_profiles as list_fallback_profiles
from .profiles import profile_dict
from .recipe_pack import (load_pack, write_json_pack_manifest,
                          write_manifest_index)
from .report import build_report
from .util import dump_json, load_json
from .vfs import resolve_layers

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)


def _print(value) -> None:
    print(json.dumps(value, indent=2, ensure_ascii=False))


def _status_code(status: str) -> int:
    return 1 if status in ("failed", "error") else 0


def _add_source_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("source", nargs="?",
                        help="game root, Data folder, mod folder, or MO2 profile")
    parser.add_argument("--data", default=None,
                        help="explicit game Data folder")
    parser.add_argument("--mod", action="append", default=[],
                        help="ordered mod folder; repeat, later wins")
    parser.add_argument("--mo2", default=None,
                        help="MO2 instance or profile directory")
    parser.add_argument("--include-bsa", action="store_true",
                        help="add Data BSA entries that no loose file provides")
    parser.add_argument("--no-hash", action="store_true",
                        help="skip content hashing (planning/fallback only)")


def _resolve(args) -> dict:
    return resolve_layers(
        args.source, data=args.data, mods=args.mod, mo2=args.mo2,
        include_bsa=args.include_bsa, hash_files=not args.no_hash)


def _graph(args) -> dict:
    return build_graph(_resolve(args))


def _load_or_build_graph(args) -> dict:
    if getattr(args, "graph_path", None):
        graph = load_json(args.graph_path)
        if graph.get("kind") != "ce-lite-asset-graph":
            raise ValueError(f"not a converter asset graph: {args.graph_path}")
        return graph
    return _graph(args)


def cmd_resolve(args) -> int:
    resolved = _resolve(args)
    dump_json(resolved, args.out)
    _print({
        "out": args.out,
        "counts": resolved["counts"],
        "signature": resolved["signature"],
        "warnings": resolved["warnings"],
    })
    return 0


def cmd_scan(args) -> int:
    resolved = _resolve(args)
    graph = build_graph(resolved)
    dump_json(graph, args.out)
    if args.vfs_out:
        dump_json(resolved, args.vfs_out)
    _print({
        "out": args.out,
        "counts": graph["counts"],
        "summary": graph_summary(graph),
        "vfs_signature": resolved["signature"],
        "vfs": resolved["counts"],
        "warnings": sorted(set(resolved["warnings"]) | set(
            graph.get("warnings", []))),
    })
    return 0


def cmd_profile(args) -> int:
    graph = _load_or_build_graph(args)
    from niflod.profiling import profile_graph, save_profile
    from niflod.recipes import load_profile
    report = profile_graph(graph, load_profile(args.niflod_profile))
    save_profile(report, args.out)
    _print({
        "out": args.out,
        "totals": report["totals"],
        "manual_review": len(report.get("manual_review", [])),
    })
    return 0


def cmd_plan(args) -> int:
    graph = _load_or_build_graph(args)
    pack = load_pack(args.recipes)
    plan = make_plan(graph, pack, profile_name=args.profile,
                     game=args.game, platform=args.platform,
                     allow_fallback=not args.no_fallback, limit=args.limit)
    dump_json(plan, args.out, sort_keys=True)
    _print({
        "out": args.out,
        "status": plan["status"],
        "profile": plan["profile"],
        "counts": plan["counts"],
        "plan_hash": plan["plan_hash"],
        "manual_review": plan["manual_review"],
        "stale_recipes": len(plan["stale_recipes"]),
        "hash_mismatches": plan["hash_mismatches"],
    })
    return _status_code(plan["status"])


def cmd_build(args) -> int:
    result = run_build(
        args.source, data=args.data, mods=args.mod, mo2=args.mo2,
        include_bsa=args.include_bsa, recipes=args.recipes,
        profile=args.profile, game=args.game, platform=args.platform,
        out_root=args.out, build_id=args.build_id, dry_run=args.dry_run,
        force=args.force, allow_fallback=not args.no_fallback,
        limit=args.limit, cache_dir=args.cache,
        hash_files=not args.no_hash)
    _print(build_summary(result))
    if result.get("error"):
        _print({"error": result["error"]})
    return _status_code(str(result.get("status")))


def cmd_validate(args) -> int:
    report = validate_build(args.build, out_dir=args.report_out)
    _print({
        "status": report["status"],
        "overlay_files": report["overlay_files"],
        "sources_checked": report["sources_checked"],
        "errors": report["errors"],
        "warnings": report["warnings"],
        "report": report["report"],
    })
    return _status_code(report["status"])


def cmd_verify(args) -> int:
    report = verify_build(args.build, out_dir=args.report_out)
    _print({
        "status": report["status"],
        "verified_recipes": report["verified_recipes"],
        "errors": report["errors"],
        "warnings": report["warnings"],
        "report": report["report"],
    })
    return _status_code(report["status"])


def cmd_package(args) -> int:
    report = package_build(args.build, target=args.target)
    _print({
        "status": report["status"],
        "target": report["target"],
        "counts": report["counts"],
        "warnings": report["warnings"],
        "out": report["out"],
    })
    return _status_code(report["status"])


def cmd_report(args) -> int:
    out = args.out or os.path.join(args.build, "report")
    report = build_report(args.build, out)
    index = os.path.join(out, "index.html")
    if args.open:
        try:
            if os.name == "nt":
                os.startfile(index)  # type: ignore[attr-defined]
            else:
                webbrowser.open("file://" + os.path.abspath(index))
        except Exception:  # noqa: BLE001
            pass
    _print({
        "status": report["status"],
        "out": out,
        "json": os.path.join(out, "conversion_report.json"),
        "html": index,
        "counts": report["counts"],
    })
    return 0


def cmd_rollback(args) -> int:
    build = os.path.abspath(args.build)
    load_build(build)
    base = build + ".rolledback"
    candidate = base
    counter = 2
    while os.path.exists(candidate):
        candidate = f"{base}-{counter}"
        counter += 1
    os.replace(build, candidate)
    _print({
        "status": "ok",
        "from": build,
        "to": candidate,
        "note": "source assets were never modified; the build overlay is moved, not deleted",
    })
    return 0


def cmd_pack_validate(args) -> int:
    pack = load_pack(args.path, allow_legacy=args.allow_legacy)
    payload = pack.to_dict()
    payload.pop("root", None)
    _print(payload)
    return _status_code(pack.status)


def cmd_pack_index(args) -> int:
    manifest = write_manifest_index(
        args.path, name=args.name, version=args.version,
        target_game=args.game, target_platform=args.platform,
        author=args.author, license=args.license, created=args.created)
    path = write_json_pack_manifest(args.path, manifest)
    _print({"status": "ok", "manifest": path, "manifest_value": manifest})
    return 0


def cmd_profiles(args) -> int:
    _print({
        "fallback_profiles": [profile_dict(name)
                              for name in list_fallback_profiles()],
        "target_profiles": TARGET_PROFILES,
    })
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ce-convert",
        description="CE-Lite virtual-file resolver, recipe applier and "
                    "transactional overlay builder.")
    parser.add_argument("--version", action="version",
                        version=f"ce-convert {CONVERTER_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("resolve", help="resolve the winning virtual file system")
    _add_source_options(p)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_resolve)

    p = sub.add_parser("scan", help="resolve the VFS and build the asset graph")
    _add_source_options(p)
    p.add_argument("--out", default=os.path.join("build", "resolved_graph.json"))
    p.add_argument("--vfs-out", default=None)
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("profile", help="profile a resolved graph or source")
    _add_source_options(p)
    p.add_argument("--graph", dest="graph_path", default=None)
    p.add_argument("--niflod-profile", default="static_prop")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_profile)

    p = sub.add_parser("plan", help="plan recipe/fallback actions")
    _add_source_options(p)
    p.add_argument("--graph", dest="graph_path", default=None)
    p.add_argument("--recipes", required=True)
    p.add_argument("--profile", default="safe",
                   choices=("safe", "balanced", "aggressive"))
    p.add_argument("--game", default="fnv")
    p.add_argument("--platform", default="n3ds-fnv")
    p.add_argument("--no-fallback", action="store_true")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--out", default=os.path.join("build", "plan.json"))
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("build", help="build a validated overlay")
    _add_source_options(p)
    p.add_argument("--recipes", required=True)
    p.add_argument("--profile", default="safe",
                   choices=("safe", "balanced", "aggressive"))
    p.add_argument("--game", default="fnv")
    p.add_argument("--platform", default="n3ds-fnv")
    p.add_argument("--out", default="build",
                   help="build root; the build id is appended")
    p.add_argument("--build-id", default=None)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--force", action="store_true")
    p.add_argument("--no-fallback", action="store_true")
    p.add_argument("--limit", type=int, default=None)
    p.add_argument("--cache", default=None,
                   help="content-addressed cache directory")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("validate", help="validate an existing build overlay")
    p.add_argument("build")
    p.add_argument("--out", dest="report_out", default=None)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("verify", help="reapply recipes and compare hashes")
    p.add_argument("build")
    p.add_argument("--out", dest="report_out", default=None)
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("package", help="package overlay assets as F3M/T3X")
    p.add_argument("build")
    p.add_argument("--target", default=None)
    p.set_defaults(func=cmd_package)

    p = sub.add_parser("report", help="rebuild the portable report")
    p.add_argument("build")
    p.add_argument("--out", default=None)
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("rollback", help="move a build aside without deleting it")
    p.add_argument("build")
    p.set_defaults(func=cmd_rollback)

    p = sub.add_parser("pack", help="recipe-pack utilities")
    pack_sub = p.add_subparsers(dest="pack_command", required=True)
    q = pack_sub.add_parser("validate", help="validate manifest and recipes")
    q.add_argument("path")
    q.add_argument("--allow-legacy", action="store_true",
                   help="accept a directory without manifest.json")
    q.set_defaults(func=cmd_pack_validate)
    q = pack_sub.add_parser("index", help="write/refresh manifest.json")
    q.add_argument("path")
    q.add_argument("--name", required=True)
    q.add_argument("--version", default="1")
    q.add_argument("--game", default="fnv")
    q.add_argument("--platform", default="n3ds-fnv")
    q.add_argument("--author", default="")
    q.add_argument("--license", default="")
    q.add_argument("--created", default="")
    q.set_defaults(func=cmd_pack_index)

    p = sub.add_parser("profiles", help="list fallback and target profiles")
    p.set_defaults(func=cmd_profiles)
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
