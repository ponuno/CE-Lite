"""Octahedral-style impostor atlas generation.

The renderer samples N yaw/elevation directions around the model. Each view is
packed into one alpha-capable atlas and the resulting JSON records the camera
direction and UV rectangle per view, ready for a runtime octahedral impostor
shader. The tool also reports silhouette coverage per view and the packed atlas
coverage so holes/overdraw can be checked without the game.

This module does not generate the runtime shader; it produces the deterministic
atlas, mapping and metrics the shader consumes.
"""

from __future__ import annotations

import json
import math
import os

import numpy as np

from .importer import import_nif
from .renderer import render, save_png
from .texture.atlas import build_atlas
from .texture.image import TextureImage, save_texture
from .texture import resize as tex_resize


def _direction(index: int, count: int, elevation_deg: float):
    # Views 0..count-1 are evenly spaced around Z; elevation is fixed.
    angle = 2.0 * math.pi * index / max(1, count)
    elevation = math.radians(elevation_deg)
    return (math.cos(angle) * math.cos(elevation),
            math.sin(angle) * math.cos(elevation),
            math.sin(elevation))


def build_impostor_atlas(source_path: str, out_dir: str, views: int = 8,
                         size: int = 128, elevation_deg: float = 20.0,
                         name: str = "impostor", game: str = "") -> dict:
    views = max(1, int(views))
    size = max(16, int(size))
    model = import_nif(source_path, game=game)
    images = []
    view_info = []
    for index in range(views):
        direction = _direction(index, views, elevation_deg)
        result = render(model, f"octa_{index}", size=size, mode="shaded",
                        view_spec={"kind": "ortho", "dir": direction})
        rgba = result["rgba"]
        coverage = result["coverage"]
        coverage_ratio = float(coverage.mean()) if coverage.size else 0.0
        alpha = rgba[..., 3].astype(np.float64) / 255.0
        view_info.append({
            "index": index,
            "direction": [float(v) for v in direction],
            "coverage": coverage_ratio,
            "alpha_coverage": (float((alpha > 0.5).mean())
                               if alpha.size else 0.0),
            "mean_alpha": float(alpha.mean()) if alpha.size else 0.0,
        })
        images.append(TextureImage(path=f"view_{index}",
                                   rgba=np.ascontiguousarray(rgba)))
    atlas = build_atlas(images, max_size=max(size * 4, 512), padding=2,
                        name=name)
    mapping = []
    for entry, info in zip(atlas["mapping"], view_info):
        mapping.append({
            "view": info["index"],
            "direction": info["direction"],
            "source": info["index"],
            "pixel_rect": entry["pixel_rect"],
            "uv_scale": entry["uv_scale"],
            "uv_offset": entry["uv_offset"],
            "coverage": info["coverage"],
            "alpha_coverage": info["alpha_coverage"],
        })
    os.makedirs(out_dir, exist_ok=True)
    atlas_name = f"{name}.dds"
    atlas_host = os.path.join(out_dir, atlas_name)
    levels = tex_resize.generate_mipmaps(atlas["rgba"],
                                         semantic="diffuse")[0]
    written = save_texture(TextureImage(path=atlas_name,
                                        rgba=atlas["rgba"]),
                           atlas_host, fmt="dxt5", mipmaps=levels)
    preview = os.path.join(out_dir, "atlas_preview.png")
    save_png({"rgba": atlas["rgba"]}, preview)
    coverage = [info["coverage"] for info in view_info]
    alpha_coverage = [info["alpha_coverage"] for info in view_info]
    report = {
        "source": os.path.abspath(source_path),
        "atlas": written,
        "texture": atlas_name,
        "preview": os.path.abspath(preview),
        "views": views,
        "size": size,
        "elevation_deg": elevation_deg,
        "atlas_width": atlas["width"],
        "atlas_height": atlas["height"],
        "used_ratio": atlas["used_ratio"],
        "mapping": mapping,
        "coverage": {
            "min": float(min(coverage)) if coverage else 0.0,
            "max": float(max(coverage)) if coverage else 0.0,
            "mean": float(np.mean(coverage)) if coverage else 0.0,
        },
        "alpha_coverage": {
            "min": float(min(alpha_coverage)) if alpha_coverage else 0.0,
            "max": float(max(alpha_coverage)) if alpha_coverage else 0.0,
            "mean": float(np.mean(alpha_coverage)) if alpha_coverage else 0.0,
        },
        "triangles_before": model.triangle_count,
        "status": "ok",
        "note": "runtime shader consumes mapping[]; no NIF is modified",
    }
    json_path = os.path.join(out_dir, "impostor_atlas.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    report["mapping_path"] = os.path.abspath(json_path)
    return report


def export_impostor_atlas(source_path: str, out_dir: str, views: int = 8,
                          size: int = 128, name: str = "impostor",
                          game: str = "") -> dict:
    return build_impostor_atlas(source_path, out_dir, views=views, size=size,
                                name=name, game=game)
