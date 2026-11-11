"""Post-build validation and deterministic recipe verification."""

from __future__ import annotations

import os
import sys
import tempfile
from hashlib import sha256

from .overlay import verify_overlay
from .util import dump_json, load_json, sha256_file

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)


def _load(path: str, default=None):
    return load_json(path) if os.path.isfile(path) else default


def _check_sources(manifest: dict) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    checked = 0
    for source in manifest.get("sources", []):
        path = source.get("path")
        virtual = source.get("virtual_path")
        source_type = source.get("source_type", "loose")
        if not path:
            continue
        expected = str(source.get("sha256") or "")
        if source_type == "bsa":
            if not os.path.isfile(path):
                warnings.append(f"source archive is no longer present: {virtual}")
                continue
            try:
                import bsa as bsa_mod
                archive = bsa_mod.open_cached(path)
                entry = archive.find(source.get("inner") or virtual)
                if entry is None:
                    errors.append(f"BSA entry disappeared: {virtual}")
                    continue
                actual = sha256(archive.read(entry)).hexdigest()
            except Exception as exc:  # noqa: BLE001
                errors.append(f"cannot re-read BSA source {virtual}: {exc}")
                continue
            if expected and actual != expected:
                errors.append(f"source entry changed since the build: {virtual}")
            checked += 1
            continue
        if not os.path.isfile(path):
            warnings.append(f"source is no longer present: {virtual}")
            continue
        actual = sha256_file(path)
        if expected and actual != expected:
            errors.append(f"source changed since the build: {virtual}")
        checked += 1
    return {"checked": checked, "errors": errors, "warnings": warnings}


def _check_overlay_assets(overlay_manifest: dict, overlay_root: str) -> dict:
    errors: list[str] = []
    warnings: list[str] = []
    checks: list[dict] = []
    for entry in overlay_manifest.get("entries", []):
        path = os.path.join(overlay_root, *entry["path"].split("/"))
        kind = entry.get("kind")
        if not os.path.isfile(path):
            errors.append(f"missing overlay asset: {entry['path']}")
            checks.append({"name": "overlay_asset", "path": entry["path"],
                           "ok": False})
            continue
        if kind == "model":
            from niflod.validator import nif_health
            health = nif_health(path)
            ok = bool(health.get("ok"))
            checks.append({"name": "nif_health", "path": entry["path"],
                           "ok": ok,
                           "errors": health.get("errors", []),
                           "warnings": health.get("warnings", [])})
            if not ok:
                errors.extend(f"{entry['path']}: {message}"
                              for message in health.get("errors", []))
            else:
                warnings.extend(f"{entry['path']}: {message}"
                                for message in health.get("warnings", []))
        elif kind == "texture":
            try:
                from niflod.texture.image import load_texture
                image = load_texture(path)
                ok = image.width > 0 and image.height > 0
                checks.append({"name": "texture_decode", "path": entry["path"],
                               "ok": ok,
                               "resolution": [image.width, image.height]})
                if not ok:
                    errors.append(f"texture decoded to an empty image: "
                                  f"{entry['path']}")
            except Exception as exc:  # noqa: BLE001
                checks.append({"name": "texture_decode", "path": entry["path"],
                               "ok": False, "error": str(exc)})
                errors.append(f"{entry['path']}: {exc}")
    return {"errors": errors, "warnings": warnings, "checks": checks}


def validate_build(build_dir: str, out_dir: str | None = None) -> dict:
    build = os.path.abspath(build_dir)
    manifest = _load(os.path.join(build, "build_manifest.json"), {}) or {}
    overlay_manifest = _load(os.path.join(build, "overlay_manifest.json"),
                             {}) or {}
    overlay_root = os.path.join(build, "overlay")
    if not manifest:
        raise ValueError(f"not a converter build directory: {build_dir}")
    if not os.path.isdir(overlay_root):
        raise ValueError(f"build has no overlay directory: {build_dir}")

    integrity = verify_overlay(overlay_root, overlay_manifest)
    sources = _check_sources(manifest)
    assets = _check_overlay_assets(overlay_manifest, overlay_root)
    errors = list(integrity.get("errors", [])) + sources["errors"] + \
        assets["errors"]
    warnings = list(integrity.get("warnings", [])) + sources["warnings"] + \
        assets["warnings"]
    report = {
        "kind": "ce-lite-validation-report",
        "version": 1,
        "status": "failed" if errors else (
            "needs_review" if warnings else "passed"),
        "build_id": manifest.get("build_id"),
        "overlay_files": integrity.get("entries", 0),
        "sources_checked": sources["checked"],
        "failed": [error.split(":")[0] for error in errors],
        "errors": errors,
        "warnings": warnings,
        "checks": [
            {"name": "overlay_integrity", "ok": not integrity["errors"]},
            {"name": "source_integrity", "ok": not sources["errors"]},
            {"name": "overlay_assets", "ok": not assets["errors"]},
            *assets["checks"],
        ],
    }
    destination = os.path.join(out_dir or os.path.join(build, "validation"),
                               "validation_report.json")
    dump_json(report, destination, sort_keys=True)
    report["report"] = destination
    return report


