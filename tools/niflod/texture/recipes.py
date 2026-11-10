"""Texture recipes: deterministic apply/verify/variants/batch."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import struct

import numpy as np

from .. import RECIPE_VERSION, TOOL_VERSION
from ..recipe_schema import (RecipeSchemaError, normalize_review,
                             validate_recipe)
from . import metrics as tex_metrics
from . import resize as tex_resize
from . import text as tex_text
from .image import (TextureImage, choose_format, load_texture,
                    load_texture_from_game, save_texture)

TEXTURE_RECIPE_VERSION = RECIPE_VERSION
TEXTURE_TOOL_VERSION = TOOL_VERSION


class TextureRecipeError(Exception):
    pass


class TextureRecipeMismatch(TextureRecipeError):
    pass


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _asset_id(path: str, sha: str) -> str:
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in stem)
    return f"{safe}_{sha[:8]}"


def _normalized_operations(operations: list[dict]) -> list[dict]:
    out = []
    for op in operations:
        item = dict(op)
        item.setdefault("type", "unknown")
        out.append(item)
    return out


def normalized_texture_hash(rgba) -> str:
    """Stable hash of the decoded RGBA image, independent of file format."""
    data = np.ascontiguousarray(rgba, dtype=np.uint8)
    h = hashlib.sha256()
    h.update(b"RGBA8")
    h.update(struct.pack("<II", int(data.shape[1]), int(data.shape[0])))
    h.update(data.tobytes())
    return h.hexdigest()


def make_texture_recipe(image: TextureImage, semantic: str,
                        operations: list[dict], metrics: dict,
                        text_regions: list[dict] | None = None,
                        review: dict | None = None,
                        limits: dict | None = None,
                        output_sha256: str = "") -> dict:
    normalized = normalized_texture_hash(image.rgba)
    return {
        "kind": "texture",
        "recipe_version": TEXTURE_RECIPE_VERSION,
        "asset_id": _asset_id(image.path, image.source_sha256),
        "source": os.path.basename(image.path),
        "source_sha256": image.source_sha256,
        "normalized_asset_hash": normalized,
        "normalized_texture_hash": normalized,
        "tool_version": TEXTURE_TOOL_VERSION,
        "semantic": semantic,
        "source_resolution": [image.width, image.height],
        "source_format": image.source_format,
        "operations": _normalized_operations(operations),
        "text_regions": text_regions or [],
        "validation": limits or {
            "max_pixel_error": 0.04,
            "max_alpha_error": 0.01,
            "max_normal_error": 0.08,
            "min_ssim": 0.85,
            "min_ocr_confidence": 0.85,
            "max_vram_increase": 0,
        },
        "result": {
            "output_sha256": output_sha256,
            "source_bytes": image.source_bytes,
            "output_bytes": metrics.get("optimized_size", 0),
            "status": metrics.get("status", "pending"),
            **{k: metrics.get(k) for k in (
                "pixel_error", "ssim", "psnr", "alpha_error",
                "normal_angular_error", "estimated_vram_saving")},
        },
        "review": normalize_review(review),
    }


def _output_extension(source: TextureImage, recipe: dict, requested: str | None) -> str:
    if requested:
        requested = requested.lower().lstrip(".")
        if requested in ("dds", "png", "tga"):
            return "." + requested
    ext = os.path.splitext(source.path)[1].lower()
    return ext if ext in (".dds", ".png", ".tga") else ".dds"


def _apply_operations(image: TextureImage, operations: list[dict],
                      semantic: str, text_regions: list[dict]):
    current = image.rgba.copy()
    widths = [image.width]
    heights = [image.height]
    warnings = []
    levels = None
    output_format = None
    for op in operations:
        kind = op.get("type")
        if kind == "resize":
            width = op.get("width")
            height = op.get("height")
            ratio = op.get("ratio")
            if width is None or height is None:
                if ratio is None:
                    warnings.append("resize without width/height/ratio")
                    continue
                width, height = tex_resize.fit_dimensions(
                    image.width, image.height, float(ratio),
                    int(op.get("align", 4)))
            current, warn = tex_resize.resize(
                TextureImage(path=image.path, rgba=current,
                             source_format=image.source_format),
                int(width), int(height), semantic=op.get("semantic", semantic),
                text_regions=text_regions,
                filter_name=op.get("filter", "auto"))
            warnings.extend(warn)
            widths.append(current.shape[1]); heights.append(current.shape[0])
        elif kind == "generate_mipmaps":
            levels, stats = tex_resize.generate_mipmaps(
                current, semantic=op.get("semantic", semantic),
                min_size=int(op.get("min_size", 4)))
            op["stats"] = stats
        elif kind == "compress":
            output_format = op.get("format") or op.get("codec")
        elif kind in ("alpha", "channel_pack", "atlas"):
            warnings.append(f"{kind} operation is recorded but not applied in v1")
        else:
            warnings.append(f"unknown operation {kind!r}")
    if levels is None:
        levels = [current]
    return current, levels, output_format, warnings


def apply_texture_recipe(source_path: str, recipe_path: str, out_dir: str,
                         game: str = "", output_format: str | None = None,
                         write_copy: bool = True) -> dict:
    with open(recipe_path, "r", encoding="utf-8") as f:
        recipe = json.load(f)
    schema = validate_recipe(recipe, kind="texture")
    if schema["errors"]:
        raise RecipeSchemaError(
            "invalid texture recipe: " + "; ".join(schema["errors"]))
    if recipe.get("source_sha256"):
        actual = _sha256_file(source_path) if os.path.isfile(source_path) \
            else load_texture_from_game(source_path, game).source_sha256
        if actual != recipe["source_sha256"]:
            raise TextureRecipeMismatch(
                "Source texture does not match recipe.\n"
                "Manual review or AI re-analysis required.")
    image = (load_texture(source_path) if os.path.isfile(source_path)
             else load_texture_from_game(source_path, game))
    semantic = recipe.get("semantic", "diffuse")
    text_regions = recipe.get("text_regions") or []
    current, levels, recipe_format, warnings = _apply_operations(
        image, recipe.get("operations", []), semantic, text_regions)
    warnings = list(schema["warnings"]) + warnings
    optimize_format = output_format or recipe_format or "auto"
    ext = _output_extension(image, recipe, recipe.get("output_extension"))
    stem = os.path.splitext(os.path.basename(source_path))[0]
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir,
                            f"{stem}_{current.shape[1]}x{current.shape[0]}{ext}")
    written = save_texture(
        TextureImage(path=image.path, rgba=current,
                     source_format=image.source_format),
        out_path, fmt=optimize_format, mipmaps=levels)
    out_bytes = os.path.getsize(out_path)
    # Measure what the game will actually read, not just the RGBA buffer.
    try:
        decoded = load_texture(out_path)
        quality_rgba = decoded.rgba
        output_mips = max(1, decoded.mip_count)
    except Exception:  # noqa: BLE001 - PNG/TGA or unsupported DDS
        quality_rgba = current
        output_mips = len(levels)
    text_report = (tex_text.compare_regions(image.rgba, quality_rgba, text_regions)
                   if text_regions else None)
    metrics = tex_metrics.compare(
        image.rgba, quality_rgba, semantic=semantic, text_regions=text_regions,
        source_bytes=image.source_bytes, output_bytes=out_bytes,
        source_mips=max(1, image.mip_count), output_mips=output_mips,
        text_report=text_report)
    acceptance = tex_metrics.acceptance(metrics, recipe.get("validation"))
    metrics["status"] = acceptance["status"]
    metrics["acceptance"] = acceptance
    if write_copy:
        shutil.copyfile(recipe_path, os.path.join(out_dir, "texture_recipe.json"))
    report = {
        "status": "passed" if acceptance["status"] == "passed" else "failed",
        "recipe_id": recipe.get("asset_id"),
        "source_match": True,
        "output_match": None,
        "output": written,
        "output_sha256": _sha256_file(out_path),
        "metrics": metrics,
        "errors": acceptance.get("errors", []),
        "criteria": acceptance,
        "warnings": warnings + ([text_report.get("status")]
                                if text_report else []),
        "semantic": semantic,
    }
    expected = (recipe.get("result") or {}).get("output_sha256")
    if expected:
        report["output_match"] = report["output_sha256"] == expected
        if not report["output_match"]:
            report["warnings"].append(
                "Output hash differs from the recipe; revalidation recommended.")
    with open(os.path.join(out_dir, "texture_report.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return report


def verify_texture_recipe(source_path: str, recipe_path: str,
                          out_dir: str | None = None,
                          game: str = "") -> dict:
    import tempfile
    with open(recipe_path, "r", encoding="utf-8") as f:
        recipe = json.load(f)
    result = {"status": "failed", "recipe_id": recipe.get("asset_id"),
              "source_match": False, "output_match": None,
              "errors": [], "warnings": []}
    try:
        schema = validate_recipe(recipe, kind="texture")
        if schema["errors"]:
            raise RecipeSchemaError(
                "invalid texture recipe: " + "; ".join(schema["errors"]))
        result["warnings"].extend(schema["warnings"])
        actual = _sha256_file(source_path) if os.path.isfile(source_path) \
            else load_texture_from_game(source_path, game).source_sha256
        result["source_match"] = actual == recipe.get("source_sha256")
        if not result["source_match"]:
            raise TextureRecipeMismatch(
                "Source texture does not match recipe.\n"
                "Manual review or AI re-analysis required.")
        out_dir = out_dir or tempfile.mkdtemp(prefix="niflod-tex-verify-")
        report = apply_texture_recipe(source_path, recipe_path, out_dir,
                                      game=game, write_copy=False)
        result["output_sha256"] = report["output_sha256"]
        result["output_match"] = report.get("output_match")
        result["metrics"] = report["metrics"]
        result["status"] = ("passed"
                            if report["metrics"]["status"] == "passed"
                            and result["output_match"] is not False
                            else "failed")
        result["errors"] = report.get("errors", [])
        result["warnings"] = report["warnings"]
    except TextureRecipeMismatch as exc:
        result["error"] = str(exc)
        result["errors"].append(str(exc))
    except Exception as exc:  # noqa: BLE001
        result["error"] = str(exc)
        result["errors"].append(str(exc))
    return result


def export_variants(source_path: str, out_dir: str, ratios=(1.0, 0.75, 0.5, 0.25, 0.125),
                    semantic: str = "diffuse", text_regions: list[dict] | None = None,
                    game: str = "", fmt: str = "dds",
                    generate_mipmaps: bool = True) -> dict:
    image = (load_texture(source_path) if os.path.isfile(source_path)
             else load_texture_from_game(source_path, game))
    text_regions = text_regions or []
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(source_path))[0]
    variants = []
    for ratio in ratios:
        width, height = tex_resize.fit_dimensions(image.width, image.height,
                                                  float(ratio), 4)
        current, warnings = tex_resize.resize(image, width, height,
                                              semantic=semantic,
                                              text_regions=text_regions)
        levels, mip_stats = (tex_resize.generate_mipmaps(current, semantic)
                             if generate_mipmaps else ([current], []))
        out_path = os.path.join(out_dir, f"{stem}_{width}x{height}.{fmt}")
        written = save_texture(
            TextureImage(path=image.path, rgba=current,
                         source_format=image.source_format),
            out_path, fmt=("auto" if fmt == "dds" else "rgba"), mipmaps=levels)
        try:
            decoded = load_texture(out_path)
            quality_rgba = decoded.rgba
            output_mips = max(1, decoded.mip_count)
        except Exception:  # noqa: BLE001
            quality_rgba = current
            output_mips = len(levels)
        text_report = (tex_text.compare_regions(image.rgba, quality_rgba, text_regions)
                       if text_regions else None)
        metrics = tex_metrics.compare(
            image.rgba, quality_rgba, semantic, text_regions,
            image.source_bytes, written["bytes"], image.mip_count, output_mips,
            text_report)
        acceptance = tex_metrics.acceptance(metrics)
        metrics["status"] = acceptance["status"]
        metrics["acceptance"] = acceptance
        variants.append({
            "ratio": ratio, "resolution": [width, height],
            "output": written, "metrics": metrics,
            "mipmaps": mip_stats, "warnings": warnings,
        })
    report = {"source": os.path.abspath(source_path),
              "semantic": semantic, "variants": variants}
    with open(os.path.join(out_dir, "texture_variants.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return report


def _recipe_index(recipes_dir: str) -> tuple[dict[str, str], dict[str, str]]:
    by_sha = {}
    by_stem = {}
    for root, _dirs, files in os.walk(recipes_dir):
        for name in files:
            if not name.lower().endswith(".json"):
                continue
            path = os.path.join(root, name)
            try:
                with open(path, "r", encoding="utf-8") as f:
                    recipe = json.load(f)
                sha = recipe.get("source_sha256")
                if sha:
                    by_sha[sha] = path
                source = recipe.get("source")
                if source:
                    by_stem[os.path.splitext(os.path.basename(source))[0].lower()] = path
            except Exception:  # noqa: BLE001
                continue
    return by_sha, by_stem


def apply_folder(input_dir: str, recipes_dir: str, out_dir: str,
                 game: str = "", dry_run: bool = False,
                 backup: bool = False) -> dict:
    by_sha, by_stem = _recipe_index(recipes_dir)
    out_abs = os.path.abspath(out_dir)
    backup_path = None
    if backup and not dry_run and os.path.isdir(out_dir):
        backup_path = out_dir.rstrip("\\/") + ".bak"
        if os.path.exists(backup_path):
            shutil.rmtree(backup_path)
        shutil.copytree(out_dir, backup_path)
    if not dry_run:
        os.makedirs(out_dir, exist_ok=True)
    processed = 0
    applied = 0
    planned = 0
    no_recipe = 0
    mismatches = 0
    errors = []
    source_bytes = 0
    output_bytes = 0
    items = []
    for root, _dirs, files in os.walk(input_dir):
        if os.path.abspath(root) == out_abs or \
                os.path.abspath(root).startswith(out_abs + os.sep):
            continue
        for name in files:
            if not name.lower().endswith((".dds", ".png", ".tga")):
                continue
            processed += 1
            path = os.path.join(root, name)
            sha = _sha256_file(path)
            recipe = by_sha.get(sha)
            if not recipe:
                stem = os.path.splitext(name)[0].lower()
                if stem in by_stem:
                    mismatches += 1
                    items.append({"path": path, "status": "hash_mismatch",
                                  "recipe": by_stem[stem]})
                else:
                    no_recipe += 1
                    items.append({"path": path, "status": "no_recipe"})
                continue
            if dry_run:
                planned += 1
                items.append({"path": path, "status": "would_apply",
                              "recipe": recipe})
                continue
            try:
                report = apply_texture_recipe(path, recipe, out_dir,
                                              game=game, write_copy=False)
                applied += 1
                source_bytes += os.path.getsize(path)
                output_bytes += report["output"]["bytes"]
                items.append({"path": path, "status": report["status"],
                              "recipe": recipe})
            except TextureRecipeMismatch:
                mismatches += 1
                items.append({"path": path, "status": "hash_mismatch"})
            except Exception as exc:  # noqa: BLE001
                errors.append({"path": path, "error": str(exc)})
    failed = len([item for item in items
                  if item.get("status") == "failed"])
    report = {
        "status": ("dry_run" if dry_run else
                   "passed" if not errors and not mismatches and not failed
                   else "needs_review"),
        "processed": processed,
        "planned": planned,
        "applied": applied,
        "dry_run": dry_run,
        "backup": backup_path,
        "no_recipe": no_recipe,
        "hash_mismatches": mismatches,
        "validation_failed": failed,
        "errors": errors,
        "source_bytes": source_bytes,
        "output_bytes": output_bytes,
        "disk_saving": (1.0 - output_bytes / source_bytes) if source_bytes else 0.0,
        "items": items,
    }
    if not dry_run:
        with open(os.path.join(out_dir, "batch_report.json"), "w",
                  encoding="utf-8") as f:
            json.dump(report, f, indent=2)
    return report
