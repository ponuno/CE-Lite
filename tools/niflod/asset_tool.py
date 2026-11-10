#!/usr/bin/env python3
"""Batch asset pipeline: scan, profile, candidates, optimize, validate, report.

The AI agent is external. These commands make the deterministic loop usable on a
folder of assets, with recipes applied by hash and a manual-review queue.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

from .agent_api import AgentSession
from .asset_graph import (load_graph, save_graph, scan_assets,
                          summary as graph_summary)
from .profiling import profile_graph, save_profile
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
    models = {}
    textures = {}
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
                if "operations" in recipe and "lods" in recipe:
                    models[sha] = path
                elif "semantic" in recipe and "operations" in recipe:
                    textures[sha] = path
            except Exception:  # noqa: BLE001
                continue
    return models, textures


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
                        hash_files=not args.no_hash)
    save_graph(graph, args.out)
    print(json.dumps(graph_summary(graph), indent=2))
    return 0


def cmd_profile(args):
    graph = (load_graph(args.graph) if args.graph
             else scan_assets(args.inputs, game=args.game or "",
                              hash_files=not args.no_hash))
    profile = load_profile(args.profile)
    report = profile_graph(graph, profile)
    save_profile(report, args.out)
    print(json.dumps({"summary": report["summary"],
                      "totals": report["totals"],
                      "manual_review": len(report["manual_review"])},
                     indent=2))
    return 0


def cmd_candidates(args):
    nifs = _files(args.inputs, (".nif",))[:args.limit]
    os.makedirs(args.out, exist_ok=True)
    results = []
    for path in nifs:
        session_dir = os.path.join(args.out, os.path.splitext(
            os.path.basename(path))[0] + "_session")
        session = AgentSession(path, session_dir, game=args.game or "",
                               profile=args.profile, size=args.size)
        result = session.dispatch({
            "operation": "candidates",
            "ratios": args.ratios,
            "weight_scales": args.scales,
        })
        results.append({"path": path, "result": result})
    _dump(results, os.path.join(args.out, "candidates.json"))
    print(json.dumps({"assets": len(results),
                      "candidates": sum(r["result"].get("count", 0)
                                        for r in results)}, indent=2))
    return 0


def cmd_optimize(args):
    model_recipes, texture_recipes = _recipe_index(args.recipes)
    inputs = _files(args.inputs, (".nif", ".dds", ".png", ".tga"))
    os.makedirs(args.out, exist_ok=True)
    root = args.inputs[0] if args.inputs else ""
    processed = applied = no_recipe = mismatches = 0
    errors = []
    source_bytes = output_bytes = 0
    for path in inputs:
        processed += 1
        from .model import sha256_file
        sha = sha256_file(path)
        rel = os.path.relpath(path, root) if os.path.isdir(root) else \
            os.path.basename(path)
        out_dir = os.path.join(args.out, os.path.dirname(rel))
        try:
            if path.lower().endswith(".nif"):
                recipe = model_recipes.get(sha)
                if not recipe:
                    no_recipe += 1
                    continue
                report = apply_recipe_file(path, recipe, out_dir,
                                           game=args.game or "")
                applied += 1
                source_bytes += os.path.getsize(path)
                output_bytes += report["output"]["bytes"]
            else:
                recipe = texture_recipes.get(sha)
                if not recipe:
                    no_recipe += 1
                    continue
                report = apply_texture_recipe(path, recipe, out_dir,
                                              game=args.game or "")
                applied += 1
                source_bytes += os.path.getsize(path)
                output_bytes += report["output"]["bytes"]
        except Exception as exc:  # noqa: BLE001
            if "does not match recipe" in str(exc):
                mismatches += 1
            else:
                errors.append({"path": path, "error": str(exc)})
    report = {
        "input": os.path.abspath(root) if root else "",
        "recipes": os.path.abspath(args.recipes),
        "processed": processed,
        "applied": applied,
        "no_recipe": no_recipe,
        "hash_mismatches": mismatches,
        "errors": errors,
        "source_bytes": source_bytes,
        "output_bytes": output_bytes,
        "disk_saving": ((1.0 - output_bytes / source_bytes)
                        if source_bytes else 0.0),
    }
    _dump(report, os.path.join(args.out, "optimize_report.json"))
    print(json.dumps(report, indent=2))
    return 0


def cmd_validate(args):
    from .model import sha256_file
    nifs = _files(args.inputs, (".nif",))
    textures = _files(args.inputs, (".dds", ".png", ".tga"))
    output_index = _output_hash_index(args.recipes) if args.recipes else {}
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
        elif args.recipes and not recipe:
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
        elif args.recipes:
            manual.append({"path": path,
                           "reason": "texture hash has no matching recipe"})
        results.append(item)
    report = {"processed": len(results), "validated": len(results),
              "recipe_matches": recipe_matches,
              "failed": len([m for m in manual if "import failed" in
                             m["reason"]]),
              "manual_review": manual, "assets": results}
    _dump(report, os.path.join(args.out, "validation_report.json"))
    print(json.dumps({"processed": len(results),
                      "recipe_matches": recipe_matches,
                      "manual_review": len(manual)}, indent=2))
    return 0


def _html_report(report: dict) -> str:
    # Keep the dashboard dependency-free; it links to viewer/gallery folders.
    def esc(v):
        import html
        return html.escape(str(v), quote=True)
    totals = report.get("profile", {}).get("totals", {})
    cards = [
        ("Models", totals.get("models", 0)),
        ("Triangles", totals.get("triangles", 0)),
        ("Draw calls", totals.get("draw_calls", 0)),
        ("Texture VRAM", f"{totals.get('texture_vram', 0) / 1048576:.2f} MiB"),
        ("Collision tris", totals.get("collision_triangles", 0)),
        ("Manual review", len(report.get("manual_review", []))),
    ]
    card_html = "".join(f"<div class=card><div class=muted>{esc(k)}</div>"
                        f"<div class=big>{esc(v)}</div></div>"
                        for k, v in cards)
    hotspots = report.get("profile", {}).get("hotspots", {})
    rows = []
    for key in ("triangles", "draw_calls", "texture_vram"):
        for item in hotspots.get(key, [])[:5]:
            rows.append(f"<tr><td>{esc(item.get('path'))}</td>"
                        f"<td>{esc(key)}</td><td>{esc(item.get(key, ''))}</td></tr>")
    recs = report.get("recommendations", [])
    rec_html = "".join(f"<li>{esc(r.get('path'))}: {esc(r.get('message'))}</li>"
                       for r in recs[:30])
    manual = report.get("manual_review", [])
    manual_html = "".join(f"<li>{esc(m.get('path'))}: {esc(m.get('reason'))}</li>"
                          for m in manual[:30]) or "<li>none</li>"
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<title>asset-tool report</title><style>
body{{background:#121417;color:#e7edf3;font:14px system-ui;margin:0;padding:24px}}
h1,h2{{margin:0 0 12px}} .muted{{color:#94a3b2;font-size:12px}}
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
<h2>Hotspots</h2><table><tr><th>Asset</th><th>Metric</th><th>Value</th></tr>
{''.join(rows)}</table>
<h2>Recommendations</h2><ul>{rec_html or '<li>none</li>'}</ul>
<h2>Manual review</h2><ul>{manual_html}</ul>
<p><a href="asset_graph.json">asset_graph.json</a> ·
<a href="profile_report.json">profile_report.json</a> ·
<a href="optimize_report.json">optimize_report.json</a> ·
<a href="validation_report.json">validation_report.json</a></p>
</body></html>"""


