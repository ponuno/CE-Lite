#!/usr/bin/env python3
"""Batch asset pipeline: scan, profile, candidates, optimize, validate, report.

The AI agent is external. These commands make the deterministic loop usable on a
folder of assets, with recipes applied by hash and a manual-review queue.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor

from .agent_api import AgentSession
from .asset_graph import (load_graph, save_graph, scan_assets,
                          summary as graph_summary)
from .profiling import profile_graph, save_profile
from .recipe_schema import recipe_kind, validate_recipe
from .recipes import apply_recipe_file, load_profile, verify_recipe
from .texture.recipes import apply_texture_recipe, verify_texture_recipe
from .validator import nif_health


def _files(inputs, exts):
    out = []
    for item in inputs:
        if os.path.isdir(item):
            for root, _dirs, names in os.walk(item):
                for name in names:
                    if name.lower().endswith(exts):
                        out.append(os.path.join(root, name))
        elif os.path.isfile(item) and item.lower().endswith(exts):
            out.append(item)
    return sorted(out)


def _dump(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)


def _recipe_index(recipes_dir: str):
    """Return (model_recipes, texture_recipes, loaded, by_name, invalid)."""
    models = {}
    textures = {}
    loaded = {}
    by_name = {}
    invalid = []
    for root, _dirs, files in os.walk(recipes_dir):
        for name in files:
            if not name.lower().endswith(".json"):
                continue
            path = os.path.join(root, name)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    recipe = json.load(f)
                sha = recipe.get("source_sha256")
                if not sha:
                    continue
                schema = validate_recipe(recipe)
                if schema["errors"]:
                    # Keep it visible to the stale-recipe report, but never
                    # apply a recipe that violates the portable contract.
                    loaded[sha] = recipe
                    invalid.append({"path": path,
                                    "source_sha256": sha,
                                    "errors": schema["errors"]})
                    continue
                kind = recipe_kind(recipe)
                source_name = os.path.basename(
                    str(recipe.get("source") or "")).lower()
                if source_name:
                    by_name[source_name] = path
                if kind == "model":
                    models[sha] = path
                    loaded[sha] = recipe
                else:
                    textures[sha] = path
            except Exception:  # noqa: BLE001
                continue
    return models, textures, loaded, by_name, invalid


def _output_hash_index(recipes_dir: str) -> dict[str, str]:
    """Map recipe.result.output_sha256 -> recipe path."""
    index = {}
    for root, _dirs, files in os.walk(recipes_dir):
        for name in files:
            if not name.lower().endswith(".json"):
                continue
            path = os.path.join(root, name)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    recipe = json.load(f)
                sha = (recipe.get("result") or {}).get("output_sha256")
                if sha:
                    index[sha] = path
            except Exception:  # noqa: BLE001
                continue
    return index


def cmd_scan(args):
    graph = scan_assets(args.inputs, game=args.game or "",
                        hash_files=not args.no_hash,
                        include_bsa=args.include_bsa,
                        hash_bsa=args.hash_bsa,
                        cache_path=args.cache,
                        jobs=args.jobs)
    save_graph(graph, args.out)
    print(json.dumps(graph_summary(graph), indent=2))
    return 0


def cmd_profile(args):
    graph = (load_graph(args.graph) if args.graph
             else scan_assets(args.inputs, game=args.game or "",
                              hash_files=not args.no_hash,
                              include_bsa=args.include_bsa,
                              hash_bsa=args.hash_bsa,
                              cache_path=args.cache,
                              jobs=args.jobs))
    profile = load_profile(args.profile)
    report = profile_graph(graph, profile)
    save_profile(report, args.out)
    print(json.dumps({"summary": report["summary"],
                      "totals": report["totals"],
                      "manual_review": len(report["manual_review"])},
                     indent=2))
    return 0


def generate_candidates(inputs, out, game="", profile="static_prop",
                        ratios=None, scales=None, limit=5, size=384):
    nifs = _files(inputs, (".nif",))[:limit]
    os.makedirs(out, exist_ok=True)
    results = []
    for path in nifs:
        session_dir = os.path.join(out, os.path.splitext(
            os.path.basename(path))[0] + "_session")
        session = AgentSession(path, session_dir, game=game,
                               profile=profile, size=size)
        result = session.dispatch({
            "operation": "candidates",
            "ratios": ratios,
            "weight_scales": scales,
        })
        results.append({"path": path, "result": result})
    _dump(results, os.path.join(out, "candidates.json"))
    return {"assets": len(results),
            "candidates": sum(r["result"].get("count", 0)
                              for r in results)}


def cmd_candidates(args):
    summary = generate_candidates(
        args.inputs, args.out, game=args.game or "", profile=args.profile,
        ratios=args.ratios, scales=args.scales, limit=args.limit,
        size=args.size)
    print(json.dumps(summary, indent=2))
    return 0


def _recipe_accounting(recipe: dict) -> dict:
    result = recipe.get("result") or {}
    return {
        "triangles_before": result.get("triangles_before") or 0,
        "triangles_after": result.get("triangles_after") or 0,
        "source_bytes": result.get("source_bytes") or 0,
        "output_bytes": result.get("output_bytes") or 0,
    }


def _backup_tree(path: str) -> str | None:
    if not os.path.isdir(path):
        return None
    backup = path.rstrip("\\/") + ".bak"
    if os.path.exists(backup):
        shutil.rmtree(backup)
    shutil.copytree(path, backup)
    return backup


def _optimize_one(path: str, rel: str, sha: str, kind: str,
                  recipes: dict, out_dir: str, game: str) -> dict:
    display = rel if not os.path.isabs(rel) else os.path.basename(rel)
    out_path = os.path.join(out_dir, os.path.dirname(display))
    if kind == "model":
        report = apply_recipe_file(path, recipes[sha], out_path, game=game)
    else:
        report = apply_texture_recipe(path, recipes[sha], out_path, game=game)
    return {"path": path, "kind": kind, "status": report.get("status"),
            "output": report.get("output"), "report": report}


def optimize_inputs(inputs, recipes_dir: str, out_dir: str, game: str = "",
                    dry_run: bool = False, backup: bool = False,
                    jobs: int = 1) -> dict:
    """Apply recipes by source hash. No recipe, no change."""
    model_recipes, texture_recipes, loaded, by_name, invalid = _recipe_index(
        recipes_dir)
    recipe_map = {**model_recipes, **texture_recipes}
    invalid_by_sha = {item["source_sha256"]: item for item in invalid}
    files = _files(inputs, (".nif", ".dds", ".png", ".tga"))
    root = inputs[0] if inputs else ""
    from .model import sha256_file
    plan = []
    manual_review = []
    input_shas = set()
    for path in files:
        sha = sha256_file(path)
        input_shas.add(sha)
        if sha in invalid_by_sha:
            manual_review.append({
                "path": path,
                "reason": ("invalid recipe contract: "
                           + "; ".join(invalid_by_sha[sha]["errors"])),
                "recipe": invalid_by_sha[sha]["path"],
            })
            continue
        if sha not in recipe_map:
            if os.path.basename(path).lower() in by_name:
                manual_review.append({
                    "path": path,
                    "reason": ("recipe exists for this asset name but the "
                               "source hash differs; manual review"),
                    "recipe": by_name[os.path.basename(path).lower()],
                })
            continue
        rel = (os.path.relpath(path, root) if os.path.isdir(root)
               else os.path.basename(path))
        kind = "model" if path.lower().endswith(".nif") else "texture"
        plan.append({"path": path, "rel": rel, "sha": sha, "kind": kind})
    stale = []
    for sha, recipe in loaded.items():
        if sha not in input_shas:
            stale.append({
                "recipe": recipe_map.get(sha),
                "asset_id": recipe.get("asset_id"),
                "source": recipe.get("source"),
                "reason": "source asset not found in the scanned inputs",
            })
    backup_path = None
    if backup and not dry_run:
        backup_path = _backup_tree(out_dir)
    results = []
    if dry_run:
        for item in plan:
            results.append({"path": item["path"], "kind": item["kind"],
                            "status": "would_apply"})
    else:
        os.makedirs(out_dir, exist_ok=True)
        recipe_paths = {item["sha"]: recipe_map[item["sha"]]
                        for item in plan}
        jobs = max(1, int(jobs or 1))

        def run(item):
            try:
                return _optimize_one(item["path"], item["rel"], item["sha"],
                                     item["kind"], recipe_paths, out_dir,
                                     game)
            except Exception as exc:  # noqa: BLE001
                mismatch = "does not match recipe" in str(exc)
                return {"path": item["path"], "kind": item["kind"],
                        "status": "hash_mismatch" if mismatch else "error",
                        "error": str(exc), "sha": item["sha"]}

        if jobs > 1 and len(plan) > 1:
            with ThreadPoolExecutor(max_workers=jobs) as executor:
                results = list(executor.map(run, plan))
        else:
            results = [run(item) for item in plan]
    applied = [r for r in results if r["status"] in ("passed", "failed")]
    mismatches = [r for r in results if r["status"] == "hash_mismatch"]
    mismatch_count = (len(mismatches) + len([m for m in manual_review
                                             if "hash differs" in
                                             m["reason"]]))
    failed = [r for r in results if r["status"] == "failed"]
    errors = [r for r in results if r["status"] == "error"]
    for item in failed:
        manual_review.append({"path": item["path"],
                              "reason": "output validation failed; manual review"})
    for item in mismatches:
        manual_review.append({"path": item["path"],
                              "reason": "hash mismatch; manual review"})
    for item in errors:
        manual_review.append({"path": item["path"],
                              "reason": item.get("error", "error")})
    source_bytes = sum(os.path.getsize(r["path"]) for r in applied)
    output_bytes = sum((r.get("output") or {}).get("bytes", 0)
                       for r in applied)
    accounting = {"triangles_before": 0, "triangles_after": 0}
    for item in plan:
        if item["kind"] != "model":
            continue
        result = _recipe_accounting(loaded[item["sha"]])
        accounting["triangles_before"] += result["triangles_before"]
        accounting["triangles_after"] += result["triangles_after"]
    report = {
        "status": ("dry_run" if dry_run else
                   "passed" if not errors and not failed and not mismatch_count
                   else "needs_review"),
        "input": os.path.abspath(root) if root else "",
        "recipes": os.path.abspath(recipes_dir),
        "dry_run": dry_run,
        "backup": backup_path,
        "processed": len(files),
        "planned": len(plan),
        "applied": len(applied),
        "no_recipe": len(files) - len(plan),
        "hash_mismatches": mismatch_count,
        "validation_failed": len(failed),
        "errors": errors,
        "source_bytes": source_bytes,
        "output_bytes": output_bytes,
        "disk_saving": ((1.0 - output_bytes / source_bytes)
                        if source_bytes else 0.0),
        "triangle_saving": (accounting["triangles_before"]
                            - accounting["triangles_after"]),
        "triangles_before": accounting["triangles_before"],
        "triangles_after": accounting["triangles_after"],
        "stale_recipes": stale,
        "manual_review": manual_review,
        "items": results,
    }
    if not dry_run:
        _dump(report, os.path.join(out_dir, "optimize_report.json"))
    return report


def cmd_optimize(args):
    report = optimize_inputs(
        args.inputs, args.recipes, args.out, game=args.game or "",
        dry_run=args.dry_run, backup=args.backup, jobs=args.jobs)
    print(json.dumps(report, indent=2))
    return 0


def validate_inputs(inputs, recipes_dir: str | None, out_dir: str) -> dict:
    from .model import sha256_file
    nifs = _files(inputs, (".nif",))
    textures = _files(inputs, (".dds", ".png", ".tga"))
    output_index = _output_hash_index(recipes_dir) if recipes_dir else {}
    results = []
    manual = []
    recipe_matches = 0
    for path in nifs:
        health = nif_health(path)
        sha = sha256_file(path)
        recipe = output_index.get(sha)
        item = {"path": path, "kind": "model", "health": health,
                "sha256": sha, "recipe": recipe,
                "recipe_match": bool(recipe)}
        if recipe:
            recipe_matches += 1
        if not health.get("ok"):
            manual.append({"path": path, "reason": "NIF import failed"})
        elif recipes_dir and not recipe:
            manual.append({"path": path,
                           "reason": "output hash has no matching recipe"})
        results.append(item)
    for path in textures:
        sha = sha256_file(path)
        recipe = output_index.get(sha)
        item = {"path": path, "kind": "texture", "sha256": sha,
                "recipe": recipe, "recipe_match": bool(recipe),
                "bytes": os.path.getsize(path)}
        if recipe:
            recipe_matches += 1
        elif recipes_dir:
            manual.append({"path": path,
                           "reason": "texture hash has no matching recipe"})
        results.append(item)
    report = {"status": "passed" if not manual else "needs_review",
              "processed": len(results), "validated": len(results),
              "recipe_matches": recipe_matches,
              "failed": len([m for m in manual if "import failed" in
                             m["reason"]]),
              "errors": [m["reason"] for m in manual],
              "manual_review": manual, "assets": results}
    _dump(report, os.path.join(out_dir, "validation_report.json"))
    return report


def cmd_validate(args):
    report = validate_inputs(args.inputs, args.recipes, args.out)
    print(json.dumps({"processed": report["processed"],
                      "recipe_matches": report["recipe_matches"],
                      "manual_review": len(report["manual_review"])},
                     indent=2))
    return 0


def _html_report(report: dict, base: str, out_dir: str) -> str:
    # Keep the dashboard dependency-free; links are relative to out_dir.
    import html

    def esc(v):
        return html.escape(str(v), quote=True)

    def rel(path):
        try:
            return os.path.relpath(path, out_dir).replace("\\", "/")
        except ValueError:
            return path

    def link(path, label=None):
        if not path:
            return ""
        return (f'<a href="{esc(rel(path))}">{esc(label or os.path.basename(path))}'
                f'</a>')

    profile = report.get("profile", {})
    totals = profile.get("totals", {})
    pipeline = report.get("pipeline", {})
    savings = pipeline.get("savings") or {}
    optimize = report.get("optimize", {})
    validation = report.get("validation", {})
    cards = [
        ("Models", totals.get("models", 0)),
        ("Triangles", totals.get("triangles", 0)),
        ("Draw calls", totals.get("draw_calls", 0)),
        ("Texture VRAM", f"{totals.get('texture_vram', 0) / 1048576:.2f} MiB"),
        ("Collision tris", totals.get("collision_triangles", 0)),
        ("Applied recipes", optimize.get("applied", 0)),
        ("Validated", validation.get("validated", 0)),
        ("Manual review", len(report.get("manual_review", []))),
    ]
    card_html = "".join(f"<div class=card><div class=muted>{esc(k)}</div>"
                        f"<div class=big>{esc(v)}</div></div>"
                        for k, v in cards)
    savings_rows = []
    for key in ("triangles", "draw_calls", "texture_vram", "texture_bytes",
                "estimated_streaming_bytes", "collision_triangles"):
        item = savings.get(key)
        if not item:
            continue
        savings_rows.append(
            f"<tr><td>{esc(key)}</td><td>{esc(item.get('before'))}</td>"
            f"<td>{esc(item.get('after'))}</td>"
            f"<td>{esc(item.get('saved'))}</td>"
            f"<td>{float(item.get('ratio') or 0) * 100:.1f}%</td></tr>")
    hotspots = profile.get("hotspots", {})
    hotspot_rows = []
    for key in ("triangles", "draw_calls", "texture_vram", "collision"):
        for item in hotspots.get(key, [])[:5]:
            hotspot_rows.append(
                f"<tr><td>{esc(item.get('path'))}</td><td>{esc(key)}</td>"
                f"<td>{esc(item.get(key, ''))}</td></tr>")
    asset_rows = []
    for asset in (profile.get("assets") or [])[:25]:
        issues = "; ".join(issue.get("message", "")
                           for issue in asset.get("issues", [])[:3])
        asset_rows.append(
            f"<tr><td>{esc(asset.get('path'))}</td>"
            f"<td>{esc(asset.get('triangles'))}</td>"
            f"<td>{esc(asset.get('draw_calls'))}</td>"
            f"<td>{esc(asset.get('texture_vram'))}</td>"
            f"<td>{esc(asset.get('collision_triangles'))}</td>"
            f"<td>{esc(issues or '-')}</td></tr>")
    candidates = report.get("candidates") or []
    candidate_html = "".join(
        f"<li>{esc(item.get('path'))}: "
        f"{esc((item.get('result') or {}).get('count', 0))} candidates "
        f"({link(os.path.join(base, 'candidates', 'candidates.json'), 'index')})"
        f"</li>" for item in candidates[:20]) or "<li>none</li>"
    recs = report.get("recommendations", [])
    rec_html = "".join(f"<li>{esc(r.get('path'))}: {esc(r.get('message'))}</li>"
                       for r in recs[:30]) or "<li>none</li>"
    manual = report.get("manual_review", [])
    manual_html = "".join(f"<li>{esc(m.get('path'))}: {esc(m.get('reason'))}</li>"
                          for m in manual[:50]) or "<li>none</li>"
    artifacts = [
        (os.path.join(base, "asset_graph.json"), "asset_graph.json"),
        (os.path.join(base, "profile_report.json"), "profile_report.json"),
        (os.path.join(base, "profile_optimized.json"), "profile_optimized.json"),
        (os.path.join(base, "pipeline_report.json"), "pipeline_report.json"),
        (os.path.join(base, "optimize_report.json"), "optimize_report.json"),
        (os.path.join(base, "validation", "validation_report.json"),
         "validation_report.json"),
        (os.path.join(out_dir, "report.json"), "report.json"),
    ]
    artifact_html = " · ".join(link(path, label) for path, label in artifacts
                               if os.path.isfile(path)) or "none"
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>asset-tool report</title><style>
body{{background:#121417;color:#e7edf3;font:14px system-ui;margin:0;padding:24px}}
h1,h2{{margin:22px 0 10px}} .muted{{color:#94a3b2;font-size:12px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));
gap:12px;margin:14px 0}} .card{{background:#1a1e23;border:1px solid #2c343d;
border-radius:10px;padding:12px}} .big{{font-size:22px;font-weight:650}}
table{{width:100%;border-collapse:collapse;margin:8px 0 18px}}
th,td{{text-align:left;padding:5px 8px;border-bottom:1px solid #2c343d;font-size:13px}}
th{{color:#94a3b2}} a{{color:#63b3ed}} code{{background:#0d1116;padding:2px 5px}}
</style></head><body>
<h1>asset-tool report</h1>
<div class="muted">Generated by the deterministic pipeline; AI decisions are separate.</div>
<div class="cards">{card_html}</div>
<h2>Savings</h2>
<table><tr><th>Metric</th><th>Before</th><th>After</th><th>Saved</th>
<th>Ratio</th></tr>{''.join(savings_rows) or '<tr><td colspan=5>no optimized outputs</td></tr>'}</table>
<h2>Hotspots</h2><table><tr><th>Asset</th><th>Metric</th><th>Value</th></tr>
{''.join(hotspot_rows) or '<tr><td colspan=3>none</td></tr>'}</table>
<h2>Assets</h2><table><tr><th>Asset</th><th>Triangles</th><th>Draw calls</th>
<th>Texture VRAM</th><th>Collision tris</th><th>Issues</th></tr>
{''.join(asset_rows) or '<tr><td colspan=6>none</td></tr>'}</table>
<h2>Candidates</h2><ul>{candidate_html}</ul>
<h2>Recommendations</h2><ul>{rec_html}</ul>
<h2>Manual review</h2><ul>{manual_html}</ul>
<h2>Artifacts</h2><p>{artifact_html}</p>
</body></html>"""


