"""Command-line interface for the NIF LOD tool.

The agent is external. These commands are the deterministic primitives it (or a
user) calls; ``api`` exposes the same primitives as JSON lines.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import TOOL_VERSION
from .agent_api import AgentSession, CANDIDATE_VIEWS, serve
from .asset_graph import save_graph, scan_assets, summary as graph_summary
from .character_lod import plan_character_lods
from .collision import write_collision_report
from .exporter import export_model
from .hlod import build_hlod
from .importer import import_nif
from .impostor import export_impostor
from .impostor_atlas import export_impostor_atlas
from .ingame_log import write_ingame_report
from .lod import make_policy
from .material_analysis import analyze_materials
from .metrics import metrics_report, render_metrics
from .model import Model, sha256_file
from .optimizer import SimplifySettings, optimize_vertex_cache, simplify_model
from .orchestrator import run_orchestrator
from .particles import build_particle_atlas
from .planner import plan_asset
from .profiling import save_profile, profile_graph
from .recipes import (apply_recipe_file, export_lods, list_profiles,
                      load_profile, make_recipe, verify_recipe)
from .runtime_lod import export_runtime_lod, run_trace
from .skinning import describe_skinning
from .renderer import (DEFAULT_VIEWS, TextureProvider, contact_sheet,
                       difference, render, render_views, save_png)
from .texture.image import load_texture
from .validator import ValidationLimits, nif_health, validate, validate_exported
from .viewer import MODES as VIEWER_MODES, build_viewer


def _json_dump(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)


def _settings(args, profile: dict) -> SimplifySettings:
    values = dict(profile)
    for key in ("silhouette_weight", "normal_weight", "uv_weight",
                "material_boundary_weight", "color_weight",
                "preserve_hard_edges", "preserve_uv_seams",
                "preserve_material_boundaries", "max_error_ratio",
                "crease_angle_deg", "protect_thin"):
        value = getattr(args, key, None)
        if value is not None:
            values[key] = value
    if args.target is not None:
        values["target_triangles"] = int(args.target)
        values["target_ratio"] = None
    else:
        values["target_ratio"] = float(args.ratio)
        values["target_triangles"] = None
    if getattr(args, "target_vertices", None) is not None:
        values["target_vertices"] = int(args.target_vertices)
        values["target_triangles"] = None
        values["target_ratio"] = None
    protect = list(profile.get("protect_regions") or [])
    for region in (args.protect or []):
        if region not in protect:
            protect.append(region)
    values["protect_regions"] = tuple(protect)
    if args.protect_thin:
        values["protect_thin"] = True
    if getattr(args, "remove_hidden", False):
        values["remove_hidden_geometry"] = True
    if getattr(args, "hidden_samples", None) is not None:
        values["hidden_samples"] = int(args.hidden_samples)
    if getattr(args, "hidden_resolution", None) is not None:
        values["hidden_resolution"] = int(args.hidden_resolution)
    return SimplifySettings.from_dict(values)


def _evaluate_and_render(original, optimized, out_dir, args, game=""):
    os.makedirs(out_dir, exist_ok=True)
    tex = TextureProvider(game or original.game)
    views = tuple(args.views or CANDIDATE_VIEWS)
    size = int(getattr(args, "size", 384))
    metrics = metrics_report(original, optimized)
    baseline = render_views(original, os.path.join(out_dir, "baseline"),
                            views, size=size, mode="shaded", textures=tex)
    optimized_renders = render_views(optimized, os.path.join(out_dir, "views"),
                                     views, size=size, mode="shaded",
                                     textures=tex)
    metrics.update(render_metrics(baseline, optimized_renders))
    diff_paths = {}
    for view in views:
        diff = difference(baseline[view]["render"],
                          optimized_renders[view]["render"])
        path = os.path.join(out_dir, "difference", f"{view}.png")
        save_png(diff, path)
        diff_paths[view] = path
    metrics["difference_views"] = diff_paths
    metrics["view_paths"] = {v: r["path"] for v, r in optimized_renders.items()}
    _json_dump(metrics, os.path.join(out_dir, "metrics.json"))
    return metrics, optimized_renders


def cmd_profiles(args):
    for name in list_profiles():
        profile = load_profile(name)
        print(f"{name:14} v{profile.get('version', 1)} "
              f"lods={profile.get('lod_ratios')} "
              f"{'supported' if profile.get('supported', True) else 'unsupported'}")
    return 0


def cmd_analyze(args):
    model = import_nif(args.nif, game=args.game or "")
    info = model.to_dict()
    info["health"] = nif_health(args.nif)
    if args.json:
        print(json.dumps(info, indent=2))
    else:
        print(f"{args.nif}: {model.triangle_count} tris, "
              f"{model.vertex_count} verts, {len(model.meshes)} meshes, "
              f"{len(model.materials)} materials")
        for mesh in model.meshes:
            print(f"  {mesh.name}: {mesh.triangle_count} tris, "
                  f"{mesh.vertex_count} verts, material {mesh.material}")
        for material in model.materials:
            print(f"  material {material.index}: {material.texture} "
                  f"(alpha_test={material.alpha_test}, blend={material.alpha_blend})")
        if info["health"]["warnings"]:
            print("warnings: " + "; ".join(info["health"]["warnings"]))
    return 0


def cmd_simplify(args):
    model = import_nif(args.nif, game=args.game or "")
    profile = load_profile(args.profile)
    settings = _settings(args, profile)
    optimized, stats = simplify_model(model, settings)
    if args.cache_size:
        optimized, cache_stats = optimize_vertex_cache(optimized,
                                                       args.cache_size)
        stats["vertex_cache"] = cache_stats
    os.makedirs(args.out, exist_ok=True)
    optimized.save_npz(os.path.join(args.out, "model.npz"))
    metrics, _renders = _evaluate_and_render(model, optimized, args.out, args,
                                              game=args.game or "")
    report = {"tool_version": TOOL_VERSION, "source": os.path.abspath(args.nif),
              "profile": args.profile, "settings": settings.to_dict(),
              "stats": stats, "metrics": metrics}
    out_nif = None
    if args.export or args.recipe:
        out_nif = os.path.join(args.out, "optimized.nif")
        export = export_model(optimized, args.nif, out_nif)
        export["validation"] = validate_exported(out_nif, optimized)
        export["sha256"] = sha256_file(out_nif)
        report["export"] = export
        metrics["output_sha256"] = export["sha256"]
    report["validation"] = validate(
        model, optimized, metrics,
        limits=ValidationLimits(**profile.get("validation", {})),
        source_path=args.nif)
    if args.recipe and out_nif:
        recipe = make_recipe(
            model, profile.get("classification", args.profile), profile,
            operations=[{"type": "simplify",
                         "settings": settings.to_dict()}],
            metrics=metrics, validation=report["validation"],
            review={"status": "pending", "author": "", "notes": ""},
            game=args.game or model.game,
            lod_policy=make_policy(
                model, ratios=profile.get("lod_ratios",
                                          [1.0, 0.5, 0.2, 0.08])))
        recipe_path = args.recipe
        _json_dump(recipe, recipe_path)
        report["recipe"] = os.path.abspath(recipe_path)
    _json_dump(report, os.path.join(args.out, "report.json"))
    print(json.dumps({"triangles": [model.triangle_count,
                                    optimized.triangle_count],
                      "vertices": [model.vertex_count, optimized.vertex_count],
                      "metrics": {k: metrics[k] for k in
                                  ("triangle_reduction", "silhouette_error",
                                   "normal_error", "uv_error",
                                   "bounding_box_error", "material_changes")},
                      "validation": report["validation"]["status"],
                      "out": os.path.abspath(args.out)}, indent=2))
    return 0


def cmd_candidates(args):
    session = AgentSession(args.nif, args.out, game=args.game or "",
                           profile=args.profile, size=args.size)
    payload = {"ratios": args.ratios, "weight_scales": args.scales}
    result = session.dispatch({"operation": "candidates", **payload})
    _json_dump(result, os.path.join(args.out, "candidates.json"))
    if result.get("ok"):
        for entry in result["candidates"]:
            m = entry["metrics"]
            print(f"{entry['candidate']} ratio={entry['ratio']:.2f} "
                  f"scale={entry['weight_scale']:.2f} "
                  f"tris={m['triangles_after']} "
                  f"sil={m['silhouette_error']:.4f} "
                  f"nrm={m['normal_error']:.4f}")
        print("No winner was selected: the external agent chooses.")
    else:
        print(json.dumps(result, indent=2))
        return 1
    return 0


def cmd_generate_lod(args):
    args.target = None
    args.ratio = args.ratio
    args.target_ratio = None
    return cmd_simplify(args)


def cmd_render_views(args):
    model = import_nif(args.nif, game=args.game or "")
    if args.model:
        model = Model.load_npz(args.model)
        if args.nif:
            model.source_path = os.path.abspath(args.nif)
    tex = TextureProvider(args.game or model.game)
    views = tuple(args.views or DEFAULT_VIEWS)
    modes = tuple(args.modes)
    out = args.out
    all_paths = {}
    for mode in modes:
        result = render_views(model, os.path.join(out, mode), views,
                              size=args.size, mode=mode, textures=tex)
        all_paths[mode] = {v: r["path"] for v, r in result.items()}
        if mode == "shaded":
            sheet = contact_sheet([r["path"] for r in result.values()],
                                  list(result.keys()),
                                  os.path.join(out, "contact_sheet.png"))
            all_paths["contact_sheet"] = sheet
    _json_dump(all_paths, os.path.join(out, "views.json"))
    print(json.dumps(all_paths, indent=2))
    return 0


def cmd_lod_policy(args):
    model = import_nif(args.nif, game=args.game or "")
    profile = load_profile(args.profile)
    policy = make_policy(
        model, ratios=profile.get("lod_ratios", [1.0, 0.5, 0.2, 0.08]),
        viewport_height=args.viewport, fov_y=args.fov,
        hysteresis=args.hysteresis)
    _json_dump(policy, args.out)
    print(json.dumps(policy, indent=2))
    return 0


def cmd_runtime_lod(args):
    with open(args.recipe, "r", encoding="utf-8") as f:
        recipe = json.load(f)
    result = export_runtime_lod(recipe, args.out, name=args.name)
    if args.sizes:
        result["trace"] = run_trace(result["levels"], args.sizes)
    print(json.dumps({k: result[k] for k in
                      ("json", "header", "macro", "warnings")}
                     | ({"transitions": result["trace"]["transitions"]}
                        if "trace" in result else {}), indent=2))
    return 0


def cmd_ingame_report(args):
    compare = tuple(args.compare) if args.compare else None
    report = write_ingame_report(args.logs, args.out, compare=compare)
    print(json.dumps({
        "out": os.path.abspath(args.out),
        "runs": len(report["runs"]),
        "comparison": report.get("comparison", {}).get("verdict"),
    }, indent=2))
    return 0


def cmd_orchestrate(args):
    report = run_orchestrator(
        args.inputs, args.out, profile_name=args.profile,
        ratios=tuple(args.ratios or (0.5, 0.3)),
        max_assets=args.max_assets, time_limit_s=args.time_limit,
        game=args.game or "", allow_character=args.allow_character)
    print(json.dumps({
        "out": report["out"], "summary": report["summary"],
        "manual_review": len(report["manual_review"]),
    }, indent=2))
    return 0


def cmd_view(args):
    variants = []
    for item in args.variant or []:
        if "=" in item:
            label, path = item.split("=", 1)
        else:
            label, path = os.path.basename(item), item
        variants.append((label, path))
    result = build_viewer(
        args.original, args.optimized, args.out,
        game=args.game or "",
        views=tuple(args.views or DEFAULT_VIEWS),
        size=args.size,
        modes=tuple(args.modes or VIEWER_MODES),
        open_browser=args.open,
        variants=variants or None,
    )
    payload = {
        "viewer": result["viewer"],
        "comparison": result["comparison"],
        "metrics": {k: result["metrics"].get(k) for k in
                    ("triangles_before", "triangles_after",
                     "triangle_reduction", "silhouette_error",
                     "normal_error", "uv_error", "bounding_box_error",
                     "material_changes", "texture_changes")},
    }
    if "variants" in result:
        payload["variants"] = [{"label": v["label"], "viewer": v["viewer"]}
                               for v in result["variants"]]
    print(json.dumps(payload, indent=2))
    return 0


def cmd_gallery(args):
    session_path = os.path.join(args.session, "session.json")
    if not os.path.isfile(session_path):
        print(f"error: {session_path} not found", file=sys.stderr)
        return 2
    with open(session_path, "r", encoding="utf-8") as f:
        state = json.load(f)
    source = state.get("source")
    if not source or not os.path.isfile(source):
        print(f"error: source from session not found: {source}", file=sys.stderr)
        return 2
    variants = []
    current = os.path.join(args.session, "current.npz")
    if os.path.isfile(current):
        variants.append(("current", current))
    candidates = os.path.join(args.session, "candidates")
    if os.path.isdir(candidates):
        for name in sorted(os.listdir(candidates)):
            path = os.path.join(candidates, name, "model.npz")
            if not os.path.isfile(path):
                continue
            label = name
            metrics_path = os.path.join(candidates, name, "metrics.json")
            try:
                with open(metrics_path, "r", encoding="utf-8") as f:
                    metrics = json.load(f)
                reduction = metrics.get("triangle_reduction")
                if isinstance(reduction, float):
                    label = f"{name} · {reduction * 100:.0f}%"
            except Exception:  # noqa: BLE001
                pass
            variants.append((label, path))
    for root, _dirs, files in os.walk(os.path.join(args.session, "outputs")):
        for name in files:
            if name.lower().endswith((".nif", ".npz")):
                variants.append((name, os.path.join(root, name)))
    if not variants:
        print("error: no current.npz, candidates or outputs found", file=sys.stderr)
        return 2
    first_label, first_path = variants[0]
    rest = variants[1:]
    result = build_viewer(
        source, first_path, args.out,
        game=args.game or "",
        views=tuple(args.views or DEFAULT_VIEWS),
        size=args.size,
        modes=tuple(args.modes or VIEWER_MODES),
        open_browser=args.open,
        variants=rest or None,
    )
    print(json.dumps({"viewer": result["viewer"],
                      "variants": [{"label": label, "path": path}
                                   for label, path in variants]}, indent=2))
    return 0


def cmd_hlod(args):
    profile = load_profile(args.profile)
    report = build_hlod(args.nifs, args.out, ratio=args.ratio,
                        profile=profile, game=args.game or "",
                        group_by_material=not args.merge_all,
                        billboard_foliage=args.billboard_foliage)
    print(json.dumps({k: report[k] for k in
                      ("draw_calls_before", "draw_calls_after",
                       "triangles_before", "triangles_merged",
                       "triangles_after", "materials", "textures",
                       "output", "obj")}, indent=2))
    return 0


def cmd_impostor(args):
    report = export_impostor(args.nif, args.out, mode=args.mode,
                             material_index=args.material,
                             scale=args.scale)
    print(json.dumps({k: report[k] for k in
                      ("mode", "triangles_before", "triangles_after",
                       "output", "obj", "material")}, indent=2))
    return 0


def cmd_impostor_atlas(args):
    report = export_impostor_atlas(
        args.nif, args.out, views=args.views, size=args.size,
        name=args.name, game=args.game or "")
    print(json.dumps({k: report[k] for k in
                      ("texture", "atlas_width", "atlas_height",
                       "used_ratio", "views", "coverage",
                       "alpha_coverage", "mapping_path")}, indent=2))
    return 0


def cmd_particle_atlas(args):
    images = [load_texture(path) for path in args.textures]
    report = build_particle_atlas(images, args.out, max_size=args.max_size,
                                  padding=args.padding, name=args.name)
    print(json.dumps({"texture": report["texture"],
                      "width": report["width"],
                      "height": report["height"],
                      "used_ratio": report["used_ratio"],
                      "alpha_coverage": report["alpha_coverage"],
                      "mapping": report["mapping_path"]}, indent=2))
    return 0


def cmd_skinning(args):
    report = describe_skinning(args.nif)
    if args.out:
        _json_dump(report, args.out)
    print(json.dumps(report, indent=2))
    return 0


def cmd_character_lod(args):
    policy = plan_character_lods(
        bones=args.bones, partitions=args.partitions,
        base_animation_hz=args.animation_hz,
        allow_facial=not args.no_facial, allow_cloth=not args.no_cloth)
    if args.nif:
        policy["skinning"] = describe_skinning(args.nif)
    _json_dump(policy, args.out)
    print(json.dumps(policy, indent=2))
    return 0


def cmd_scan(args):
    graph = scan_assets(args.inputs, game=args.game or "",
                        hash_files=not args.no_hash)
    save_graph(graph, args.out)
    print(json.dumps(graph_summary(graph), indent=2))
    return 0


def cmd_profile_assets(args):
    if args.graph:
        from .asset_graph import load_graph
        graph = load_graph(args.graph)
    else:
        graph = scan_assets(args.input or [], game=args.game or "",
                            hash_files=not args.no_hash)
    profile = load_profile(args.profile)
    report = profile_graph(graph, profile)
    save_profile(report, args.out)
    print(json.dumps({
        "summary": report["summary"],
        "totals": report["totals"],
        "duplicate_texture_savings_bytes":
            report["duplicate_texture_savings_bytes"],
        "top_triangles": [{"path": a["path"], "triangles": a["triangles"]}
                          for a in report["hotspots"]["triangles"][:5]],
        "top_textures": [{"path": t["path"],
                          "vram": t["estimated_vram"]}
                         for t in report["hotspots"]["textures"][:5]],
    }, indent=2))
    return 0


def cmd_plan(args):
    model = import_nif(args.nif, game=args.game or "")
    profile = load_profile(args.profile)
    plan = plan_asset(model, profile)
    _json_dump(plan, args.out)
    print(json.dumps(plan, indent=2))
    return 0


def cmd_collision(args):
    profile = load_profile(args.profile)
    report = write_collision_report(args.nif, args.out, profile)
    print(json.dumps({"path": report["analysis"]["path"],
                      "shapes": report["analysis"]["shape_count"],
                      "triangles": report["analysis"]["triangles"],
                      "recommendations":
                          report["suggestion"]["recommendations"]}, indent=2))
    return 0


def cmd_materials(args):
    model = import_nif(args.nif, game=args.game or "")
    report = analyze_materials(model)
    _json_dump(report, args.out)
    print(json.dumps({k: report[k] for k in
                      ("material_count", "draw_calls", "batches",
                       "duplicate_batches", "alpha_modes",
                       "normal_maps", "recommendations")}, indent=2))
    return 0


def cmd_validate(args):
    original = import_nif(args.nif, game=args.game or "")
    if args.candidate:
        candidate = import_nif(args.candidate, game=args.game or "")
    elif args.model:
        candidate = Model.load_npz(args.model)
    else:
        print("error: pass --candidate NIF or --model model.npz", file=sys.stderr)
        return 2
    metrics = metrics_report(original, candidate)
    if not args.no_render:
        tex = TextureProvider(args.game or original.game)
        views = tuple(args.views or CANDIDATE_VIEWS)
        baseline = render_views(original, os.path.join(args.out, "baseline"),
                                views, size=args.size, mode="shaded",
                                textures=tex)
        optimized = render_views(candidate, os.path.join(args.out, "candidate"),
                                 views, size=args.size, mode="shaded",
                                 textures=tex)
        metrics.update(render_metrics(baseline, optimized))
    limits = ValidationLimits(**(load_profile(args.profile).get("validation")
                                 or {}))
    report = validate(original, candidate, metrics, limits=limits,
                      exported_path=args.candidate, source_path=args.nif)
    _json_dump(report, os.path.join(args.out, "validation.json"))
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


def cmd_export_nif(args):
    model = Model.load_npz(args.model)
    export = export_model(model, args.nif, args.out)
    export["sha256"] = sha256_file(args.out)
    export["validation"] = validate_exported(args.out, model)
    print(json.dumps(export, indent=2))
    return 0 if export["validation"]["status"] == "passed" else 1


def cmd_apply_recipe(args):
    report = apply_recipe_file(args.nif, args.recipe, args.out,
                               game=args.game or "")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


def cmd_verify_recipe(args):
    report = verify_recipe(args.nif, args.recipe, out_dir=args.out,
                           game=args.game or "")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


def cmd_export_lods(args):
    report = export_lods(args.nif, args.recipe, args.out, game=args.game or "")
    print(json.dumps(report, indent=2))
    return 0


def cmd_api(args):
    return serve(args.nif, args.session, game=args.game or "",
                 profile=args.profile, size=args.size)


def _add_common(ap):
    ap.add_argument("nif")
    ap.add_argument("--game", default="",
                    help="game root (contains Data/) or Data folder")
    ap.add_argument("--profile", default="static_prop")
    ap.add_argument("--size", type=int, default=384)


def _add_simplify(ap):
    _add_common(ap)
    ap.add_argument("--out", required=True)
    ap.add_argument("--ratio", type=float, default=0.5)
    ap.add_argument("--target", type=int, default=None,
                    help="target triangle count (overrides --ratio)")
    ap.add_argument("--target-vertices", type=int, default=None,
                    help="target vertex count (approx. 2 triangles/vertex)")
    ap.add_argument("--silhouette-weight", type=float, default=None)
    ap.add_argument("--normal-weight", type=float, default=None)
    ap.add_argument("--uv-weight", type=float, default=None)
    ap.add_argument("--material-boundary-weight", type=float, default=None)
    ap.add_argument("--color-weight", type=float, default=None)
    ap.add_argument("--max-error-ratio", type=float, default=None)
    ap.add_argument("--crease-angle-deg", type=float, default=None)
    ap.add_argument("--preserve-hard-edges", dest="preserve_hard_edges",
                    action="store_true", default=None)
    ap.add_argument("--no-preserve-hard-edges", dest="preserve_hard_edges",
                    action="store_false")
    ap.add_argument("--preserve-uv-seams", dest="preserve_uv_seams",
                    action="store_true", default=None)
    ap.add_argument("--no-preserve-uv-seams", dest="preserve_uv_seams",
                    action="store_false")
    ap.add_argument("--protect-thin", action="store_true", default=None)
    ap.add_argument("--remove-hidden", action="store_true",
                    help="remove geometry never visible from sampled cameras")
    ap.add_argument("--hidden-samples", type=int, default=None)
    ap.add_argument("--hidden-resolution", type=int, default=None)
    ap.add_argument("--protect", action="append", default=[],
                    choices=["outer_silhouette", "thin_parts", "hard_edges",
                             "uv_seams"])
    ap.add_argument("--cache-size", type=int, default=0)
    ap.add_argument("--views", action="append", default=[])
    ap.add_argument("--export", action="store_true",
                    help="also write optimized.nif")
    ap.add_argument("--recipe", default=None,
                    help="write a reproducible recipe.json")


def build_parser():
    ap = argparse.ArgumentParser(
        prog="niflod",
        description="Attribute-aware NIF LOD tooling for Fallout 3/NV and "
                    "Oblivion meshes. The AI agent is external; use `api`.")
    ap.add_argument("--version", action="version",
                    version=f"%(prog)s {TOOL_VERSION}")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("profiles", help="list profiles")
    p.set_defaults(func=cmd_profiles)

    p = sub.add_parser("analyze", help="inspect a NIF")
    _add_common(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("simplify", help="simplify one NIF")
    _add_simplify(p)
    p.set_defaults(func=cmd_simplify)

    p = sub.add_parser("generate-lod", help="simplify to one LOD ratio")
    _add_simplify(p)
    p.set_defaults(func=cmd_simplify)

    p = sub.add_parser("candidates",
                       help="generate a parameter sweep for an external agent")
    _add_common(p)
    p.add_argument("--out", required=True)
    p.add_argument("--ratios", type=float, nargs="*", default=None)
    p.add_argument("--scales", type=float, nargs="*", default=None)
    p.set_defaults(func=cmd_candidates)

    p = sub.add_parser("render-views", help="render comparison views")
    _add_common(p)
    p.add_argument("--out", required=True)
    p.add_argument("--model", default=None, help="optimized model.npz")
    p.add_argument("--views", action="append", default=[])
    p.add_argument("--modes", nargs="+", default=["shaded"],
                   choices=["shaded", "wireframe", "normals", "uv",
                            "material_ids", "silhouette"])
    p.set_defaults(func=cmd_render_views)

    p = sub.add_parser("lod-policy",
                       help="screen-space LOD policy with hysteresis")
    p.add_argument("nif")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--profile", default="static_prop")
    p.add_argument("--viewport", type=int, default=240)
    p.add_argument("--fov", type=float, default=60.0)
    p.add_argument("--hysteresis", type=float, default=0.25)
    p.set_defaults(func=cmd_lod_policy)

    p = sub.add_parser("runtime-lod",
                       help="export recipe LODs to JSON/C header")
    p.add_argument("recipe")
    p.add_argument("--out", required=True)
    p.add_argument("--name", default="lod")
    p.add_argument("--sizes", type=float, nargs="*", default=None,
                   help="optional projected-size trace to simulate")
    p.set_defaults(func=cmd_runtime_lod)

    p = sub.add_parser("ingame-report",
                       help="summarize in-game CSV/JSONL profiling logs")
    p.add_argument("logs", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--compare", nargs=2, default=None,
                   metavar=("BASELINE", "CANDIDATE"))
    p.set_defaults(func=cmd_ingame_report)

    p = sub.add_parser("orchestrate",
                       help="classify -> plan -> candidates -> validate a folder")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--profile", default="static_prop")
    p.add_argument("--ratios", type=float, nargs="*", default=None)
    p.add_argument("--max-assets", type=int, default=20)
    p.add_argument("--time-limit", type=float, default=None)
    p.add_argument("--game", default="")
    p.add_argument("--allow-character", action="store_true")
    p.set_defaults(func=cmd_orchestrate)

    p = sub.add_parser("view",
                       help="HTML viewer: original vs optimized NIF/npz")
    p.add_argument("original")
    p.add_argument("--optimized", required=True,
                   help="optimized NIF or model.npz")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--size", type=int, default=512)
    p.add_argument("--views", action="append", default=[])
    p.add_argument("--modes", nargs="+", default=list(VIEWER_MODES),
                   choices=list(VIEWER_MODES))
    p.add_argument("--open", action="store_true",
                   help="open index.html in the default browser")
    p.add_argument("--variant", action="append", default=[],
                   help="additional LABEL=PATH model/LOD to include in the "
                        "model selector (repeatable)")
    p.set_defaults(func=cmd_view)

    p = sub.add_parser("gallery",
                       help="HTML gallery of a session's candidates/LODs")
    p.add_argument("--session", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--size", type=int, default=384)
    p.add_argument("--views", action="append", default=[])
    p.add_argument("--modes", nargs="+", default=list(VIEWER_MODES),
                   choices=list(VIEWER_MODES))
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_gallery)

    p = sub.add_parser("hlod",
                       help="merge several distant NIFs into one HLOD NIF/OBJ")
    p.add_argument("nifs", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--ratio", type=float, default=0.25)
    p.add_argument("--profile", default="static_prop")
    p.add_argument("--game", default="")
    p.add_argument("--merge-all", action="store_true",
                   help="merge all materials into one batch (may lose textures)")
    p.add_argument("--billboard-foliage", action="store_true",
                   help="replace alpha foliage batches with crossed billboards")
    p.set_defaults(func=cmd_hlod)

    p = sub.add_parser("impostor",
                       help="crossed/single billboard impostor from a NIF")
    p.add_argument("nif")
    p.add_argument("--out", required=True)
    p.add_argument("--mode", default="cross", choices=["cross", "billboard"])
    p.add_argument("--material", type=int, default=None)
    p.add_argument("--scale", type=float, default=1.0)
    p.set_defaults(func=cmd_impostor)

    p = sub.add_parser("impostor-atlas",
                       help="octahedral-style multi-view impostor atlas")
    p.add_argument("nif")
    p.add_argument("--out", required=True)
    p.add_argument("--views", type=int, default=8)
    p.add_argument("--size", type=int, default=128)
    p.add_argument("--name", default="impostor")
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_impostor_atlas)

    p = sub.add_parser("particle-atlas",
                       help="alpha-aware particle/foliage atlas + coverage")
    p.add_argument("textures", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--max-size", type=int, default=1024)
    p.add_argument("--padding", type=int, default=2)
    p.add_argument("--name", default="particles")
    p.set_defaults(func=cmd_particle_atlas)

    p = sub.add_parser("character-lod",
                       help="write a character LOD policy (skinning not edited)")
    p.add_argument("--out", required=True)
    p.add_argument("--nif", default=None,
                   help="optional skinned NIF to include skin analysis")
    p.add_argument("--bones", type=int, default=60)
    p.add_argument("--partitions", type=int, default=6)
    p.add_argument("--animation-hz", type=float, default=30.0)
    p.add_argument("--no-facial", action="store_true")
    p.add_argument("--no-cloth", action="store_true")
    p.set_defaults(func=cmd_character_lod)

    p = sub.add_parser("skinning",
                       help="read-only NiSkinInstance/NiSkinPartition report")
    p.add_argument("nif")
    p.add_argument("--out", default=None)
    p.set_defaults(func=cmd_skinning)

    p = sub.add_parser("scan",
                       help="build an asset graph (NIF/textures/animations)")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--no-hash", action="store_true")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("profile-assets",
                       help="profile an asset graph / folder")
    p.add_argument("inputs", nargs="*")
    p.add_argument("--graph", default=None)
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--profile", default="static_prop")
    p.add_argument("--no-hash", action="store_true")
    p.set_defaults(func=cmd_profile_assets)

    p = sub.add_parser("plan",
                       help="deterministic operation proposal for an asset")
    p.add_argument("nif")
    p.add_argument("--out", required=True)
    p.add_argument("--profile", default="static_prop")
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("collision",
                       help="analyse collision cost and collision-LOD policy")
    p.add_argument("nif")
    p.add_argument("--out", required=True)
    p.add_argument("--profile", default="static_prop")
    p.set_defaults(func=cmd_collision)

    p = sub.add_parser("materials",
                       help="material state and draw-call analysis")
    p.add_argument("nif")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_materials)

    p = sub.add_parser("validate", help="validate a candidate against source")
    _add_common(p)
    p.add_argument("--candidate", default=None, help="optimized NIF")
    p.add_argument("--model", default=None, help="optimized model.npz")
    p.add_argument("--out", default="validation")
    p.add_argument("--views", action="append", default=[])
    p.add_argument("--no-render", action="store_true")
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("export-nif", help="write model.npz back to NIF")
    p.add_argument("nif", help="original source NIF")
    p.add_argument("--model", required=True)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_export_nif)

    p = sub.add_parser("apply-recipe",
                       help="apply recipe.json deterministically (no agent)")
    p.add_argument("nif")
    p.add_argument("recipe")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_apply_recipe)

    p = sub.add_parser("verify-recipe", help="re-apply and compare hashes")
    p.add_argument("nif")
    p.add_argument("recipe")
    p.add_argument("--out", default=None)
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_verify_recipe)

    p = sub.add_parser("export-lods", help="write all LOD ratios from a recipe")
    p.add_argument("nif")
    p.add_argument("recipe")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_export_lods)

    p = sub.add_parser("api", help="JSON-lines API for an external agent")
    _add_common(p)
    p.add_argument("--session", required=True)
    p.set_defaults(func=cmd_api)
    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
