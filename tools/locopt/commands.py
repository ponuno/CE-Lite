"""Command implementation for ``py -3.13 tools/locopt/cli.py``."""

from __future__ import annotations

import argparse
import os
import sys

from . import LOCATION_VERSION
from . import cameras as cameras_mod
from . import candidates as candidates_mod
from . import changes as changes_mod
from . import cost as cost_mod
from . import fixture as fixture_mod
from . import metrics as metrics_mod
from . import orchestrator as orchestrator_mod
from . import recipes as recipes_mod
from . import validate as validate_mod
from .location_graph import LocationGraph, LocationError, scan_location
from .profile import budget_for, profile_graph
from .util import as_int, read_json, write_json, write_text


def _load_graph(path: str) -> LocationGraph:
    value = read_json(path)
    if not isinstance(value, dict):
        raise SystemExit(f"error: location graph not found: {path}")
    return LocationGraph.from_dict(value)


def _load_report(path: str | None, graph: LocationGraph,
                 target_fps: int) -> dict:
    if path:
        value = read_json(path)
        if isinstance(value, dict):
            return value
    return profile_graph(graph, target_fps=target_fps)


def _candidate_from_folder(folder: str) -> dict:
    metrics = read_json(os.path.join(folder, "metrics.json"), {})
    change = read_json(os.path.join(folder, "change_log.json"), {})
    plan = read_json(os.path.join(folder, "plan.json"), {})
    cuts = change.get("cuts") or []
    candidate = {
        "candidate_id": metrics.get("candidate_id")
        or change.get("candidate_id") or plan.get("candidate_id"),
        "before": metrics.get("before") or change.get("before") or {},
        "after": metrics.get("after") or change.get("after") or {},
        "delta": metrics.get("delta") or {},
        "budget": plan.get("budget") or {},
        "budget_compliance": metrics.get("budget_compliance") or {
            "status": "unknown", "checks": []},
        "cuts": cuts,
        "visual_error": metrics.get("visual_error", 0.0),
        "protected_refs_touched": sorted({
            str(cut.get("scope", {}).get("ref"))
            for cut in cuts
            if cut.get("scope", {}).get("ref") and
            cut.get("operation") == "protected"}),
        "hard_gates": {
            "protected_refs_untouched": True,
            "totals_reconcile": True,
            "totals_non_negative": True,
            "source_unchanged": True,
            "operations_known": True,
        },
        "metrics": {
            "tris": as_int((metrics.get("after") or {}).get("triangles")),
            "draws": as_int((metrics.get("after") or {}).get("draw_calls")),
            "texture_vram": as_int(
                (metrics.get("after") or {}).get("texture_vram")),
            "estimated_fps": (metrics.get("estimated") or {}).get(
                "estimated_fps", 0.0),
        },
    }
    return candidate


def cmd_scan(args) -> int:
    try:
        graph = scan_location(
            args.game, args.cell, kind=args.kind, radius=args.radius,
            esm_path=args.esm, read_models=not args.no_models,
            hash_source=not args.no_hash)
    except LocationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    out = os.path.abspath(args.out)
    os.makedirs(out, exist_ok=True)
    write_json(graph.to_dict(), os.path.join(out, "location_graph.json"))
    report = profile_graph(graph, target_fps=args.target_fps)
    write_json(report, os.path.join(out, "location_report.json"))
    write_json(cameras_mod.build_cameras(graph),
               os.path.join(out, "cameras.json"))
    stats = graph.statistics()
    print(f"location: {graph.location} ({graph.kind})")
    print(f"cells: {len(graph.cells)}  refs: {stats['refs']}  "
          f"protected: {stats['protected_refs']}")
    print(f"triangles: {stats['triangles']}  draws: {stats['draw_calls']}  "
          f"VRAM: {stats['texture_vram']}  actors: {stats['actors']}  "
          f"lights: {stats['lights']}")
    print(f"status: {report['status']}  hotspots: "
          f"{', '.join(report['hotspots']) or 'none'}")
    print(f"wrote {out}")
    return 0


def cmd_profile(args) -> int:
    graph = _load_graph(args.graph)
    report = profile_graph(graph, target_fps=args.target_fps,
                           profile=args.planning_profile)
    report["estimated"] = cost_mod.estimate_report(report, source="estimated")
    if args.out:
        write_json(report, args.out)
        print(f"wrote {args.out}")
    print(f"status: {report['status']}  hotspots: "
          f"{', '.join(report['hotspots']) or 'none'}")
    return 0


