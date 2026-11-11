"""Runtime packaging scaffold: optimized NIF/DDS -> per-asset F3M/T3X.

This stage intentionally does not pretend to build a W5M world.  It packages
each validated overlay asset into the runtime formats the CE-Lite viewer can
consume and records every source/output hash in ``runtime/manifest.json``.
Area/world packaging remains a separate, later stage.
"""

from __future__ import annotations

import os
import shutil
import sys

from . import CONVERTER_VERSION
from .util import (dump_json, load_json, normalize_virtual, sha256_file)

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
_ASSETS = os.path.join(_TOOLS, "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)


def _texture_key(path: str) -> str:
    value = str(path or "").replace("\\", "/").lstrip("/")
    if value.lower().startswith("data/"):
        value = value[5:]
    try:
        return normalize_virtual(value).lower()
    except Exception:  # noqa: BLE001
        return value.lower()


def _read_nif_scene(path: str):
    import nif as nif_mod
    with open(path, "rb") as handle:
        data = handle.read()
    return nif_mod.NifFile(data).scene()


def _resolved_source(scratch_dir: str, resolved: dict) -> str | None:
    if resolved.get("source_type") != "bsa":
        return resolved.get("source_path")
    try:
        import bsa as bsa_mod
        archive = bsa_mod.open_cached(resolved["source_path"])
        entry = archive.find(resolved.get("inner") or resolved["virtual_path"])
        if entry is None:
            return None
        data = archive.read(entry)
        os.makedirs(scratch_dir, exist_ok=True)
        suffix = os.path.splitext(resolved["virtual_path"])[1].lower() or ".bin"
        path = os.path.join(scratch_dir, (resolved.get("sha256") or "entry")[:16]
                            + suffix)
        with open(path, "wb") as handle:
            handle.write(data)
        return path
    except Exception:  # noqa: BLE001
        return None


def _package_textures(build_dir: str, runtime_new: str,
                      scratch_dir: str,
                      overlay_textures: list[dict],
                      resolved_index: dict[str, dict],
                      references: dict[str, list[str]],
                      warnings: list[str]) -> dict:
    import convert_textures

    try:
        tex3ds = convert_textures.find_tex3ds()
    except SystemExit as exc:
        warnings.append(str(exc))
        tex3ds = None
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"tex3ds is unavailable: {exc}")
        tex3ds = None

    overlay_by_key = {_texture_key(item["path"]): item
                      for item in overlay_textures}
    textures = []
    for key in sorted(references):
        if not key.lower().endswith(".dds"):
            warnings.append(
                f"texture packaging skipped (not DDS): {references[key][0]}")
            continue
        if not tex3ds:
            continue
        overlay_entry = overlay_by_key.get(key)
        if overlay_entry:
            virtual = overlay_entry["path"]
            source = os.path.join(build_dir, "overlay", *virtual.split("/"))
            source_entry = overlay_entry
        else:
            resolved = resolved_index.get(key)
            if not resolved or not resolved.get("source_path"):
                warnings.append(
                    f"texture is not present in the VFS: {references[key][0]}")
                continue
            virtual = resolved["virtual_path"]
            source = _resolved_source(scratch_dir, resolved)
            if not source:
                warnings.append(f"cannot read texture source: {virtual}")
                continue
            source_entry = resolved
        if not os.path.isfile(source):
            warnings.append(f"texture source is missing: {virtual}")
            continue
        item = convert_textures.Source(
            path=virtual, size=os.path.getsize(source), archive=None,
            entry=None, loose=source)
        try:
            info = convert_textures.convert_one(
                item, runtime_new, 4096, "auto-etc1", True, False, tex3ds, [])
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"texture packaging failed: {virtual}: {exc}")
            continue
        output = info.get("output")
        if output:
            output = os.path.join(runtime_new, *str(output).split("/"))
        if not output or not os.path.isfile(output):
            warnings.append(f"texture packaging produced no file: {virtual}")
            continue
        relative = os.path.relpath(output, runtime_new).replace("\\", "/")
        textures.append({
            "virtual_path": virtual,
            "output": relative,
            "source_sha256": source_entry.get("sha256"),
            "output_sha256": sha256_file(output),
            "bytes": os.path.getsize(output),
            "width": info.get("width"),
            "height": info.get("height"),
            "recipe_id": (overlay_entry or {}).get("recipe_id"),
            "validation": "passed",
            "from_overlay": bool(overlay_entry),
        })
    return {"textures": textures, "tex3ds": tex3ds}


def _collect_references(build_dir: str, entries: list[dict],
                        warnings: list[str]) -> tuple[dict[str, list[str]],
                                                       dict[str, object]]:
    references: dict[str, list[str]] = {}
    scenes = {}
    for entry in entries:
        if entry.get("kind") != "model":
            continue
        virtual = entry["path"]
        source = os.path.join(build_dir, "overlay", *virtual.split("/"))
        try:
            scene = _read_nif_scene(source)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"model packaging failed: {virtual}: {exc}")
            continue
        scenes[virtual.lower()] = scene
        for mesh in scene.meshes:
            for attribute in ("texture", "normal_texture"):
                value = getattr(mesh, attribute, None)
                if not value:
                    continue
                key = _texture_key(value)
                references.setdefault(key, [])
                if value not in references[key]:
                    references[key].append(value)
    return references, scenes


