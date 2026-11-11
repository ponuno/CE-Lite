"""Deterministic evidence collection.

The inspector always runs before any AI provider.  It produces a reproducible
evidence package (``source.json``, ``metrics.json``, views) from the source
hash and tool version.  It never edits the source and never calls a provider.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys

from . import AUTHOR_VERSION
from .schemas import sha256_json

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

MODEL_EXT = (".nif",)
TEXTURE_EXT = (".dds", ".png", ".tga")

MODEL_VIEWS = (
    ("front", "front", "shaded"),
    ("three_quarter", "three_quarter", "shaded"),
    ("wireframe", "three_quarter", "wireframe"),
    ("silhouette", "three_quarter", "silhouette"),
    ("uv", "three_quarter", "uv"),
    ("materials", "three_quarter", "material_ids"),
    ("normals", "three_quarter", "normals"),
)


class InspectionError(RuntimeError):
    pass


def asset_kind(path: str) -> str:
    lower = str(path).lower()
    if lower.endswith(MODEL_EXT):
        return "model"
    if lower.endswith(TEXTURE_EXT):
        return "texture"
    raise InspectionError(f"unsupported asset extension: {path}")


def sha256_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _relative(path: str) -> str:
    return str(path).replace("\\", "/")


def _write_json(value, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(value, handle, indent=2, sort_keys=True)
        handle.write("\n")
    return path


def _view_record(name: str, path: str, evidence_root: str) -> dict:
    relative = _relative(os.path.relpath(path, evidence_root))
    return {
        "name": name,
        "path": relative,
        "sha256": sha256_file(path),
        "mime": "image/png",
    }


def _render_model_views(model, views_dir: str) -> list[dict]:
    from niflod.renderer import TextureProvider, render, save_png

    os.makedirs(views_dir, exist_ok=True)
    textures = TextureProvider(model.game)
    views = []
    for name, view, mode in MODEL_VIEWS:
        try:
            result = render(model, view, size=256, mode=mode,
                            textures=textures)
            path = os.path.join(views_dir, f"{name}.png")
            save_png(result, path)
            views.append(_view_record(name, path, os.path.dirname(views_dir)))
        except Exception as exc:  # noqa: BLE001 - one view must not abort
            views.append({"name": name, "path": "", "error": str(exc)})
    return views


def _collision_report(path: str) -> dict:
    try:
        import nif as nif_mod
        with open(path, "rb") as handle:
            nif = nif_mod.NifFile(handle.read())
        shapes = nif.collision_shapes()
        return {
            "count": len(shapes),
            "types": sorted({shape.type for shape in shapes}),
            "triangles": sum(len(shape.indices) // 3 for shape in shapes),
            "vertices": sum(len(shape.vertices) for shape in shapes),
        }
    except Exception as exc:  # noqa: BLE001
        return {"count": 0, "types": [], "error": str(exc)}


def _sibling_model_links(path: str) -> tuple[list[str], list[str]]:
    """Existing LOD and animation siblings, discovered without the graph."""
    directory = os.path.dirname(os.path.abspath(path))
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    lods: list[str] = []
    animations: list[str] = []
    try:
        names = sorted(os.listdir(directory), key=str.lower)
    except OSError:
        return lods, animations
    for name in names:
        lower = name.lower()
        if lower.endswith(".nif") and lower != stem + ".nif" and \
                lower.startswith(stem) and "_lod" in lower:
            lods.append(name)
        elif lower.endswith(".kf"):
            anim_stem = os.path.splitext(lower)[0]
            if stem and (anim_stem.startswith(stem) or stem in anim_stem):
                animations.append(name)
    return lods, animations


def _screen_estimate(bounds_min, bounds_max, viewport: int = 240,
                     fov_deg: float = 60.0, distance: float = 10.0) -> dict:
    import math

    diagonal = math.sqrt(sum((float(bounds_max[i]) - float(bounds_min[i]))
                             ** 2 for i in range(3)))
    scale = viewport / (2.0 * distance * math.tan(math.radians(fov_deg) / 2))
    return {
        "bbox_diagonal": diagonal,
        "pixels_at_10m_240p": diagonal * scale,
        "viewport_height": viewport,
        "fov_deg": fov_deg,
    }


def inspect_model(path: str, out_dir: str, game: str = "",
                  render: bool = True, size: int = 256) -> dict:
    from niflod.importer import import_nif
    from niflod.metrics import metrics_report

    try:
        model = import_nif(path, game=game, allow_skinned=True)
    except Exception as exc:  # noqa: BLE001
        raise InspectionError(f"cannot import {os.path.basename(path)}: "
                              f"{exc}") from exc
    os.makedirs(out_dir, exist_ok=True)
    bounds_min, bounds_max = model.bounds()
    lods, animations = _sibling_model_links(path)
    metrics = metrics_report(model, model)
    metrics.update({
        "meshes": len(model.meshes),
        "materials": len(model.materials),
        "texture_references": sorted({
            texture for material in model.materials
            for texture in (material.texture, material.normal_texture)
            if texture
        }),
        "alpha_test_materials": sum(
            1 for material in model.materials if material.alpha_test),
        "alpha_blend_materials": sum(
            1 for material in model.materials if material.alpha_blend),
        "bounds": {"min": list(bounds_min), "max": list(bounds_max)},
        "screen_space": _screen_estimate(bounds_min, bounds_max),
        "collision": _collision_report(path),
        "skinned": bool(model.metadata.get("skinned")),
        "skinning": model.metadata.get("skinning"),
        "animations": animations,
        "lods": lods,
        "unsupported_shader_properties": sorted(
            model.metadata.get("unsupported_properties") or {}),
        "duplicate_geometry_indicators": _duplicate_indicators(model),
    })
    views = _render_model_views(model, os.path.join(out_dir, "views")) \
        if render else []
    evidence = {
        "kind": "model",
        "asset_id": os.path.basename(out_dir),
        "source": {
            "path": os.path.basename(path),
            "sha256": sha256_file(path),
            "bytes": os.path.getsize(path),
            "game": model.game,
        },
        "normalized_asset_hash": model.hash_normalized(),
        "tool_version": AUTHOR_VERSION,
        "options": {"render": bool(render), "size": int(size)},
        "metrics": metrics,
        "views": views,
        "materials": [material.to_dict() for material in model.materials],
    }
    _write_json(evidence, os.path.join(out_dir, "evidence.json"))
    _write_json(evidence["source"], os.path.join(out_dir, "source.json"))
    _write_json(metrics, os.path.join(out_dir, "metrics.json"))
    evidence["source_sha256"] = evidence["source"]["sha256"]
    return evidence


def _duplicate_indicators(model) -> list[str]:
    indicators = []
    hashes = {}
    for mesh in model.meshes:
        key = hashlib.sha256(
            mesh.positions.tobytes() + mesh.triangles.tobytes()).hexdigest()
        if key in hashes:
            indicators.append(f"{mesh.name} duplicates {hashes[key]}")
        else:
            hashes[key] = mesh.name
    return indicators


def inspect_texture(path: str, out_dir: str, game: str = "") -> dict:
    import numpy as np
    from niflod.texture.classify import classify
    from niflod.texture.image import load_texture
    from niflod.texture.text import detect_text, ocr_available

    try:
        image = load_texture(path, game=game)
    except Exception as exc:  # noqa: BLE001
        raise InspectionError(f"cannot load {os.path.basename(path)}: "
                              f"{exc}") from exc
    os.makedirs(out_dir, exist_ok=True)
    classification = classify(image, path=path)
    rgba = image.rgba
    alpha = rgba[..., 3]
    text_regions = []
    try:
        text_regions = detect_text(rgba)
    except Exception:  # noqa: BLE001
        pass
    normalized = hashlib.sha256(
        np.ascontiguousarray(rgba).tobytes()
        + json.dumps([image.width, image.height, image.source_format],
                     sort_keys=True).encode("utf-8")).hexdigest()
    views = []
    try:
        from niflod.texture.image import save_preview
        views_dir = os.path.join(out_dir, "views")
        os.makedirs(views_dir, exist_ok=True)
        preview = save_preview(image, os.path.join(views_dir, "source.png"))
        views.append(_view_record("source", preview, out_dir))
        alpha = rgba.copy()
        alpha[..., 0] = alpha[..., 1] = alpha[..., 2] = rgba[..., 3]
        alpha[..., 3] = 255
        alpha_path = os.path.join(views_dir, "alpha.png")
        from niflod.texture.image import TextureImage
        save_preview(TextureImage(path="alpha", rgba=alpha), alpha_path)
        views.append(_view_record("alpha", alpha_path, out_dir))
    except Exception:  # noqa: BLE001 - previews are optional evidence
        pass
    mips = max(1, int(image.mip_count))
    vram = sum(max(1, image.width >> level) * max(1, image.height >> level) * 4
               for level in range(mips))
    metrics = {
        "width": image.width,
        "height": image.height,
        "mip_count": mips,
        "format": image.source_format,
        "bytes": image.source_bytes,
        "alpha": bool(image.has_alpha),
        "alpha_coverage": float(np.mean(alpha > 8)),
        "semantic": classification["semantic"],
        "normal_map": classification["semantic"] == "normal",
        "text_indicators": {
            "region_count": len(text_regions),
            "ocr_available": bool(ocr_available()),
            "regions": text_regions,
        },
        "estimated_vram": vram,
        "power_of_two": classification.get("power_of_two", False),
        "used_by_models": [],
    }
    evidence = {
        "kind": "texture",
        "asset_id": os.path.basename(out_dir),
        "source": {
            "path": os.path.basename(path),
            "sha256": sha256_file(path),
            "bytes": os.path.getsize(path),
            "game": game,
        },
        "normalized_asset_hash": normalized,
        "tool_version": AUTHOR_VERSION,
        "options": {},
        "metrics": metrics,
        "views": views,
        "classification": classification,
    }
    _write_json(evidence, os.path.join(out_dir, "evidence.json"))
    _write_json(evidence["source"], os.path.join(out_dir, "source.json"))
    _write_json(metrics, os.path.join(out_dir, "metrics.json"))
    evidence["source_sha256"] = evidence["source"]["sha256"]
    return evidence


def inspect_asset(path: str, out_dir: str, game: str = "",
                  render: bool = True, size: int = 256) -> dict:
    kind = asset_kind(path)
    if kind == "model":
        return inspect_model(path, out_dir, game=game, render=render,
                             size=size)
    return inspect_texture(path, out_dir, game=game)


def evidence_hash(evidence: dict) -> str:
    return sha256_json(evidence)