def _source_index(manifest: dict) -> dict[str, dict]:
    result = {}
    for source in manifest.get("sources", []):
        virtual = str(source.get("virtual_path") or "").lower()
        if virtual and source.get("path"):
            result[virtual] = source
    return result


def _materialize_verify_source(source: dict, directory: str) -> str | None:
    if source.get("source_type") != "bsa":
        return source.get("path")
    try:
        import bsa as bsa_mod
        archive = bsa_mod.open_cached(source["path"])
        entry = archive.find(source.get("inner") or source["virtual_path"])
        if entry is None:
            return None
        os.makedirs(directory, exist_ok=True)
        suffix = os.path.splitext(source["virtual_path"])[1] or ".bin"
        path = os.path.join(directory, "source" + suffix)
        with open(path, "wb") as handle:
            handle.write(archive.read(entry))
        return path
    except Exception:  # noqa: BLE001
        return None


def verify_build(build_dir: str, out_dir: str | None = None) -> dict:
    build = os.path.abspath(build_dir)
    manifest = _load(os.path.join(build, "build_manifest.json"), {}) or {}
    validation = validate_build(build, out_dir=out_dir)
    sources = _source_index(manifest)
    used = _load(os.path.join(build, "recipes_used.json"), {}) or {}
    errors = list(validation.get("errors", []))
    warnings = list(validation.get("warnings", []))
    checks: list[dict] = []
    verified = 0
    for entry in used.get("entries", []):
        virtual = str(entry.get("path") or "")
        source_record = sources.get(virtual.lower())
        recipe_relative = entry.get("recipe")
        if not source_record or not recipe_relative:
            warnings.append(f"cannot reapply {virtual}: source/recipe missing")
            continue
        recipe_path = os.path.join(build, *str(recipe_relative).split("/"))
        if not os.path.isfile(recipe_path):
            warnings.append(f"recipe copy is missing: {recipe_relative}")
            continue
        expected = str(entry.get("output_sha256") or "")
        try:
            with tempfile.TemporaryDirectory(prefix="ce-convert-verify-") as td:
                source = _materialize_verify_source(source_record, td)
                if not source or not os.path.isfile(source):
                    errors.append(f"cannot read source for verify: {virtual}")
                    checks.append({"name": "reapply", "path": virtual,
                                   "ok": False})
                    continue
                if entry.get("kind") == "model":
                    from niflod.recipes import apply_recipe_file
                    report = apply_recipe_file(source, recipe_path, td)
                    output = (report.get("output") or {}).get("output")
                else:
                    from niflod.texture.recipes import apply_texture_recipe
                    report = apply_texture_recipe(source, recipe_path, td,
                                                  write_copy=False)
                    output = (report.get("output") or {}).get("path")
                if not output or not os.path.isfile(output):
                    errors.append(f"verify did not produce output: {virtual}")
                    checks.append({"name": "reapply", "path": virtual,
                                   "ok": False})
                    continue
                actual = sha256_file(output)
                ok = not expected or actual == expected
                checks.append({
                    "name": "reapply", "path": virtual, "ok": ok,
                    "expected_sha256": expected, "actual_sha256": actual,
                    "status": report.get("status"),
                })
                if not ok:
                    errors.append(f"reapplied output hash differs: {virtual}")
                elif report.get("status") != "passed":
                    warnings.append(
                        f"reapply succeeded but report status is "
                        f"{report.get('status')}: {virtual}")
                verified += 1
        except Exception as exc:  # noqa: BLE001
            errors.append(f"cannot reapply {virtual}: {exc}")
            checks.append({"name": "reapply", "path": virtual, "ok": False,
                           "error": str(exc)})
    report = {
        "kind": "ce-lite-verification-report",
        "version": 1,
        "status": "failed" if errors else (
            "needs_review" if warnings else "passed"),
        "build_id": manifest.get("build_id"),
        "verified_recipes": verified,
        "failed": [error.split(":")[0] for error in errors],
        "errors": errors,
        "warnings": warnings,
        "checks": checks,
        "validation": validation,
    }
    destination = os.path.join(out_dir or os.path.join(build, "validation"),
                               "verification_report.json")
    dump_json(report, destination, sort_keys=True)
    report["report"] = destination
    return report
