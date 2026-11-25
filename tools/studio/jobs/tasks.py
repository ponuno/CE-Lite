"""Deterministic worker operations.

Workers are ordinary child processes.  They receive a JSON payload and write a
JSON result plus an NDJSON progress journal.  They never touch SQLite; the main
process validates returned paths and publishes artifacts.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import traceback

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.errors import Interrupted, ValidationError  # noqa: E402
from studio.util import strip_host_paths  # noqa: E402


class WorkerContext:
    def __init__(self, staging: str, events_path: str | None = None,
                 cancel_path: str | None = None):
        self.staging = os.path.abspath(staging)
        self.events_path = events_path
        self.cancel_path = cancel_path
        os.makedirs(self.staging, exist_ok=True)

    def emit(self, event_type: str, payload: dict) -> None:
        if not self.events_path:
            return
        line = json.dumps({"type": event_type, "payload": payload},
                          ensure_ascii=False, sort_keys=True)
        with open(self.events_path, "a", encoding="utf-8") as handle:
            handle.write(line + "\n")
            handle.flush()

    def check_cancel(self) -> None:
        if self.cancel_path and os.path.isfile(self.cancel_path):
            raise Interrupted("cancellation requested")

    def path(self, relative: str) -> str:
        target = os.path.abspath(os.path.join(self.staging, *relative.split("/")))
        if os.path.commonpath([self.staging, target]) != self.staging:
            raise ValidationError(f"worker path escapes staging: {relative}")
        os.makedirs(os.path.dirname(target), exist_ok=True)
        return target


def _file(path: str, kind: str, label: str) -> dict:
    return {"path": os.path.abspath(path), "kind": kind, "label": label,
            "name": os.path.basename(path)}


def _render_set(model, out_dir: str, *, views, size: int, textures,
                cameras: dict, modes=("shaded", "wireframe"), prefix=""):
    from niflod.renderer import render, save_png
    files = []
    results = {}
    for view in views:
        for mode in modes:
            result = render(model, view, size=size, mode=mode,
                            textures=textures, camera=cameras[view])
            path = os.path.join(out_dir, f"{prefix}{view}_{mode}.png")
            save_png(result, path)
            files.append(_file(path, "preview", f"{prefix}{view}/{mode}"))
            if mode == "shaded":
                results[view] = {"render": result, "path": path,
                                 "coverage": result["coverage"]}
    return results, files


def _views(payload: dict) -> tuple[str, ...]:
    requested = payload.get("views") or ["three_quarter", "front"]
    from niflod.renderer import VIEWS
    views = []
    for view in requested:
        if view in VIEWS and view not in views:
            views.append(view)
    if not views:
        views = ["three_quarter", "front"]
    return tuple(views[:3])


def _risk_flags(model) -> list[str]:
    risks: list[str] = []
    metadata = model.metadata or {}
    if metadata.get("skinned"):
        risks.append("skinned")
    for _name in sorted((metadata.get("unsupported_properties") or {}).keys()):
        risks.append("unknown_shader")
    for material in model.materials:
        if getattr(material, "alpha_test", False) or \
                getattr(material, "alpha_blend", False):
            risks.append("alpha_sensitive")
            break
    return list(dict.fromkeys(risks))


def execute_task(kind: str, payload: dict, context: WorkerContext) -> dict:
    handlers = {
        "analyze_asset": _analyze_asset,
        "render_preview": _render_preview,
        "build_candidates": _build_candidates,
        "measure_candidate": _measure_candidate,
        "export_candidate": _export_candidate,
        "export_pack": _export_pack,
        "verify_export": _verify_export,
    }
    handler = handlers.get(kind)
    if handler is None:
        raise ValidationError(f"unknown worker task {kind!r}")
    context.emit("task_started", {"kind": kind})
    result = handler(payload, context)
    context.emit("task_finished", {"kind": kind})
    return result


def _analyze_asset(payload: dict, context: WorkerContext) -> dict:
    from niflod.importer import import_nif
    from niflod.metrics import metrics_report
    from niflod.renderer import TextureProvider, camera_for
    from niflod.validator import nif_health

    source = payload["source_path"]
    size = int(payload.get("size", 384))
    views = _views(payload)
    label_prefix = str(payload.get("label_prefix") or "")
    model = import_nif(source, game=payload.get("game", ""))
    context.check_cancel()
    health = nif_health(source)
    metrics = metrics_report(model, model)
    textures = TextureProvider(payload.get("game", ""))
    cameras = {view: camera_for(model, view, size) for view in views}
    out_dir = os.path.join(context.staging, "baseline")
    renders, files = _render_set(model, out_dir, views=views, size=size,
                                 textures=textures, cameras=cameras,
                                 prefix=label_prefix)
    diff_files = []
    for view in views:
        from niflod.renderer import difference, save_png
        diff = difference(renders[view]["render"], renders[view]["render"])
        path = os.path.join(context.staging, "difference", f"baseline_{view}.png")
        save_png(diff, path)
        diff_files.append(_file(path, "difference", f"baseline/{view}"))
    return {
        "kind": "analyze_asset",
        "source_sha256": model.source_sha256,
        "asset": {
            "asset_id": payload.get("asset_id"),
            "triangles": model.triangle_count,
            "vertices": model.vertex_count,
            "meshes": len(model.meshes),
            "materials": len(model.materials),
            "health": health,
            "metadata": model.metadata,
            "metrics": metrics,
        },
        "evidence": "built",
        "checks": "not_checked",
        "texture_support": payload.get("texture_support", "not_resolved"),
        "texture_report": payload.get("texture_report") or [],
        "files": files + diff_files,
    }


def _render_preview(payload: dict, context: WorkerContext) -> dict:
    from niflod.importer import import_nif
    from niflod.renderer import (VIEWS, TextureProvider, camera_for, render,
                                 save_png)

    target_path = payload["target_path"]
    reference_path = payload.get("reference_path") or target_path
    view = str(payload.get("view") or "three_quarter")
    mode = str(payload.get("mode") or "shaded")
    if view not in VIEWS:
        raise ValidationError(f"unknown view {view!r}")
    if mode not in ("shaded", "wireframe", "silhouette", "normals", "uv",
                    "material_ids"):
        raise ValidationError(f"unknown render mode {mode!r}")
    size = max(128, min(1024, int(payload.get("size", 384))))
    game = payload.get("game", "")
    reference = import_nif(reference_path, game=game)
    target = (reference if os.path.abspath(target_path) ==
              os.path.abspath(reference_path)
              else import_nif(target_path, game=game))
    context.check_cancel()
    camera = camera_for(reference, view, size)
    textures = TextureProvider(game)
    result = render(target, view, size=size, mode=mode, textures=textures,
                    camera=camera)
    path = os.path.join(context.staging, "preview",
                        f"{view}_{mode}.png")
    save_png(result, path)
    return {
        "kind": "render_preview",
        "source_sha256": reference.source_sha256,
        "target_sha256": target.source_sha256,
        "view": view,
        "mode": mode,
        "size": size,
        "camera": camera,
        "coverage": result.get("coverage"),
        "textures": "game-or-material",
        "evidence": "measured-offline",
        "files": [_file(path, "preview", f"{view}/{mode}")],
    }


def _measure_candidate(payload: dict, context: WorkerContext) -> dict:
    from niflod.importer import import_nif
    from niflod.metrics import metrics_report
    from niflod.validator import (ValidationLimits, validate,
                                  validate_exported)

    source = payload["source_path"]
    output = payload["output_path"]
    model = import_nif(source, game=payload.get("game", ""))
    context.check_cancel()
    optimized = import_nif(output, game=payload.get("game", ""))
    expected_source = payload.get("expected_source_sha256")
    if expected_source and model.source_sha256 != expected_source:
        raise ValidationError(
            "the source changed before the independent measurement")
    metrics = metrics_report(model, optimized,
                             payload.get("settings") or {})
    limits = ValidationLimits(**(payload.get("limits") or {}))
    validation = validate(model, optimized, metrics, limits=limits,
                          exported_path=output, source_path=source)
    export_validation = validate_exported(output, optimized, limits)
    if export_validation.get("status") == "failed":
        validation = dict(validation)
        validation["status"] = "failed"
        validation["failed"] = sorted(set(
            list(validation.get("failed") or [])
            + list(export_validation.get("failed") or [])))
        validation["errors"] = list(validation.get("errors") or []) + \
            list(export_validation.get("errors") or [])
        validation["acceptance_level"] = "none"
    validation["export_validation"] = export_validation
    validation["checks_kind"] = "independent_reimport_and_metrics"
    validation["source_sha256"] = model.source_sha256
    validation["output_sha256"] = optimized.source_sha256
    return {
        "kind": "measure_candidate",
        "source_sha256": model.source_sha256,
        "output_sha256": optimized.source_sha256,
        "metrics": metrics,
        "validation": strip_host_paths(validation),
        "evidence": "measured-offline",
        "files": [],
    }


def _build_candidates(payload: dict, context: WorkerContext) -> dict:
    from niflod.exporter import export_model
    from niflod.importer import import_nif
    from niflod.lod import make_policy
    from niflod.metrics import metrics_report, render_metrics
    from niflod.optimizer import simplify_model
    from niflod.recipes import (asset_id, load_profile, make_recipe,
                                settings_from_profile)
    from niflod.renderer import (TextureProvider, camera_for, difference,
                                 save_png)
    from niflod.validator import (ValidationLimits, validate,
                                  validate_exported)

    source = payload["source_path"]
    profile_name = payload.get("profile", "static_prop")
    profile = load_profile(profile_name)
    ratios = [float(v) for v in (payload.get("ratios") or [0.6, 0.5, 0.4])]
    scales = [float(v) for v in (payload.get("weight_scales") or [1.0])]
    limit = max(1, min(4, int(payload.get("max_candidates", 4))))
    size = int(payload.get("size", 384))
    views = _views(payload)
    policy = payload.get("policy") or {}
    label_prefix = str(payload.get("label_prefix") or "")
    payload_asset_id = payload.get("asset_id")
    virtual_path = payload.get("virtual_path")

    model = import_nif(source, game=payload.get("game", ""))
    source_sha = model.source_sha256
    asset = asset_id(source, source_sha)
    textures = TextureProvider(payload.get("game", ""))
    cameras = {view: camera_for(model, view, size) for view in views}
    baseline, baseline_files = _render_set(
        model, os.path.join(context.staging, "baseline"), views=views,
        size=size, textures=textures, cameras=cameras,
        prefix=f"{label_prefix}source_")
    candidates = []
    total = min(limit, len(ratios) * len(scales))
    index = 0
    for ratio in ratios:
        for scale in scales:
            if len(candidates) >= limit:
                break
            context.check_cancel()
            index += 1
            label = (f"{label_prefix}r{int(round(ratio * 10000)):05d}_"
                     f"w{int(round(scale * 10000)):05d}")
            context.emit("progress", {
                "stage": "candidate", "label": label,
                "index": index, "total": total,
            })
            settings = settings_from_profile(profile, ratio, scale)
            candidate, stats = simplify_model(model, settings)
            metrics = metrics_report(model, candidate, settings.to_dict())
            out_dir = os.path.join(context.staging, "candidates", label)
            os.makedirs(out_dir, exist_ok=True)
            out_nif = os.path.join(out_dir, os.path.basename(source))
            export = export_model(candidate, source, out_nif)
            from niflod.model import sha256_file
            output_sha = sha256_file(out_nif)
            metrics["output_sha256"] = output_sha

            candidate_renders, candidate_files = _render_set(
                candidate, os.path.join(out_dir, "views"), views=views,
                size=size, textures=textures, cameras=cameras,
                modes=("shaded", "wireframe"), prefix=f"{label}/")
            metrics.update(render_metrics(baseline, candidate_renders))
            diff_files = []
            for view in views:
                diff = difference(baseline[view]["render"],
                                  candidate_renders[view]["render"])
                path = os.path.join(out_dir, "difference", f"{view}.png")
                save_png(diff, path)
                diff_files.append(_file(path, "difference", f"{label}/{view}"))

            limits = ValidationLimits(**profile.get("validation", {}))
            validation = validate(
                model, candidate, metrics, limits=limits,
                exported_path=out_nif, source_path=source)
            export_validation = validate_exported(out_nif, candidate, limits)
            if export_validation["status"] == "failed":
                validation = dict(validation)
                validation["status"] = "failed"
                validation["failed"] = sorted(set(
                    list(validation.get("failed") or [])
                    + list(export_validation.get("failed") or [])))
                validation["errors"] = list(validation.get("errors") or []) + \
                    list(export_validation.get("errors") or [])
                validation["acceptance_level"] = "none"
            validation["export_validation"] = export_validation
            validation["checks_kind"] = "nif_reimport_and_metrics"
            validation["source_sha256"] = source_sha
            portable_validation = strip_host_paths(validation)

            recipe = make_recipe(
                model, profile.get("classification", profile_name), profile,
                operations=[{"type": "simplify",
                             "settings": settings.to_dict()}],
                metrics=metrics, validation=portable_validation,
                review={"status": "pending", "author": "", "notes": ""},
                game=os.path.basename(
                    (payload.get("game", "") or model.game).rstrip("\\/")),
                lod_policy=make_policy(
                    model, ratios=profile.get("lod_ratios",
                                              [1.0, 0.5, 0.2, 0.08])))
            recipe = strip_host_paths(recipe)
            recipe_path = os.path.join(out_dir, "recipe.json")
            with open(recipe_path, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(recipe, handle, indent=2, ensure_ascii=False)
                handle.write("\n")
            recipe_sha = __import__("hashlib").sha256(
                json.dumps(recipe, sort_keys=True, ensure_ascii=False).encode(
                    "utf-8")).hexdigest()

            reduction = metrics.get("triangle_reduction", 0.0)
            meets_policy = (
                validation.get("status") == "passed"
                and reduction >= float(policy.get("min_triangle_reduction", 0.05))
            )
            if validation.get("status") != "passed":
                status = "failed"
            elif not meets_policy:
                status = "below_policy"
            else:
                status = "ready"
            candidates.append({
                "label": label,
                "asset_id": payload_asset_id,
                "virtual_path": virtual_path,
                "source_path": source,
                "ratio": ratio,
                "weight_scale": scale,
                "status": status,
                "evidence": "built",
                "measurement": {
                    "geometry": "measured-offline",
                    "silhouette": "measured-offline",
                    "normal": "measured-offline",
                    "hardware_fps": "not_checked",
                    "gameplay": "not_checked",
                },
                "settings": settings.to_dict(),
                "operations": [{"type": "simplify"}],
                "risks": _risk_flags(model),
                "stats": stats,
                "texture_support": payload.get(
                    "texture_support", "not_resolved"),
                "metrics": metrics,
                "validation": portable_validation,
                "recipe": recipe,
                "recipe_sha256": recipe_sha,
                "output_sha256": output_sha,
                "files": candidate_files + diff_files + baseline_files + [
                    _file(recipe_path, "recipe", f"{label}/recipe"),
                    _file(out_nif, "output", f"{label}/nif"),
                ],
            })
    if not candidates:
        raise ValidationError("no candidates were produced")
    context.emit("candidates_built", {"count": len(candidates)})
    all_files = []
    for entry in candidates:
        all_files.extend(entry.get("files") or [])
    return {
        "kind": "build_candidates",
        "asset_id": asset,
        "source_sha256": source_sha,
        "evidence": "built",
        "candidates": candidates,
        "baseline_files": baseline_files,
        "files": all_files,
    }


def _export_candidate(payload: dict, context: WorkerContext) -> dict:
    from niflod.importer import import_nif
    from niflod.recipes import apply_recipe, recipe_hash
    from niflod.exporter import export_model
    from niflod.validator import validate_exported

    source = payload["source_path"]
    recipe_path = payload["recipe_path"]
    expected = payload.get("expected_output_sha256")
    with open(recipe_path, "r", encoding="utf-8") as handle:
        recipe = json.load(handle)
    model = import_nif(source, game=payload.get("game", ""))
    context.check_cancel()
    optimized, info = apply_recipe(model, recipe, source_path=source)
    output_relative = payload.get("output_relative") or (
        "Data/" + os.path.basename(source))
    out_nif = context.path(output_relative)
    out_dir = os.path.dirname(out_nif)
    export = export_model(optimized, source, out_nif)
    from niflod.model import sha256_file
    output_sha = sha256_file(out_nif)
    if expected and output_sha != expected:
        raise ValidationError(
            "re-applying the recipe produced different bytes "
            f"({output_sha[:12]} != {expected[:12]})")
    context.check_cancel()
    validation = validate_exported(out_nif, optimized)
    if validation.get("status") != "passed":
        raise ValidationError(
            "exported NIF failed verification: "
            + "; ".join(validation.get("errors") or validation.get("failed")
                        or ["unknown error"]))
    recipe_out = os.path.join(context.staging, "recipe.json")
    shutil.copyfile(recipe_path, recipe_out)
    portable_validation = strip_host_paths(validation)
    report = {
        "source_sha256": model.source_sha256,
        "output_sha256": output_sha,
        "recipe_sha256": recipe_hash(recipe),
        "triangles": optimized.triangle_count,
        "vertices": optimized.vertex_count,
        "validation": portable_validation,
        "recipe_operations": info.get("operations", []),
    }
    report_path = os.path.join(context.staging, "optimization_report.json")
    with open(report_path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    return {
        "kind": "export_candidate",
        "source_sha256": model.source_sha256,
        "output_sha256": output_sha,
        "recipe_sha256": report["recipe_sha256"],
        "triangles": optimized.triangle_count,
        "vertices": optimized.vertex_count,
        "validation": portable_validation,
        "evidence": "built",
        "report": report,
        "files": [
            _file(out_nif, "output", output_relative),
            _file(recipe_out, "recipe", "recipe"),
            _file(report_path, "report", "optimization_report"),
        ],
    }


def _export_pack(payload: dict, context: WorkerContext) -> dict:
    from niflod.importer import import_nif
    from niflod.recipes import apply_recipe, recipe_hash
    from niflod.exporter import export_model
    from niflod.model import sha256_file
    from niflod.validator import validate_exported
    from studio.util import safe_relative

    assets = payload.get("assets") or []
    if not assets:
        raise ValidationError("pack export has no approved assets")
    files = []
    records = []
    for index, item in enumerate(assets):
        context.check_cancel()
        source = item["source_path"]
        recipe_path = item["recipe_path"]
        virtual = safe_relative(item["virtual_path"])
        with open(recipe_path, "r", encoding="utf-8") as handle:
            recipe = json.load(handle)
        model = import_nif(source, game=payload.get("game", ""))
        optimized, info = apply_recipe(model, recipe, source_path=source)
        output_relative = "Data/" + virtual
        output_path = context.path(output_relative)
        export_model(optimized, source, output_path)
        output_sha = sha256_file(output_path)
        expected = item.get("expected_output_sha256")
        if expected and output_sha != expected:
            raise ValidationError(
                f"{virtual}: recipe did not reproduce the candidate bytes")
        validation = validate_exported(output_path, optimized)
        if validation.get("status") != "passed":
            raise ValidationError(
                f"{virtual}: exported NIF failed verification: "
                + "; ".join(validation.get("errors") or ["unknown error"]))
        recipe_relative = "recipes/" + virtual + ".json"
        recipe_out = context.path(recipe_relative)
        shutil.copyfile(recipe_path, recipe_out)
        files.append(_file(output_path, "output", output_relative))
        files.append(_file(recipe_out, "recipe", recipe_relative))
        records.append({
            "virtual_path": virtual,
            "output_path": output_relative,
            "output_sha256": output_sha,
            "recipe_path": recipe_relative,
            "recipe_sha256": recipe_hash(recipe),
            "source_sha256": model.source_sha256,
            "source_basename": os.path.basename(source),
            "review": item.get("review"),
            "triangles_before": model.triangle_count,
            "triangles_after": optimized.triangle_count,
            "validation": strip_host_paths(validation),
            "recipe_operations": info.get("operations", []),
        })
    report = {"assets": records, "count": len(records),
              "evidence": "built"}
    report_path = os.path.join(context.staging, "pack_report.json")
    with open(report_path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(report, handle, indent=2, ensure_ascii=False)
        handle.write("\n")
    files.append(_file(report_path, "report", "pack_report"))
    return {
        "kind": "export_pack",
        "assets": records,
        "count": len(records),
        "evidence": "built",
        "files": files,
    }


def _verify_export(payload: dict, context: WorkerContext) -> dict:
    from niflod.importer import import_nif
    from niflod.recipes import apply_recipe
    from niflod.exporter import export_model
    from studio.util import safe_path, sha256_file, sha256_json

    export_dir = os.path.abspath(payload["export_dir"])
    source = payload["source_path"]
    manifest_path = payload["manifest_path"]
    with open(manifest_path, "r", encoding="utf-8") as handle:
        manifest = json.load(handle)
    failures = []
    expected_manifest = payload.get("expected_manifest_sha256")
    if expected_manifest and sha256_json(manifest) != expected_manifest:
        failures.append("manifest does not match the published canonical record")
    files = manifest.get("files") or []
    if not files:
        failures.append("manifest has no files")
    listed = set()
    for entry in files:
        relative = entry.get("path")
        if not relative:
            failures.append("manifest entry has no path")
            continue
        listed.add(str(relative).replace("\\", "/"))
        try:
            path = safe_path(export_dir, relative)
        except Exception as exc:  # noqa: BLE001
            failures.append(f"unsafe manifest path {relative!r}: {exc}")
            continue
        if not os.path.isfile(path):
            failures.append(f"missing: {relative}")
            continue
        if sha256_file(path) != entry.get("sha256"):
            failures.append(f"hash mismatch: {relative}")
            continue
        if os.path.getsize(path) != entry.get("size"):
            failures.append(f"size mismatch: {relative}")
    # Unlisted files are state the manifest does not cover and must fail.
    for root, _dirs, names in os.walk(export_dir):
        for name in names:
            full = os.path.join(root, name)
            relative = os.path.relpath(full, export_dir).replace("\\", "/")
            if relative == "manifest.json":
                continue
            if relative not in listed:
                failures.append(f"unlisted file: {relative}")
    context.check_cancel()
    assets = manifest.get("assets") or []
    if assets:
        sources = payload.get("sources") or {}
        winners = payload.get("pack_winners") or {}
        reproduced = []
        for asset in assets:
            virtual = asset.get("virtual_path")
            current_winner = winners.get(virtual)
            if current_winner and current_winner != asset.get("source_sha256"):
                failures.append(
                    f"the winning source changed for {virtual}")
            source = sources.get(virtual)
            if not source or not os.path.isfile(source):
                failures.append(f"missing current source for {virtual}")
                continue
            recipe_entry = next(
                (entry for entry in files
                 if entry.get("path") == asset.get("recipe_path")), None)
            output_entry = next(
                (entry for entry in files
                 if entry.get("path") == asset.get("output_path")), None)
            if recipe_entry is None or output_entry is None:
                failures.append(f"manifest asset is incomplete: {virtual}")
                continue
            recipe_path = safe_path(export_dir, recipe_entry["path"])
            with open(recipe_path, "r", encoding="utf-8") as handle:
                recipe_value = json.load(handle)
            model = import_nif(source, game=payload.get("game", ""))
            if model.source_sha256 != asset.get("source_sha256"):
                failures.append(f"source asset changed after export: {virtual}")
            optimized, _info = apply_recipe(
                model, recipe_value, source_path=source)
            temp = os.path.join(context.staging, "reproduced", "Data",
                                *str(virtual).split("/"))
            os.makedirs(os.path.dirname(temp), exist_ok=True)
            export_model(optimized, source, temp)
            actual = sha256_file(temp)
            ok = actual == output_entry.get("sha256")
            reproduced.append(ok)
            if not ok:
                failures.append(f"recipe did not reproduce {virtual}")
        return {
            "kind": "verify_export",
            "status": "passed" if not failures else "failed",
            "failures": failures,
            "reproducible": all(reproduced) if reproduced else False,
            "files_checked": len(files),
            "evidence": "measured-offline",
        }
    output = next((e for e in files if e.get("kind") == "output"), None)
    recipe = next((e for e in files if e.get("kind") == "recipe"), None)
    if output is None:
        failures.append("manifest has no output entry")
    if recipe is None:
        failures.append("manifest has no recipe entry")
    declared_output = (manifest.get("output") or {}).get("sha256")
    if output and declared_output and output.get("sha256") != declared_output:
        failures.append("output entry disagrees with the manifest output hash")
    reproducible = None
    if output and recipe:
        recipe_path = safe_path(export_dir, recipe["path"])
        with open(recipe_path, "r", encoding="utf-8") as handle:
            recipe_value = json.load(handle)
        model = import_nif(source, game=payload.get("game", ""))
        optimized, _info = apply_recipe(model, recipe_value,
                                        source_path=source)
        temp = os.path.join(context.staging, "reproduced",
                            os.path.basename(source))
        os.makedirs(os.path.dirname(temp), exist_ok=True)
        export_model(optimized, source, temp)
        actual = sha256_file(temp)
        reproducible = actual == output.get("sha256")
        if model.source_sha256 != (
                (manifest.get("source") or {}).get("sha256")
                or manifest.get("source_sha256")):
            failures.append("source asset changed after export")
        if not reproducible:
            failures.append("recipe did not reproduce the exported bytes")
    return {
        "kind": "verify_export",
        "status": "passed" if not failures else "failed",
        "failures": failures,
        "reproducible": reproducible,
        "files_checked": len(files),
        "evidence": "measured-offline",
    }


def run_payload(kind: str, payload: dict, staging: str,
                events_path: str | None = None,
                cancel_path: str | None = None) -> dict:
    context = WorkerContext(staging, events_path, cancel_path)
    try:
        return {"ok": True, "result": execute_task(kind, payload, context)}
    except Interrupted as exc:
        return {"ok": False, "cancelled": True, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - reported to the task record
        return {
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
            "traceback": traceback.format_exc(limit=12),
        }