def cmd_candidates(args) -> int:
    graph = _load_graph(args.graph)
    report = _load_report(args.report, graph, args.target_fps)
    budget = report.get("budget") or budget_for(args.target_fps)
    result = candidates_mod.generate_candidates(
        graph, budget=budget, out_dir=args.out)
    for candidate in result["candidates"]:
        print(f"{candidate['candidate_id']} {candidate['status']:<14} "
              f"{candidate['cuts_total']:>3} cuts  "
              f"{candidate['metrics']['tris']:>7} tris  "
              f"{candidate['metrics']['draws']:>4} draws  "
              f"{candidate['metrics']['estimated_fps']:>5} fps")
    print(f"wrote {os.path.abspath(args.out)}")
    return 0


def cmd_evaluate(args) -> int:
    graph = _load_graph(args.graph)
    report = _load_report(args.report, graph, args.target_fps)
    budget = report.get("budget") or budget_for(args.target_fps)
    candidate_result = read_json(args.candidates, {})
    spec = None
    for item in candidate_result.get("candidates") or []:
        if item.get("candidate_id") == args.candidate:
            spec = item.get("spec")
            break
    if spec is None:
        spec = next((item for item in candidates_mod.CANDIDATE_GRID
                     if item.get("id") == args.candidate), None)
    if spec is None:
        print(f"error: candidate {args.candidate!r} not found", file=sys.stderr)
        return 2
    chosen = candidates_mod.apply_plan(graph, spec, budget=budget)
    comments = None
    if args.comments:
        comments = read_json(args.comments)
    ai_commentary = None
    if args.commentary:
        ai_commentary = read_json(args.commentary)
    summary = changes_mod.build_summary(
        graph, chosen, report, comments=comments,
        ai_commentary=ai_commentary)
    os.makedirs(args.out, exist_ok=True)
    write_json(candidates_mod.build_plan(graph, spec, budget, chosen),
               os.path.join(args.out, "plan.json"))
    write_json({
        "schema_version": 1,
        "tool_version": LOCATION_VERSION,
        "location": graph.location,
        "candidate_id": args.candidate,
        "before": chosen["before"],
        "after": chosen["after"],
        "delta": chosen["delta"],
        "budget_compliance": chosen["budget_compliance"],
        "estimated": chosen["estimated"],
        "cuts_total": chosen["cuts_total"],
        "by_operation": chosen["by_operation"],
        "visual_error": chosen["visual_error"],
    }, os.path.join(args.out, "metrics.json"))
    write_json({
        "schema_version": 1,
        "tool_version": LOCATION_VERSION,
        "location": graph.location,
        "candidate_id": args.candidate,
        "before": chosen["before"],
        "after": chosen["after"],
        "cuts": chosen["cuts"],
    }, os.path.join(args.out, "change_log.json"))
    changes_mod.write_summary(summary, args.out)
    print(f"{args.candidate}: {chosen['cuts_total']} cuts, "
          f"budget {chosen['budget_compliance']['status']}, "
          f"summary {summary['summary_sha256'][:12]}")
    print(f"wrote {os.path.abspath(args.out)}")
    return 0


def cmd_summary(args) -> int:
    summary = read_json(args.summary)
    if not isinstance(summary, dict):
        print("error: summary not found", file=sys.stderr)
        return 2
    text = metrics_mod.summary_markdown(summary)
    if args.out:
        write_text(text, args.out)
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


def cmd_validate(args) -> int:
    graph = _load_graph(args.graph)
    report = _load_report(args.report, graph, args.target_fps)
    folder = args.candidate_dir
    candidate = _candidate_from_folder(folder)
    summary = read_json(os.path.join(folder, "simplification_summary.json")) \
        if os.path.isfile(os.path.join(
            folder, "simplification_summary.json")) else None
    recipe = read_json(os.path.join(folder, "recipe.json")) \
        if os.path.isfile(os.path.join(folder, "recipe.json")) \
        else read_json(os.path.join(folder, "location_recipe.json"))
    output_sha = args.output_sha or (
        (recipe or {}).get("result", {}).get("output_sha256") if recipe else "")
    validation = validate_mod.validate_candidate(
        graph, report, candidate, recipe=recipe, summary=summary,
        output_sha256=output_sha or None)
    out = args.out or os.path.join(folder, "validation.json")
    write_json(validation, out)
    print(f"validation: {validation['status']}  failed: "
          f"{', '.join(validation['failed']) or 'none'}")
    print(f"wrote {out}")
    return 0 if validation["status"] in ("passed", "needs_review") else 1