def cmd_report(args):
    base = args.inputs[0] if args.inputs else "."
    graph_path = os.path.join(base, "asset_graph.json")
    profile_path = os.path.join(base, "profile_report.json")
    optimize_path = os.path.join(base, "optimize_report.json")
    validation_path = os.path.join(base, "validation_report.json")
    report = {}
    for path, key in ((graph_path, "graph"), (profile_path, "profile"),
                      (optimize_path, "optimize"),
                      (validation_path, "validation")):
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as f:
                report[key] = json.load(f)
    if "profile" in report:
        from .profiling import top_recommendations
        report["recommendations"] = top_recommendations(report["profile"])
        report["manual_review"] = report["profile"].get("manual_review", [])
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "report.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    with open(os.path.join(args.out, "index.html"), "w",
              encoding="utf-8") as f:
        f.write(_html_report(report))
    print(json.dumps({"report": os.path.abspath(
        os.path.join(args.out, "index.html")),
        "summary": report.get("profile", {}).get("totals", {})}, indent=2))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(
        prog="asset-tool",
        description="Batch deterministic asset pipeline with recipes.")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scan", help="build asset graph")
    p.add_argument("inputs", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--no-hash", action="store_true")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("profile", help="profile an asset graph/folder")
    p.add_argument("inputs", nargs="*")
    p.add_argument("--graph", default=None)
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--profile", default="static_prop")
    p.add_argument("--no-hash", action="store_true")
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
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
