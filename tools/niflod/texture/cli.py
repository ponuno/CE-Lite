"""`texture-tool` CLI for deterministic texture optimization."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import metrics as tex_metrics
from . import recipes as tex_recipes
from . import resize as tex_resize
from . import text as tex_text
from .api import TextureSession, serve
from .classify import classify
from .deps import build_manifest, find_duplicates, scan_nifs, unused_textures
from .image import (load_texture, load_texture_from_game, save_texture,
                    choose_format, dds_info)
from .lod import export_texture_lods, plan_texture_lods
from .policies import list_profiles, load_policy
from .viewer import build_texture_viewer

TOOL_VERSION = "0.1.0"


def _load(path, game):
    return load_texture(path) if os.path.isfile(path) else load_texture_from_game(path, game)


def _dump(obj, path):
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=2)


def cmd_analyze(args):
    image = _load(args.texture, args.game)
    info = image.to_dict()
    info["classification"] = classify(image)
    if os.path.isfile(args.texture) and args.texture.lower().endswith(".dds"):
        with open(args.texture, "rb") as f:
            info["dds"] = dds_info(f.read())
    else:
        info["dds"] = None
    if args.json:
        print(json.dumps(info, indent=2))
    else:
        print(f"{image.path}: {image.width}x{image.height} {image.source_format}, "
              f"{image.source_bytes} bytes, alpha={image.has_alpha}")
        print(f"semantic: {info['classification']['semantic']} "
              f"({info['classification']['confidence']:.2f})")
        print("evidence: " + "; ".join(info["classification"]["evidence"]))
    return 0


def cmd_classify(args):
    image = _load(args.texture, args.game)
    print(json.dumps(classify(image), indent=2))
    return 0


def cmd_variants(args):
    report = tex_recipes.export_variants(
        args.texture, args.out, ratios=args.ratios,
        semantic=args.semantic or "diffuse", game=args.game,
        fmt=args.format, generate_mipmaps=not args.no_mipmaps)
    for variant in report["variants"]:
        m = variant["metrics"]
        print(f"{variant['ratio']:.3f} -> {variant['resolution']} "
              f"pixel={m['pixel_error']:.4f} ssim={m['ssim']} "
              f"alpha={m['alpha_error']:.4f} vram_save={m['estimated_vram_saving']:.2f}")
    return 0


def cmd_optimize(args):
    session = TextureSession(args.texture, args.out, game=args.game,
                             semantic=args.semantic,
                             preview_size=args.preview_size)
    payload = {"operation": "resize"}
    if args.width and args.height:
        payload.update({"width": args.width, "height": args.height})
    else:
        payload["ratio"] = args.ratio
    payload["filter"] = args.filter
    payload["generate_mipmaps"] = not args.no_mipmaps
    resize = session.dispatch(payload)
    if not resize.get("ok"):
        print(json.dumps(resize, indent=2))
        return 1
    export = session.dispatch({"operation": "export", "format": args.format})
    recipe = None
    if args.recipe:
        recipe = session.dispatch({"operation": "save_recipe",
                                   "output": export["export"]["path"],
                                   "recipe_path": args.recipe})
    print(json.dumps({
        "resolution": resize["resolution"],
        "metrics": {k: resize["metrics"][k] for k in
                    ("pixel_error", "ssim", "psnr", "alpha_error",
                     "normal_angular_error", "estimated_vram_saving",
                     "status")},
        "output": export["export"],
        "previews": resize["previews"],
        "recipe": recipe.get("recipe") if recipe else None,
        "warnings": resize.get("warnings", []),
    }, indent=2))
    return 0 if resize["metrics"]["status"] == "passed" else 1


def cmd_apply(args):
    report = tex_recipes.apply_texture_recipe(args.texture, args.recipe,
                                              args.out, game=args.game)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


def cmd_verify(args):
    report = tex_recipes.verify_texture_recipe(args.texture, args.recipe,
                                               out_dir=args.out,
                                               game=args.game)
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


def cmd_folder(args):
    report = tex_recipes.apply_folder(args.input, args.recipes, args.output,
                                      game=args.game, dry_run=args.dry_run,
                                      backup=args.backup)
    print(json.dumps({k: report[k] for k in
                      ("processed", "planned", "applied", "no_recipe",
                       "hash_mismatches", "disk_saving", "errors")},
                     indent=2))
    return 0


def cmd_deps(args):
    report = scan_nifs(args.nifs, game=args.game,
                       with_metadata=args.metadata)
    if args.duplicates:
        report["duplicate_groups"] = find_duplicates(
            [t["path"] for t in report["textures"]], game=args.game)
    if args.unused_dir:
        referenced = {t["path"] for t in report["textures"]}
        report["unused"] = unused_textures(args.unused_dir, referenced)
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print(f"{len(report['models'])} models, {report['texture_count']} textures")
        for tex in report["textures"]:
            print(f"  {tex['path']}: {len(tex['used_by_models'])} model(s)")
        for group in report.get("duplicate_groups", []):
            print("duplicate: " + ", ".join(item["path"] for item in group))
    return 0


def cmd_manifest(args):
    manifest = build_manifest(args.nif, game=args.game,
                              texture_recipe=args.texture_recipe,
                              model_recipe=args.model_recipe)
    _dump(manifest, args.out)
    print(json.dumps(manifest, indent=2))
    return 0


def cmd_api(args):
    return serve(args.texture, args.session, game=args.game,
                 semantic=args.semantic, preview_size=args.preview_size)


def cmd_text_regions(args):
    image = _load(args.texture, args.game)
    regions = tex_text.detect_text(image.rgba)
    print(json.dumps({"ocr_available": tex_text.ocr_available(),
                      "regions": regions}, indent=2))
    return 0


def cmd_profiles(args):
    for name in list_profiles():
        policy = load_policy(name)
        print(f"{name:12} {policy.get('resize_filter', 'lanczos'):10} "
              f"format={policy.get('preferred_format', 'auto')} "
              f"validation={policy.get('validation', {})}")
    return 0


def cmd_lod_plan(args):
    plan = plan_texture_lods(args.textures, game=args.game,
                             scales=args.ratios)
    _dump(plan, args.out)
    print(json.dumps(plan, indent=2))
    return 0


def cmd_lod_export(args):
    report = export_texture_lods(args.texture, args.out, game=args.game,
                                 scales=args.ratios, semantic=args.semantic)
    print(json.dumps({"source": report["source"],
                      "semantic": report["semantic"],
                      "lods": [{"name": lod["name"],
                                "resolution": lod["resolution"],
                                "status": lod["status"],
                                "bytes": lod["output"]["bytes"]}
                               for lod in report["lods"]]}, indent=2))
    return 0


def cmd_view(args):
    regions = None
    if args.text_regions == "auto":
        image = _load(args.original, args.game)
        regions = tex_text.detect_text(image.rgba)
    elif args.text_regions:
        with open(args.text_regions, "r", encoding="utf-8") as f:
            data = json.load(f)
        regions = data.get("regions", data) if isinstance(data, dict) else data
    result = build_texture_viewer(
        args.original, args.optimized, args.out, game=args.game,
        semantic=args.semantic, text_regions=regions,
        open_browser=args.open)
    print(json.dumps({
        "viewer": result["viewer"],
        "comparison": result["comparison"],
        "semantic": result["semantic"],
        "metrics": {k: result["metrics"].get(k) for k in
                    ("pixel_error", "ssim", "psnr", "alpha_error",
                     "normal_angular_error", "size_saving",
                     "estimated_vram_saving", "status")},
    }, indent=2))
    return 0


def build_parser():
    ap = argparse.ArgumentParser(
        prog="texture-tool",
        description="Deterministic texture analysis/resize/recipe tooling. "
                    "The AI agent is external.")
    ap.add_argument("--version", action="version", version=f"%(prog)s {TOOL_VERSION}")
    sub = ap.add_subparsers(dest="command", required=True)

    p = sub.add_parser("analyze", help="inspect a texture")
    p.add_argument("texture")
    p.add_argument("--game", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_analyze)

    p = sub.add_parser("classify", help="semantic suggestion")
    p.add_argument("texture")
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_classify)

    p = sub.add_parser("variants", help="generate resolution variants")
    p.add_argument("texture")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--semantic", default=None)
    p.add_argument("--ratios", type=float, nargs="*", default=(1.0, 0.75, 0.5, 0.25, 0.125))
    p.add_argument("--format", default="dds", choices=["dds", "png", "tga"])
    p.add_argument("--no-mipmaps", action="store_true")
    p.set_defaults(func=cmd_variants)

    p = sub.add_parser("optimize", help="resize + mipmaps + export + previews")
    p.add_argument("texture")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--semantic", default=None)
    p.add_argument("--width", type=int, default=None)
    p.add_argument("--height", type=int, default=None)
    p.add_argument("--ratio", type=float, default=0.5)
    p.add_argument("--filter", default="auto")
    p.add_argument("--format", default="auto")
    p.add_argument("--no-mipmaps", action="store_true")
    p.add_argument("--preview-size", type=int, default=512)
    p.add_argument("--recipe", default=None)
    p.set_defaults(func=cmd_optimize)

    p = sub.add_parser("apply-recipe", help="apply texture_recipe.json")
    p.add_argument("texture")
    p.add_argument("recipe")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_apply)

    p = sub.add_parser("verify-recipe", help="re-apply and compare hashes")
    p.add_argument("texture")
    p.add_argument("recipe")
    p.add_argument("--out", default=None)
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_verify)

    p = sub.add_parser("apply-folder", help="batch apply recipes")
    p.add_argument("--input", required=True)
    p.add_argument("--recipes", required=True)
    p.add_argument("--output", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--backup", action="store_true")
    p.set_defaults(func=cmd_folder)

    p = sub.add_parser("deps", help="scan NIF->texture dependencies")
    p.add_argument("nifs", nargs="+")
    p.add_argument("--game", default="")
    p.add_argument("--json", action="store_true")
    p.add_argument("--metadata", action="store_true",
                   help="load/classify every referenced texture")
    p.add_argument("--duplicates", action="store_true")
    p.add_argument("--unused-dir", default=None)
    p.set_defaults(func=cmd_deps)

    p = sub.add_parser("manifest", help="write the shared asset manifest")
    p.add_argument("nif")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--texture-recipe", default=None)
    p.add_argument("--model-recipe", default=None)
    p.set_defaults(func=cmd_manifest)

    p = sub.add_parser("text-regions", help="detect text (OCR optional)")
    p.add_argument("texture")
    p.add_argument("--game", default="")
    p.set_defaults(func=cmd_text_regions)

    p = sub.add_parser("profiles", help="list texture policy profiles")
    p.set_defaults(func=cmd_profiles)

    p = sub.add_parser("lod-plan",
                       help="plan linked texture LOD resolutions")
    p.add_argument("textures", nargs="+")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--ratios", type=float, nargs="*", default=None)
    p.set_defaults(func=cmd_lod_plan)

    p = sub.add_parser("lod-export",
                       help="export texture LOD variants")
    p.add_argument("texture")
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--semantic", default=None)
    p.add_argument("--ratios", type=float, nargs="*", default=None)
    p.set_defaults(func=cmd_lod_export)

    p = sub.add_parser("view",
                       help="HTML viewer: original vs optimized texture")
    p.add_argument("original")
    p.add_argument("--optimized", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--semantic", default=None)
    p.add_argument("--text-regions", default=None,
                   help="JSON file with text regions, or 'auto' for OCR")
    p.add_argument("--open", action="store_true")
    p.set_defaults(func=cmd_view)

    p = sub.add_parser("api", help="JSON-lines API for an external agent")
    p.add_argument("texture")
    p.add_argument("--session", required=True)
    p.add_argument("--game", default="")
    p.add_argument("--semantic", default=None)
    p.add_argument("--preview-size", type=int, default=512)
    p.set_defaults(func=cmd_api)
    return ap


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args) or 0)


if __name__ == "__main__":
    raise SystemExit(main())