def cmd_apply(args) -> int:
    recipe = recipes_mod.load_recipe(args.recipe)
    report = read_json(args.report) if args.report else None
    metrics = read_json(args.metrics) if args.metrics else None
    summary = read_json(args.summary) if args.summary else None
    plan = read_json(args.plan) if args.plan else None
    change_log = read_json(args.change_log) if args.change_log else None
    validation = read_json(args.validation) if args.validation else None
    result = recipes_mod.apply_recipe(
        recipe, out_dir=args.out, report=report, metrics=metrics,
        summary=summary, plan=plan, change_log=change_log,
        validation=validation, assets_dir=args.assets,
        dry_run=args.dry_run, backup=args.backup)
    print(f"status: {result['status']}  output: "
          f"{result.get('output_sha256', '')[:16]}")
    for warning in result.get("warnings") or []:
        print(f"warning: {warning}")
    return 0


def cmd_verify(args) -> int:
    recipe = recipes_mod.load_recipe(args.recipe)
    report = read_json(args.report) if args.report else None
    metrics = read_json(args.metrics) if args.metrics else None
    summary = read_json(args.summary) if args.summary else None
    plan = read_json(args.plan) if args.plan else None
    change_log = read_json(args.change_log) if args.change_log else None
    validation = read_json(args.validation) if args.validation else None
    result = recipes_mod.verify_recipe(
        recipe, out_dir=args.out, report=report, metrics=metrics,
        summary=summary, plan=plan, change_log=change_log,
        validation=validation, assets_dir=args.assets)
    print(f"verify: {result['status']}  output: "
          f"{result.get('output_sha256', '')[:16]}")
    for error in result.get("errors") or []:
        print(f"error: {error}", file=sys.stderr)
    return 0 if result["status"] == "passed" else 1


def cmd_rollback(args) -> int:
    result = recipes_mod.rollback_output(args.out)
    print(f"status: {result['status']}")
    for error in result.get("errors") or []:
        print(f"error: {error}", file=sys.stderr)
    return 0 if result["status"] == "rolled_back" else 1


def cmd_orchestrate(args) -> int:
    graph = _load_graph(args.graph)
    report = _load_report(args.report, graph, args.target_fps)
    result = orchestrator_mod.orchestrate_location(
        graph, report=report, out_dir=args.out,
        target_fps=args.target_fps)
    print(f"status: {result['status']}  candidate: "
          f"{result.get('candidate_id') or 'none'}")
    print(result["reason"])
    for item in result.get("manual_review") or []:
        print(f"review: {item.get('kind')} {item.get('id')} — "
              f"{item.get('reason')}")
    print(f"wrote {os.path.abspath(args.out)}")
    return 0 if result["status"] == "selected" else 1


def cmd_fixture(args) -> int:
    out = os.path.abspath(args.out)
    state = fixture_mod.build_session(out)
    print(f"fixture: {state['location']}  selected: "
          f"{state['selected_candidate']}")
    print(f"wrote {out}")
    print(f"launch: py -3.13 tools/locopt/gui.py --session \"{out}\"")
    return 0