def build_report(base: str, out: str) -> dict:
    graph_path = os.path.join(base, "asset_graph.json")
    profile_path = os.path.join(base, "profile_report.json")
    optimize_path = os.path.join(base, "optimize_report.json")
    validation_path = os.path.join(base, "validation_report.json")
    pipeline_path = os.path.join(base, "pipeline_report.json")
    candidates_path = os.path.join(base, "candidates", "candidates.json")
    report = {}
    for path, key in ((graph_path, "graph"), (profile_path, "profile"),
                      (optimize_path, "optimize"),
                      (validation_path, "validation"),
                      (pipeline_path, "pipeline"),
                      (candidates_path, "candidates")):
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                report[key] = json.load(f)
    if "profile" in report:
        from .profiling import top_recommendations
        report["recommendations"] = top_recommendations(report["profile"])
        report["manual_review"] = report["profile"].get("manual_review", [])
    manual = list(report.get("manual_review", []))
    for key in ("optimize", "validation"):
        for item in report.get(key, {}).get("manual_review", []):
            if item not in manual:
                manual.append(item)
    report["manual_review"] = manual
    os.makedirs(out, exist_ok=True)
    with open(os.path.join(out, "report.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    with open(os.path.join(out, "index.html"), "w",
              encoding="utf-8") as f:
        f.write(_html_report(report, base, out))
    return report


def cmd_report(args):
    base = args.inputs[0] if args.inputs else "."
    report = build_report(base, args.out)
    print(json.dumps({"report": os.path.abspath(
        os.path.join(args.out, "index.html")),
        "summary": report.get("profile", {}).get("totals", {})}, indent=2))
    return 0


def cmd_pipeline(args):
    from .pipeline import run_pipeline
    report = run_pipeline(
        args.inputs, args.out, game=args.game or "",
        profile=args.profile, include_bsa=args.include_bsa,
        hash_bsa=args.hash_bsa, hash_files=not args.no_hash,
        jobs=args.jobs, recipes_dir=args.recipes, limit=args.limit,
        ratios=args.ratios, scales=args.scales, size=args.size,
        skip_candidates=args.skip_candidates, dry_run=args.dry_run,
        backup=args.backup, use_cache=not args.no_cache)
    print(json.dumps({
        "out": report["out"],
        "graph": report["graph"],
        "stages": {name: stage.get("status")
                   for name, stage in report["stages"].items()},
        "manual_review": len(report["manual_review"]),
        "report": report["artifacts"]["report"],
    }, indent=2))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(
        prog="asset-tool",
        description="Batch deterministic asset pipeline with recipes.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scan", help="build asset graph")
    p.add_argument("inputs", nargs="*")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--no-hash", action="store_true")
    p.add_argument("--include-bsa", action="store_true",
                   help="index NIF/DDS/KF entries from game BSA archives")
    p.add_argument("--hash-bsa", action="store_true",
                   help="hash BSA entries too (slow; off by default)")
    p.add_argument("--cache", default=None,
                   help="mtime+size graph cache JSON")
    p.add_argument("--jobs", type=int, default=1)
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("profile", help="profile an asset graph/folder")
    p.add_argument("inputs", nargs="*")
    p.add_argument("--graph", default=None)
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--profile", default="static_prop")
    p.add_argument("--no-hash", action="store_true")
    p.add_argument("--include-bsa", action="store_true")
    p.add_argument("--hash-bsa", action="store_true")
    p.add_argument("--cache", default=None)
    p.add_argument("--jobs", type=int, default=1)
    p.set_defaults(func=cmd_profile)

    p = sub.add_parser("generate-candidates",
                       help="generate candidate models for an external agent")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--profile", default="static_prop")
    p.add_argument("--ratios", type=float, nargs="*", default=None)
    p.add_argument("--scales", type=float, nargs="*", default=None)
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--size", type=int, default=384)
    p.set_defaults(func=cmd_candidates)

    p = sub.add_parser("optimize", help="apply recipes by source hash")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--recipes", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--dry-run", action="store_true",
                   help="report recipe matches without writing anything")
    p.add_argument("--backup", action="store_true",
                   help="copy the existing output tree to <out>.bak first")
    p.add_argument("--jobs", type=int, default=1)
    p.set_defaults(func=cmd_optimize)

    p = sub.add_parser("validate", help="validate output assets")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--recipes", default=None)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("report", help="build report.json/index.html")
    p.add_argument("inputs", nargs="*")
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_report)

    p = sub.add_parser("pipeline", help="scan -> profile -> candidates -> "
                                       "optimize -> validate -> report")
    p.add_argument("inputs", nargs="*")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--profile", default="static_prop")
    p.add_argument("--include-bsa", action="store_true")
    p.add_argument("--hash-bsa", action="store_true")
    p.add_argument("--no-hash", action="store_true")
    p.add_argument("--jobs", type=int, default=1)
    p.add_argument("--recipes", default=None)
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--ratios", type=float, nargs="*", default=None)
    p.add_argument("--scales", type=float, nargs="*", default=None)
    p.add_argument("--size", type=int, default=384)
    p.add_argument("--skip-candidates", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--backup", action="store_true")
    p.add_argument("--no-cache", action="store_true")
    p.set_defaults(func=cmd_pipeline)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
