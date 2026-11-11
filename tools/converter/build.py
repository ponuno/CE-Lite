"""Transactional build: resolve -> graph -> plan -> apply/fallback -> overlay.

Every write goes to a temporary sibling directory and is renamed into place only
after the overlay manifest and report exist.  A failed build never replaces a
previous build directory and never edits a source asset.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import shutil
import sys

from . import CONVERTER_VERSION
from .cache import ContentCache
from .graph import build_graph, summary as graph_summary
from .overlay import OverlayWriter
from .plan import make_plan
from .profiles import get_profile
from .recipe_pack import load_pack
from .util import (dump_json, load_json, safe_join, sha256_file,
                   sha256_json, within)
from .vfs import resolve_layers

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)


def _now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat(
        timespec="seconds")


def _safe_build_name(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError("build id must be non-empty")
    if text in (".", "..") or any(char in '<>:"/\\|?*' for char in text):
        raise ValueError(f"invalid build id: {value!r}")
    return text


def _build_id(resolved: dict, plan: dict, profile: str, target: dict,
              pack) -> str:
    payload = {
        "vfs": resolved.get("signature"),
        "plan": plan.get("plan_hash"),
        "profile": profile,
        "target": target,
        "converter_version": CONVERTER_VERSION,
        "pack_index": pack.computed_index_hash,
    }
    return "build-" + sha256_json(payload)[:12]


def _relative_recipe_map(pack) -> dict[str, object]:
    return {entry.relative_path: entry for entry in pack.entries}


def _cache_key(kind: str, source_sha: str, recipe_sha: str,
               tool_version: str, *extra: str) -> str:
    value = {
        "type": kind,
        "source_sha256": source_sha,
        "recipe_sha256": recipe_sha,
        "tool_version": tool_version,
        "converter_version": CONVERTER_VERSION,
    }
    if extra:
        value["extra"] = list(extra)
    return sha256_json(value)


def _write_recipe_copy(recipe_dir: str, kind: str, source_sha: str,
                       recipe: dict) -> str:
    folder = os.path.join(recipe_dir, kind)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{source_sha}.json")
    dump_json(recipe, path, sort_keys=True)
    return path


def _apply_model_recipe(source: str, entry, out_dir: str, game: str,
                        cache: ContentCache) -> dict:
    from niflod import TOOL_VERSION
    from niflod.recipes import apply_recipe_file

    key = _cache_key("model_recipe", entry.source_sha256,
                     entry.content_sha256, TOOL_VERSION)
    candidate = os.path.join(out_dir, os.path.basename(source))
    cached = cache.lookup(key, candidate)
    if cached:
        return {
            "status": "passed",
            "output": candidate,
            "output_sha256": cached.get("output_sha256", ""),
            "output_bytes": cached.get("output_bytes", 0),
            "validation": cached.get("validation") or {"status": "passed"},
            "recipe": entry.recipe,
            "recipe_path": entry.path,
            "cache": "hit",
        }
    report = apply_recipe_file(source, entry.path, out_dir, game=game)
    output = report.get("output") or {}
    output_path = (output.get("output") if isinstance(output, dict) else None)
    if not output_path:
        # export_model returns a dict with ``output``; keep a deterministic
        # fallback for older report shapes.
        possible = os.path.join(out_dir, os.path.basename(source))
        output_path = possible if os.path.isfile(possible) else None
    if report.get("status") != "passed" or not output_path or \
            not os.path.isfile(output_path):
        return {
            "status": "validation_failed",
            "output": output_path,
            "errors": report.get("errors") or ["model export failed"],
            "validation": report.get("export_validation") or {},
            "recipe": entry.recipe,
            "recipe_path": entry.path,
            "cache": "miss",
        }
    if report.get("output_match") is False:
        return {
            "status": "needs_review",
            "output": output_path,
            "reason": ("recipe output hash differs from the re-applied "
                       "output; revalidation required"),
            "validation": report.get("export_validation") or {},
            "recipe": entry.recipe,
            "recipe_path": entry.path,
            "cache": "miss",
        }
    output_sha = sha256_file(output_path)
    meta = {
        "recipe_sha256": entry.content_sha256,
        "validation": report.get("export_validation") or {"status": "passed"},
        "output_sha256": output_sha,
        "recipe": entry.recipe,
    }
    cache.store(key, output_path, meta)
    return {
        "status": "passed",
        "output": output_path,
        "output_sha256": output_sha,
        "output_bytes": os.path.getsize(output_path),
        "validation": meta["validation"],
        "recipe": entry.recipe,
        "recipe_path": entry.path,
        "cache": "miss",
    }


def _texture_recipe_path(entry, extension: str, out_dir: str) -> str:
    """Return a recipe whose output container matches the source file.

    Authored recipes may request a portable ``.png`` preview, but an overlay
    can only replace a source file with the same extension.  Re-encode into
    the source container instead of failing the asset; the authored recipe is
    left untouched and the derived copy is what gets recorded in the build.
    """
    wanted = (extension or ".dds").lower().lstrip(".")
    current = str(entry.recipe.get("output_extension") or "").lower().lstrip(".")
    if not current or current == wanted:
        return entry.path
    recipe = json.loads(json.dumps(entry.recipe))
    recipe["output_extension"] = "." + wanted
    os.makedirs(out_dir, exist_ok=True)
    target = os.path.join(out_dir, "_converter_recipe" + extension + ".json")
    dump_json(recipe, target, sort_keys=True)
    return target


def _stored_texture_recipe(recipe: dict, extension: str, output_path: str,
                           output_sha: str) -> dict:
    value = json.loads(json.dumps(recipe))
    value["output_extension"] = extension
    result = dict(value.get("result") or {})
    result["output_sha256"] = output_sha
    result["output_bytes"] = os.path.getsize(output_path)
    result["status"] = "passed"
    value["result"] = result
    return value


def _apply_texture_recipe(source: str, entry, out_dir: str, game: str,
                          cache: ContentCache) -> dict:
    from niflod import TOOL_VERSION
    from niflod.texture.recipes import apply_texture_recipe

    extension = os.path.splitext(source)[1].lower() or ".dds"
    key = _cache_key("texture_recipe", entry.source_sha256,
                     entry.content_sha256, TOOL_VERSION, extension)
    candidate = os.path.join(out_dir, "texture" + extension)
    cached = cache.lookup(key, candidate)
    if cached:
        return {
            "status": "passed",
            "output": candidate,
            "output_sha256": cached.get("output_sha256", ""),
            "output_bytes": cached.get("output_bytes", 0),
            "validation": cached.get("validation") or {"status": "passed"},
            "recipe": cached.get("recipe") or entry.recipe,
            "recipe_path": entry.path,
            "cache": "hit",
        }
    recipe_path = _texture_recipe_path(entry, extension, out_dir)
    report = apply_texture_recipe(source, recipe_path, out_dir, game=game,
                                  write_copy=False)
    output = report.get("output") or {}
    output_path = output.get("path") if isinstance(output, dict) else None
    if report.get("status") != "passed" or not output_path or \
            not os.path.isfile(output_path):
        return {
            "status": "validation_failed",
            "output": output_path,
            "errors": report.get("errors") or ["texture validation failed"],
            "validation": report.get("metrics") or {},
            "recipe": entry.recipe,
            "recipe_path": entry.path,
            "cache": "miss",
        }
    output_sha = sha256_file(output_path)
    recipe = _stored_texture_recipe(entry.recipe, extension, output_path,
                                    output_sha)
    meta = {
        "recipe_sha256": entry.content_sha256,
        "validation": report.get("metrics") or {"status": "passed"},
        "output_sha256": output_sha,
        "recipe": recipe,
    }
    cache.store(key, output_path, meta)
    return {
        "status": "passed",
        "output": output_path,
        "output_sha256": output_sha,
        "output_bytes": os.path.getsize(output_path),
        "validation": meta["validation"],
        "recipe": recipe,
        "recipe_path": entry.path,
        "cache": "miss",
    }


def _limits(profile: dict):
    from niflod.validator import ValidationLimits
    validation = profile.get("validation") or {}
    return ValidationLimits(
        max_silhouette_error=float(
            validation.get("max_silhouette_error", 0.03)),
        max_normal_error=float(validation.get("max_normal_error", 0.08)),
        max_uv_error=float(validation.get("max_uv_error", 0.001)),
        max_material_changes=int(validation.get("max_material_changes", 0)),
        max_bbox_error=float(validation.get("max_bbox_error", 0.005)),
        max_hole_edges=int(validation.get("max_hole_edges", 0)),
        min_triangle_reduction=float(
            validation.get("min_triangle_reduction", 0.0)),
    )


def _fallback_model(source: str, settings: dict, out_dir: str, game: str,
                    generated_recipe: str, cache: ContentCache,
                    source_sha: str) -> dict:
    from niflod import TOOL_VERSION
    from niflod.exporter import export_model
    from niflod.importer import import_nif
    from niflod.metrics import metrics_report
    from niflod.optimizer import simplify_model
    from niflod.recipes import (load_profile, make_recipe,
                                settings_from_profile)
    from niflod.validator import validate, validate_exported

    classification = settings.get("classification", "static_prop")
    ratio = float(settings.get("target_ratio", 0.7))
    profile = load_profile(classification if classification in (
        "static_prop", "clutter", "building", "foliage", "weapon", "interior")
        else "default")
    key = _cache_key("model_fallback", source_sha,
                     sha256_json(settings), TOOL_VERSION)
    candidate = os.path.join(out_dir, os.path.basename(source))
    cached = cache.lookup(key, candidate)
    if cached and cached.get("recipe"):
        dump_json(cached["recipe"], generated_recipe, sort_keys=True)
        return {
            "status": "passed",
            "output": candidate,
            "output_sha256": cached.get("output_sha256", ""),
            "output_bytes": cached.get("output_bytes", 0),
            "validation": cached.get("validation") or {"status": "passed"},
            "recipe": cached["recipe"],
            "recipe_path": generated_recipe,
            "cache": "hit",
        }

    model = import_nif(source, game=game)
    full_settings = settings_from_profile(profile, ratio)
    optimized, _stats = simplify_model(model, full_settings)
    metrics = metrics_report(model, optimized)
    limits = _limits(profile)
    validation = validate(model, optimized, metrics, limits=limits,
                          source_path=source)
    if validation.get("status") != "passed":
        return {
            "status": "validation_failed",
            "output": None,
            "errors": validation.get("errors") or ["model fallback validation failed"],
            "validation": validation,
            "cache": "miss",
        }
    export = export_model(optimized, source, candidate)
    export_validation = validate_exported(candidate, optimized, limits)
    if export_validation.get("status") != "passed":
        return {
            "status": "validation_failed",
            "output": candidate,
            "errors": export_validation.get("errors")
            or ["model export validation failed"],
            "validation": export_validation,
            "cache": "miss",
        }
    # Store the full optimizer settings in the recipe: reapplying with only
    # {"target_ratio": ...} uses default weights and produces different bytes,
    # which fails verify ("reapplied output hash differs").
    recipe = make_recipe(
        model, classification, profile,
        [{"type": "simplify", "settings": full_settings.to_dict()}],
        metrics, validation,
        review={"status": "pending", "author": "converter-fallback",
                "notes": f"{settings.get('profile')} fallback profile"})
    recipe["origin"] = "converter-fallback"
    recipe["fallback_profile"] = settings.get("profile")
    recipe["result"]["output_sha256"] = sha256_file(candidate)
    dump_json(recipe, generated_recipe, sort_keys=True)
    meta = {
        "recipe_sha256": sha256_json(settings),
        "validation": export_validation,
        "output_sha256": recipe["result"]["output_sha256"],
        "recipe": recipe,
        "export": export,
    }
    cache.store(key, candidate, meta)
    return {
        "status": "passed",
        "output": candidate,
        "output_sha256": recipe["result"]["output_sha256"],
        "output_bytes": os.path.getsize(candidate),
        "validation": export_validation,
        "recipe": recipe,
        "recipe_path": generated_recipe,
        "triangles_before": metrics.get("triangles_before"),
        "triangles_after": metrics.get("triangles_after"),
        "cache": "miss",
    }


def _fallback_texture(source: str, settings: dict, out_dir: str, game: str,
                      generated_recipe: str, cache: ContentCache,
                      source_sha: str) -> dict:
    from niflod import TOOL_VERSION
    from niflod.texture.image import load_texture
    from niflod.texture.recipes import (apply_texture_recipe,
                                        make_texture_recipe)

    ratio = float(settings.get("ratio", 0.75))
    semantic = str(settings.get("semantic") or "diffuse")
    limits = dict(settings.get("validation") or {})
    key = _cache_key("texture_fallback", source_sha,
                     sha256_json({"settings": settings}), TOOL_VERSION)
    extension = os.path.splitext(source)[1] or ".dds"
    candidate = os.path.join(out_dir, "texture" + extension)
    cached = cache.lookup(key, candidate)
    if cached and cached.get("recipe"):
        dump_json(cached["recipe"], generated_recipe, sort_keys=True)
        return {
            "status": "passed",
            "output": candidate,
            "output_sha256": cached.get("output_sha256", ""),
            "output_bytes": cached.get("output_bytes", 0),
            "validation": cached.get("validation") or {"status": "passed"},
            "recipe": cached["recipe"],
            "recipe_path": generated_recipe,
            "cache": "hit",
        }

    image = load_texture(source)
    operations = [
        {"type": "resize", "ratio": ratio, "align": 4},
        {"type": "generate_mipmaps", "min_size": 4},
    ]
    recipe = make_texture_recipe(
        image, semantic, operations, {}, review={
            "status": "pending", "author": "converter-fallback",
            "notes": f"{settings.get('profile')} fallback profile"},
        limits=limits)
    recipe["origin"] = "converter-fallback"
    recipe["fallback_profile"] = settings.get("profile")
    dump_json(recipe, generated_recipe, sort_keys=True)
    report = apply_texture_recipe(source, generated_recipe, out_dir,
                                  game=game, write_copy=False)
    output = report.get("output") or {}
    output_path = output.get("path") if isinstance(output, dict) else None
    if report.get("status") != "passed" or not output_path or \
            not os.path.isfile(output_path):
        return {
            "status": "validation_failed",
            "output": output_path,
            "errors": report.get("errors") or ["texture fallback validation failed"],
            "validation": report.get("metrics") or {},
            "cache": "miss",
        }
    output_sha = sha256_file(output_path)
    recipe["result"]["output_sha256"] = output_sha
    recipe["result"]["output_bytes"] = os.path.getsize(output_path)
    recipe["result"]["status"] = "passed"
    if report.get("metrics"):
        recipe["result"].update({
            key: value for key, value in report["metrics"].items()
            if key in ("pixel_error", "ssim", "psnr", "alpha_error",
                       "normal_angular_error", "estimated_vram_saving")})
    dump_json(recipe, generated_recipe, sort_keys=True)
    meta = {
        "recipe_sha256": sha256_json({"settings": settings}),
        "validation": report.get("metrics") or {"status": "passed"},
        "output_sha256": output_sha,
        "recipe": recipe,
    }
    cache.store(key, output_path, meta)
    return {
        "status": "passed",
        "output": output_path,
        "output_sha256": output_sha,
        "output_bytes": os.path.getsize(output_path),
        "validation": meta["validation"],
        "recipe": recipe,
        "recipe_path": generated_recipe,
        "cache": "miss",
    }


def _materialize_bsa(item: dict, out_dir: str) -> str:
    """Extract one winning BSA entry to a scratch file for conversion."""
    import bsa as bsa_mod
    archive = bsa_mod.open_cached(item["source_path"])
    entry = archive.find(item.get("inner") or item["virtual_path"])
    if entry is None:
        raise FileNotFoundError(item.get("inner") or item["virtual_path"])
    data = archive.read(entry)
    expected = str(item.get("sha256") or "")
    if expected:
        actual = hashlib.sha256(data).hexdigest()
        if actual != expected:
            raise ValueError("BSA entry hash changed since resolution")
    os.makedirs(out_dir, exist_ok=True)
    suffix = os.path.splitext(item["virtual_path"])[1].lower() or ".bin"
    path = os.path.join(out_dir, (expected[:16] or "entry") + suffix)
    with open(path, "wb") as handle:
        handle.write(data)
    return path


def _optimized_copy(optimized_dir: str, virtual_path: str, source: str) -> str:
    destination = safe_join(optimized_dir, virtual_path)
    os.makedirs(os.path.dirname(destination), exist_ok=True)
    temp = destination + ".tmp"
    shutil.copyfile(source, temp)
    os.replace(temp, destination)
    return destination


def _run_item(item: dict, resolved_file: dict, paths: dict, *,
              pack, recipe_map: dict, profile_name: str, game: str,
              platform: str, cache: ContentCache, optimized_dir: str,
              generated_dir: str, recipe_copy_dir: str) -> dict:
    source = resolved_file.get("source_path")
    virtual = item["path"]
    kind = item["kind"]
    action = item["action"]
    base = {
        "path": virtual,
        "kind": kind,
        "action": action,
        "source_sha256": item.get("sha256", ""),
        "source_bytes": item.get("bytes", 0),
    }
    if action == "preserve":
        return {**base, "status": "preserved", "reason": item.get("reason")}
    if not source or not os.path.isfile(source):
        return {**base, "status": "failed",
                "reason": "resolved source file is missing"}

    if action == "apply_recipe":
        entry = recipe_map.get(item.get("recipe"))
        if entry is None:
            return {**base, "status": "failed",
                    "reason": "recipe file disappeared from the pack"}
        recipe_id = entry.asset_id
        try:
            if kind == "model":
                result = _apply_model_recipe(source, entry,
                                             os.path.join(paths["candidates"],
                                                          "recipe_models",
                                                          item["sha256"]),
                                             game, cache)
            else:
                result = _apply_texture_recipe(source, entry,
                                               os.path.join(paths["candidates"],
                                                            "recipe_textures",
                                                            item["sha256"]),
                                               game, cache)
        except Exception as exc:  # noqa: BLE001 - one asset must not kill build
            return {**base, "status": "failed", "reason": str(exc),
                    "recipe": entry.relative_path, "recipe_id": recipe_id}
        recipe = result.get("recipe") or entry.recipe
        stored = _write_recipe_copy(recipe_copy_dir, kind,
                                    item["sha256"], recipe)
        return {**base, **result, "recipe": stored,
                "recipe_id": recipe_id,
                "recipe_pack_path": entry.relative_path}

    if action == "fallback":
        settings = item.get("fallback") or {}
        generated = os.path.join(generated_dir, kind, item["sha256"] + ".json")
        os.makedirs(os.path.dirname(generated), exist_ok=True)
        try:
            if kind == "model":
                result = _fallback_model(
                    source, settings, os.path.join(paths["candidates"],
                                                   "fallback_models",
                                                   item["sha256"]),
                    game, generated, cache, item["sha256"])
            else:
                result = _fallback_texture(
                    source, settings, os.path.join(paths["candidates"],
                                                   "fallback_textures",
                                                   item["sha256"]),
                    game, generated, cache, item["sha256"])
        except Exception as exc:  # noqa: BLE001
            return {**base, "status": "failed", "reason": str(exc),
                    "fallback": settings}
        recipe = result.get("recipe") or {}
        if recipe:
            recipe["game"] = game
            recipe["platform"] = platform
            generated = result.get("recipe_path")
            if generated and os.path.isfile(generated):
                dump_json(recipe, generated, sort_keys=True)
        stored = _write_recipe_copy(recipe_copy_dir, kind,
                                    item["sha256"], recipe) if recipe else None
        return {**base, **result,
                "recipe": stored,
                "recipe_id": recipe.get("asset_id") if recipe else None,
                "fallback": settings,
                "review_required": get_profile(profile_name).require_review}
    return {**base, "status": "failed", "reason": "unknown plan action"}


def _stage(overlay: OverlayWriter, item: dict, result: dict,
           optimized_dir: str) -> dict:
    status = result.get("status")
    if status != "passed":
        return result
    output = result.get("output")
    if not output or not os.path.isfile(output):
        result["status"] = "failed"
        result["reason"] = "optimizer did not produce an output file"
        return result
    kind = item["kind"]
    extension = os.path.splitext(output)[1].lower()
    source_extension = os.path.splitext(item["path"])[1].lower()
    if extension != source_extension:
        result["status"] = "validation_failed"
        result["reason"] = (f"output extension {extension!r} does not match "
                            f"source {source_extension!r}")
        return result
    optimized = _optimized_copy(optimized_dir, item["path"], output)
    entry = overlay.add_file(
        item["path"], optimized, kind=kind,
        metadata={
            "source_sha256": result.get("source_sha256"),
            "recipe": os.path.basename(str(result.get("recipe") or "")) or None,
            "recipe_id": result.get("recipe_id"),
            "action": item["action"],
            "review_required": bool(result.get("review_required")),
        })
    result.update({
        "status": "replaced",
        "output": optimized,
        "output_sha256": entry["sha256"],
        "output_bytes": entry["bytes"],
        "overlay_path": entry["path"],
    })
    return result


def run_build(source: str | None = None, *, data: str | None = None,
              mods=(), mo2: str | None = None, include_bsa: bool = False,
              recipes: str | None = None, profile: str = "safe",
              game: str = "fnv", platform: str = "n3ds-fnv",
              out_root: str = "build", build_id: str | None = None,
              dry_run: bool = False, force: bool = False,
              allow_fallback: bool = True, limit: int | None = None,
              kinds=("model", "texture"), cache_dir: str | None = None,
              hash_files: bool = True) -> dict:
    if not recipes:
        raise ValueError("a recipe pack or legacy recipe directory is required")
    get_profile(profile)
    resolved = resolve_layers(source, data=data, mods=mods, mo2=mo2,
                              include_bsa=include_bsa, hash_files=hash_files)
    graph = build_graph(resolved)
    pack = load_pack(recipes)
    plan = make_plan(graph, pack, profile_name=profile, game=game,
                     platform=platform, allow_fallback=allow_fallback,
                     limit=limit, kinds=tuple(kinds))
    target = {"game": game, "platform": platform}
    requested_id = _safe_build_name(build_id) if build_id else None
    computed_id = requested_id or _build_id(resolved, plan, profile,
                                            target, pack)
    out_abs = os.path.abspath(out_root)
    final = os.path.join(out_abs, computed_id)
    result = {
        "kind": "ce-lite-build-result",
        "converter_version": CONVERTER_VERSION,
        "build_id": computed_id,
        "target": target,
        "profile": profile,
        "status": plan.get("status", "ok"),
        "plan": {
            "status": plan.get("status"),
            "counts": plan.get("counts"),
            "plan_hash": plan.get("plan_hash"),
        },
        "graph": graph_summary(graph),
        "recipe_pack": {
            "root": pack.root,
            "status": pack.status,
            "recipe_count": len(pack.entries),
            "legacy": pack.legacy,
            "manifest_errors": pack.manifest_errors,
        },
        "dry_run": bool(dry_run),
        "out": final,
    }
    if dry_run:
        result["items"] = plan.get("items", [])
        result["manual_review"] = plan.get("manual_review", [])
        result["stale_recipes"] = plan.get("stale_recipes", [])
        result["hash_mismatches"] = plan.get("hash_mismatches", [])
        return result
    if pack.manifest_errors:
        result["status"] = "failed"
        result["error"] = "recipe pack manifest is invalid"
        return result
    if os.path.exists(final) and not force:
        result["status"] = "failed"
        result["error"] = f"build directory already exists: {final}"
        return result

    os.makedirs(out_abs, exist_ok=True)
    temp = os.path.join(out_abs, f".{computed_id}-{os.getpid()}")
    if os.path.isdir(temp):
        shutil.rmtree(temp)
    paths = {
        "root": temp,
        "resolved_graph": os.path.join(temp, "resolved_graph.json"),
        "plan": os.path.join(temp, "plan.json"),
        "profile": os.path.join(temp, "profile.json"),
        "recipe_pack": os.path.join(temp, "recipe_pack.json"),
        "candidates": os.path.join(temp, "candidates"),
        "optimized": os.path.join(temp, "optimized"),
        "validation": os.path.join(temp, "validation"),
        "overlay": os.path.join(temp, "overlay"),
        "runtime": os.path.join(temp, "runtime"),
        "report": os.path.join(temp, "report"),
        "recipes_used": os.path.join(temp, "recipes_used"),
        "generated": os.path.join(temp, "candidates", "generated_recipes"),
    }
    cache = ContentCache(cache_dir or os.path.join(out_abs, ".ce-convert-cache"))
    recipe_map = _relative_recipe_map(pack)
    try:
        for directory in paths.values():
            if isinstance(directory, str) and os.path.splitext(directory)[1] == "":
                os.makedirs(directory, exist_ok=True)
        dump_json(resolved, os.path.join(temp, "resolved_vfs.json"))
        dump_json(graph, paths["resolved_graph"])
        dump_json(plan, paths["plan"])
        dump_json(pack.to_dict(), paths["recipe_pack"],
                  sort_keys=True)
        try:
            from niflod.profiling import profile_graph
            from niflod.recipes import load_profile
            profile_report = profile_graph(graph, load_profile("static_prop"))
            dump_json(profile_report, paths["profile"])
        except Exception as exc:  # noqa: BLE001 - profiling is diagnostic
            dump_json({"status": "skipped", "reason": str(exc)},
                      paths["profile"])

        resolved_by_path = {
            item["virtual_path"].lower(): item
            for item in resolved.get("files", [])
        }
        extracted_dir = os.path.join(paths["candidates"], "extracted")
        overlay = OverlayWriter(paths["overlay"])
        results = []
        for item in plan.get("items", []):
            resolved_file = resolved_by_path.get(item["path"].lower())
            if not resolved_file:
                results.append({
                    "path": item["path"], "kind": item["kind"],
                    "action": item["action"], "status": "failed",
                    "reason": "resolved source is missing",
                })
                continue
            try:
                if resolved_file.get("source_type") == "bsa":
                    resolved_file = dict(resolved_file)
                    resolved_file["source_path"] = _materialize_bsa(
                        resolved_file, extracted_dir)
                outcome = _run_item(
                    item, resolved_file, paths, pack=pack,
                    recipe_map=recipe_map,
                    profile_name=profile, game=game, platform=platform,
                    cache=cache, optimized_dir=paths["optimized"],
                    generated_dir=paths["generated"],
                    recipe_copy_dir=paths["recipes_used"])
                outcome = _stage(overlay, item, outcome, paths["optimized"])
            except Exception as exc:  # noqa: BLE001 - continue with next asset
                outcome = {
                    "path": item["path"], "kind": item["kind"],
                    "action": item["action"], "status": "failed",
                    "reason": str(exc),
                }
            results.append(outcome)

        for outcome in results:
            for key in ("output", "recipe", "recipe_path"):
                value = outcome.get(key)
                if isinstance(value, str) and os.path.isabs(value) and \
                        within(value, temp):
                    outcome[key] = os.path.relpath(value, temp).replace(
                        "\\", "/")

        validation = {
            "kind": "ce-lite-build-validation",
            "status": ("failed" if any(
                item.get("status") == "failed" for item in results)
                else "needs_review" if any(
                    item.get("status") != "replaced" and
                    item.get("status") != "preserved" for item in results)
                else "passed"),
            "items": results,
            "errors": [item.get("reason") for item in results
                       if item.get("status") == "failed"],
        }
        dump_json(validation, os.path.join(paths["validation"],
                                          "build_validation.json"))
        used = []
        for item in results:
            if item.get("status") == "replaced" and item.get("recipe"):
                used.append({
                    "path": item["path"],
                    "kind": item["kind"],
                    "action": item["action"],
                    "recipe": item["recipe"],
                    "recipe_id": item.get("recipe_id"),
                    "source_sha256": item.get("source_sha256"),
                    "output_sha256": item.get("output_sha256"),
                    "cache": item.get("cache", "miss"),
                    "review_required": bool(item.get("review_required")),
                })
        dump_json({"kind": "ce-lite-recipes-used", "entries": used},
                  os.path.join(temp, "recipes_used.json"), sort_keys=True)

        sources = []
        seen = set()
        for item in plan.get("items", []):
            resolved_file = resolved_by_path.get(item["path"].lower())
            if not resolved_file or not resolved_file.get("source_path"):
                continue
            key = resolved_file["source_path"]
            if key in seen:
                continue
            seen.add(key)
            sources.append({
                "path": key,
                "virtual_path": item["path"],
                "sha256": resolved_file.get("sha256", ""),
                "bytes": resolved_file.get("bytes", 0),
                "source_type": resolved_file.get("source_type", "loose"),
                "archive": resolved_file.get("archive"),
                "inner": resolved_file.get("inner"),
            })

        overlay_entries = overlay.entries()
        runtime_manifest = {
            "kind": "ce-lite-runtime-manifest",
            "version": 1,
            "status": "staged",
            "scope": "per-asset",
            "target": target,
            "profile": profile,
            "models": [entry for entry in overlay_entries
                       if entry["kind"] == "model"],
            "textures": [entry for entry in overlay_entries
                         if entry["kind"] == "texture"],
            "warnings": ["run ce-convert package to build F3M/T3X outputs"],
        }
        dump_json(runtime_manifest,
                  os.path.join(paths["runtime"], "manifest.json"),
                  sort_keys=True)
        os.makedirs(os.path.join(paths["overlay"], "runtime"), exist_ok=True)
        dump_json(runtime_manifest,
                  os.path.join(paths["overlay"], "runtime", "manifest.json"),
                  sort_keys=True)

        overlay_manifest = overlay.write_manifest(
            os.path.join(temp, "overlay_manifest.json"), target=target,
            profile=profile,
            extra={
                "build_id": computed_id,
                "plan_hash": plan.get("plan_hash"),
                "vfs_signature": resolved.get("signature"),
                "runtime_manifest": "runtime/manifest.json",
                "report": "reports/conversion_report.json",
            })
        dump_json(overlay_manifest,
                  os.path.join(paths["overlay"], "manifest.json"),
                  sort_keys=True)

        counts = {
            "planned": len(plan.get("items", [])),
            "replaced": sum(1 for item in results
                            if item.get("status") == "replaced"),
            "preserved": sum(1 for item in results
                             if item.get("status") == "preserved"),
            "failed": sum(1 for item in results
                          if item.get("status") in ("failed",
                                                    "validation_failed")),
            "review_required": sum(1 for item in results
                                   if item.get("review_required")),
            "recipes": sum(1 for item in used if item["action"] == "apply_recipe"),
            "fallbacks": sum(1 for item in used
                             if item["action"] == "fallback"),
            "manual_review": len(plan.get("manual_review", [])),
        }
        source_bytes = sum(int(item.get("source_bytes") or 0)
                           for item in results
                           if item.get("status") == "replaced")
        output_bytes = sum(int(item.get("output_bytes") or 0)
                           for item in results
                           if item.get("status") == "replaced")
        build_manifest = {
            "kind": "ce-lite-build",
            "version": 1,
            "converter_version": CONVERTER_VERSION,
            "build_id": computed_id,
            "status": ("needs_review" if counts["failed"] or counts[
                "manual_review"] or counts["review_required"]
                or validation["status"] != "passed" else "passed"),
            "target": target,
            "profile": profile,
            "created": _now(),
            "vfs_signature": resolved.get("signature"),
            "plan_hash": plan.get("plan_hash"),
            "recipe_pack": {
                "root": pack.root,
                "legacy": pack.legacy,
                "index_hash": pack.computed_index_hash,
                "recipe_count": len(pack.entries),
                "status": pack.status,
            },
            "counts": counts,
            "savings": {
                "source_bytes": source_bytes,
                "output_bytes": output_bytes,
                "bytes_saved": source_bytes - output_bytes,
                "triangles_before": sum(
                    int(item.get("triangles_before") or 0)
                    for item in results),
                "triangles_after": sum(
                    int(item.get("triangles_after") or 0)
                    for item in results),
            },
            "overlay": overlay.summary(),
            "cache": cache.summary(),
            "sources": sources,
            "artifacts": {
                "resolved_graph": "resolved_graph.json",
                "resolved_vfs": "resolved_vfs.json",
                "plan": "plan.json",
                "profile": "profile.json",
                "recipe_pack": "recipe_pack.json",
                "recipes_used": "recipes_used.json",
                "overlay_manifest": "overlay_manifest.json",
                "runtime_manifest": "runtime/manifest.json",
                "validation": "validation/build_validation.json",
                "report": "report/conversion_report.json",
            },
        }
        dump_json(build_manifest, os.path.join(temp, "build_manifest.json"),
                  sort_keys=True)
        from .report import build_report
        build_report(temp, paths["report"])
        overlay_report_dir = os.path.join(paths["overlay"], "reports")
        os.makedirs(overlay_report_dir, exist_ok=True)
        shutil.copyfile(os.path.join(paths["report"],
                                     "conversion_report.json"),
                        os.path.join(overlay_report_dir,
                                     "conversion_report.json"))

        if os.path.exists(final):
            if not force:
                raise RuntimeError(f"build directory appeared: {final}")
            previous = final + ".previous"
            if os.path.exists(previous):
                shutil.rmtree(previous)
            os.replace(final, previous)
            try:
                os.replace(temp, final)
            except Exception:
                os.replace(previous, final)
                raise
        else:
            os.replace(temp, final)
        result.update({
            "status": build_manifest["status"],
            "counts": counts,
            "savings": build_manifest["savings"],
            "overlay": overlay.summary(),
            "cache": cache.summary(),
            "manual_review": plan.get("manual_review", []),
            "validation": validation,
            "items": results,
            "artifacts": build_manifest["artifacts"],
        })
        return result
    except Exception:
        shutil.rmtree(temp, ignore_errors=True)
        raise


def load_build(path: str) -> dict:
    manifest = os.path.join(path, "build_manifest.json")
    if not os.path.isfile(manifest):
        raise ValueError(f"not a converter build directory: {path}")
    return load_json(manifest)


def build_summary(result: dict) -> dict:
    return {
        "build_id": result.get("build_id"),
        "status": result.get("status"),
        "out": result.get("out"),
        "profile": result.get("profile"),
        "target": result.get("target"),
        "counts": result.get("counts"),
        "savings": result.get("savings"),
        "cache": result.get("cache"),
        "plan": result.get("plan"),
        "recipe_pack": result.get("recipe_pack"),
    }