def _package_models(build_dir: str, runtime_new: str, entries: list[dict],
                    texture_entries: list[dict], scenes: dict,
                    warnings: list[str]) -> list[dict]:
    import f3m

    texture_by_path = {
        _texture_key(item["virtual_path"]): item for item in texture_entries
    }
    models = []
    for entry in entries:
        if entry.get("kind") != "model":
            continue
        virtual = entry["path"]
        scene = scenes.get(virtual.lower())
        if scene is None:
            continue
        rewritten = []
        for mesh in scene.meshes:
            for attribute in ("texture", "normal_texture"):
                value = getattr(mesh, attribute, None)
                if not value:
                    continue
                packaged = texture_by_path.get(_texture_key(value))
                if packaged:
                    setattr(mesh, attribute, packaged["output"])
                    rewritten.append({"from": value,
                                      "to": packaged["output"]})
                elif value and not str(value).lower().endswith(".t3x"):
                    warnings.append(
                        f"{virtual}: texture is not packaged: {value}")
        stem = os.path.splitext(virtual)[0]
        output = os.path.join(runtime_new, *stem.split("/")) + ".f3m"
        os.makedirs(os.path.dirname(output), exist_ok=True)
        try:
            lo, hi = f3m.write_f3m(output, scene.meshes, flip_v=True)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"F3M packaging failed: {virtual}: {exc}")
            continue
        relative = os.path.relpath(output, runtime_new).replace("\\", "/")
        models.append({
            "virtual_path": virtual,
            "output": relative,
            "source_sha256": entry.get("sha256"),
            "output_sha256": sha256_file(output),
            "bytes": os.path.getsize(output),
            "bounds_min": lo,
            "bounds_max": hi,
            "textures": rewritten,
            "recipe_id": entry.get("recipe_id"),
            "validation": "passed",
        })
    return models


def package_build(build_dir: str, target: str | None = None,
                  *, keep_previous: bool = True) -> dict:
    build = os.path.abspath(build_dir)
    manifest = load_json(os.path.join(build, "build_manifest.json"))
    overlay_manifest_path = os.path.join(build, "overlay_manifest.json")
    if not os.path.isfile(overlay_manifest_path):
        raise ValueError(f"build has no overlay manifest: {build_dir}")
    overlay_manifest = load_json(overlay_manifest_path)
    entries = list(overlay_manifest.get("entries") or [])
    target_value = target or (manifest.get("target") or {}).get(
        "platform") or "n3ds-fnv"
    warnings: list[str] = []
    resolved_vfs = load_json(os.path.join(build, "resolved_vfs.json")) \
        if os.path.isfile(os.path.join(build, "resolved_vfs.json")) else {}
    resolved_index = {
        str(item.get("virtual_path", "")).lower(): item
        for item in resolved_vfs.get("files", [])
    }
    references, scenes = _collect_references(build, entries, warnings)
    model_entries = [entry for entry in entries
                     if entry.get("kind") == "model"]
    overlay_textures = [entry for entry in entries
                        if entry.get("kind") == "texture"]
    runtime_new = os.path.join(build, f".runtime-{os.getpid()}")
    scratch_dir = os.path.join(build, f".package-scratch-{os.getpid()}")
    if os.path.isdir(runtime_new):
        shutil.rmtree(runtime_new)
    if os.path.isdir(scratch_dir):
        shutil.rmtree(scratch_dir)
    os.makedirs(runtime_new)
    try:
        textures = _package_textures(build, runtime_new, scratch_dir,
                                     overlay_textures,
                                     resolved_index, references, warnings)
        texture_entries = textures["textures"]
        models = _package_models(build, runtime_new, model_entries,
                                 texture_entries, scenes, warnings)
        runtime_manifest = {
            "kind": "ce-lite-runtime-manifest",
            "version": 1,
            "converter_version": CONVERTER_VERSION,
            "status": ("passed" if not warnings else "partial"),
            "scope": "per-asset",
            "target": target_value,
            "profile": manifest.get("profile"),
            "build_id": manifest.get("build_id"),
            "counts": {
                "models": len(models),
                "textures": len(texture_entries),
                "warnings": len(warnings),
            },
            "models": models,
            "textures": texture_entries,
            "warnings": sorted(set(warnings)),
            "limits": {
                "world_packaging": False,
                "w5m": False,
                "note": ("per-asset F3M/T3X staging; area/world W5M packaging "
                         "is a later phase"),
            },
        }
        dump_json(runtime_manifest, os.path.join(runtime_new, "manifest.json"),
                  sort_keys=True)
        runtime = os.path.join(build, "runtime")
        previous = runtime + ".previous"
        if os.path.isdir(runtime):
            if os.path.exists(previous):
                shutil.rmtree(previous)
            os.replace(runtime, previous)
        os.replace(runtime_new, runtime)
        overlay_runtime = os.path.join(build, "overlay", "runtime")
        if os.path.isdir(overlay_runtime):
            shutil.rmtree(overlay_runtime)
        shutil.copytree(runtime, overlay_runtime)
        overlay_manifest["runtime_manifest"] = "runtime/manifest.json"
        overlay_manifest["runtime"] = runtime_manifest["counts"]
        dump_json(overlay_manifest, overlay_manifest_path, sort_keys=True)
        dump_json(overlay_manifest, os.path.join(
            build, "overlay", "manifest.json"), sort_keys=True)
        shutil.rmtree(scratch_dir, ignore_errors=True)
        return {
            **runtime_manifest,
            "out": runtime,
            "overlay_runtime": overlay_runtime,
        }
    except Exception:
        shutil.rmtree(runtime_new, ignore_errors=True)
        shutil.rmtree(scratch_dir, ignore_errors=True)
        raise