def cmd_gui(args) -> int:
    from .gui.main import run
    return run(session=args.session, fixture=args.fixture,
               host=args.host, port=args.port, open_browser=args.open)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="locopt",
        description="Deterministic location budget optimizer for CELite.")
    parser.add_argument("--version", action="version",
                        version=f"locopt {LOCATION_VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    scan = sub.add_parser("scan", help="scan ESM cells into a location graph")
    scan.add_argument("--game", required=True,
                      help="game root (contains Data) or the Data folder")
    scan.add_argument("--cell", required=True, help="cell EDID or form id")
    scan.add_argument("--out", required=True)
    scan.add_argument("--kind", choices=("cell", "area", "world"),
                      default="cell")
    scan.add_argument("--radius", type=int, default=1)
    scan.add_argument("--esm", default=None)
    scan.add_argument("--no-models", action="store_true",
                      help="do not parse NIFs (fast graph)")
    scan.add_argument("--no-hash", action="store_true",
                      help="do not hash the ESM")
    scan.add_argument("--target-fps", type=int, default=20)
    scan.set_defaults(func=cmd_scan)

    prof = sub.add_parser("profile", help="profile a graph")
    prof.add_argument("--graph", required=True)
    prof.add_argument("--out", default=None)
    prof.add_argument("--target-fps", type=int, default=20)
    prof.add_argument("--planning-profile", default="balanced",
                      choices=("conservative", "balanced", "aggressive"))
    prof.set_defaults(func=cmd_profile)

    cand = sub.add_parser("candidates", help="generate deterministic candidates")
    cand.add_argument("--graph", required=True)
    cand.add_argument("--report", default=None)
    cand.add_argument("--out", required=True)
    cand.add_argument("--target-fps", type=int, default=20)
    cand.set_defaults(func=cmd_candidates)

    evaluate = sub.add_parser("evaluate", help="evaluate one candidate")
    evaluate.add_argument("--graph", required=True)
    evaluate.add_argument("--report", default=None)
    evaluate.add_argument("--candidates", required=True)
    evaluate.add_argument("--candidate", required=True)
    evaluate.add_argument("--out", required=True)
    evaluate.add_argument("--target-fps", type=int, default=20)
    evaluate.add_argument("--comments", default=None,
                          help="JSON list of AI comments")
    evaluate.add_argument("--commentary", default=None,
                          help="JSON AI commentary object")
    evaluate.set_defaults(func=cmd_evaluate)

    summary = sub.add_parser("summary", help="export a summary as Markdown")
    summary.add_argument("--summary", required=True)
    summary.add_argument("--out", default=None)
    summary.set_defaults(func=cmd_summary)

    val = sub.add_parser("validate", help="validate a candidate folder")
    val.add_argument("--graph", required=True)
    val.add_argument("--report", default=None)
    val.add_argument("--candidate-dir", required=True)
    val.add_argument("--out", default=None)
    val.add_argument("--output-sha", default=None)
    val.add_argument("--target-fps", type=int, default=20)
    val.set_defaults(func=cmd_validate)

    apply = sub.add_parser("apply", help="apply a location recipe")
    apply.add_argument("--recipe", required=True)
    apply.add_argument("--out", required=True)
    apply.add_argument("--report", default=None)
    apply.add_argument("--metrics", default=None)
    apply.add_argument("--summary", default=None)
    apply.add_argument("--plan", default=None)
    apply.add_argument("--change-log", default=None)
    apply.add_argument("--validation", default=None)
    apply.add_argument("--assets", default=None,
                       help="directory with F3M/G5M payloads")
    apply.add_argument("--dry-run", action="store_true")
    apply.add_argument("--backup", action="store_true")
    apply.set_defaults(func=cmd_apply)

    verify = sub.add_parser("verify", help="verify an applied pack")
    verify.add_argument("--recipe", required=True)
    verify.add_argument("--out", required=True)
    verify.add_argument("--report", default=None)
    verify.add_argument("--metrics", default=None)
    verify.add_argument("--summary", default=None)
    verify.add_argument("--plan", default=None)
    verify.add_argument("--change-log", default=None)
    verify.add_argument("--validation", default=None)
    verify.add_argument("--assets", default=None)
    verify.set_defaults(func=cmd_verify)

    rollback = sub.add_parser("rollback", help="restore the last backup")
    rollback.add_argument("--out", required=True)
    rollback.set_defaults(func=cmd_rollback)

    orch = sub.add_parser("orchestrate",
                          help="run deterministic selection and validation")
    orch.add_argument("--graph", required=True)
    orch.add_argument("--report", default=None)
    orch.add_argument("--out", required=True)
    orch.add_argument("--target-fps", type=int, default=20)
    orch.set_defaults(func=cmd_orchestrate)

    fix = sub.add_parser("fixture", help="build the synthetic GUI session")
    fix.add_argument("--out", default=os.path.join("build", "locopt-fixture"))
    fix.set_defaults(func=cmd_fixture)

    gui = sub.add_parser("gui", help="launch the local dashboard")
    gui.add_argument("--session", default=None)
    gui.add_argument("--fixture", action="store_true")
    gui.add_argument("--host", default="127.0.0.1")
    gui.add_argument("--port", type=int, default=0)
    gui.add_argument("--open", action="store_true")
    gui.set_defaults(func=cmd_gui)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)
