"""Linked texture LOD planning/export.

Geometry LOD without texture LOD often trades triangles for the same texture
bandwidth. This module maps model LOD levels to texture resolutions, mip bias
and a deterministic recipe per level. Sign/text textures get a minimum
resolution; normal maps keep a little more detail than diffuse by default.
"""

from __future__ import annotations

import json
import os

from . import metrics as tex_metrics
from . import resize as tex_resize
from .classify import classify
from .image import (TextureImage, load_texture, load_texture_from_game,
                    save_texture)

DEFAULT_SCALES = (1.0, 0.75, 0.5, 0.25)
SEMANTIC_SCALES = {
    "normal": (1.0, 0.75, 0.5, 0.25),
    "sign_text": (1.0, 1.0, 0.75, 0.5),
    "ui": (1.0, 1.0, 0.75, 0.5),
    "foliage": (1.0, 0.6, 0.35, 0.2),
    "diffuse": (1.0, 0.75, 0.5, 0.25),
    "gloss": (1.0, 0.6, 0.35, 0.2),
    "specular": (1.0, 0.6, 0.35, 0.2),
    "alpha_mask": (1.0, 0.75, 0.5, 0.25),
    "glow": (1.0, 0.75, 0.5, 0.25),
}


def _load(path: str, game: str) -> TextureImage:
    return load_texture(path) if os.path.isfile(path) else \
        load_texture_from_game(path, game)


def plan_texture_lods(textures: list[str], game: str = "",
                      scales=None, text_regions=None) -> dict:
    scales = scales or DEFAULT_SCALES
    plans = []
    for path in textures:
        image = _load(path, game)
        semantic = classify(image, path)["semantic"]
        semantic_scales = SEMANTIC_SCALES.get(semantic, scales)
        lods = []
        for i, base_scale in enumerate(semantic_scales):
            requested = float(scales[i]) if i < len(scales) else 1.0
            if semantic in ("sign_text", "ui"):
                factor = float(base_scale)
            else:
                factor = min(float(base_scale), requested)
            factor = max(0.05, min(1.0, factor))
            width, height = tex_resize.fit_dimensions(image.width,
                                                      image.height, factor, 4)
            minimum = None
            if text_regions:
                mins = [r.get("minimum_resolution") for r in text_regions
                        if r.get("minimum_resolution")]
                if mins:
                    minimum = [max(m[0] for m in mins),
                               max(m[1] for m in mins)]
                    if minimum:
                        width = max(width, minimum[0])
                        height = max(height, minimum[1])
            lods.append({
                "name": f"LOD{i}",
                "ratio": factor,
                "resolution": [width, height],
                "mip_bias": 0.0 if i == 0 else min(1.0, i * 0.35),
                "minimum_resolution": minimum,
                "recipe_operations": [
                    {"type": "resize", "width": width, "height": height,
                     "semantic": semantic, "filter": "auto"},
                    {"type": "generate_mipmaps", "alpha_coverage": True},
                ],
            })
        plans.append({
            "path": path.replace("\\", "/"),
            "semantic": semantic,
            "source_resolution": [image.width, image.height],
            "lods": lods,
        })
    return {"textures": plans,
            "note": "apply these operations through texture recipes; do not "
                    "resize shared textures per model without an override"}


def export_texture_lods(source_path: str, out_dir: str, game: str = "",
                        scales=None, semantic: str | None = None,
                        text_regions=None) -> dict:
    image = _load(source_path, game)
    semantic = semantic or classify(image, source_path)["semantic"]
    scales = scales or SEMANTIC_SCALES.get(semantic, DEFAULT_SCALES)
    os.makedirs(out_dir, exist_ok=True)
    stem = os.path.splitext(os.path.basename(source_path))[0]
    results = []
    for i, factor in enumerate(scales):
        width, height = tex_resize.fit_dimensions(image.width, image.height,
                                                  float(factor), 4)
        current, warnings = tex_resize.resize(
            image, width, height, semantic=semantic,
            text_regions=text_regions or [])
        levels, mip_stats = tex_resize.generate_mipmaps(current, semantic)
        path = os.path.join(out_dir, f"{stem}_lod{i}.dds")
        written = save_texture(
            TextureImage(path=image.path, rgba=current,
                         source_format=image.source_format),
            path, fmt="auto", mipmaps=levels)
        metrics = tex_metrics.compare(
            image.rgba, current, semantic, text_regions or [],
            image.source_bytes, written["bytes"], image.mip_count, len(levels))
        acceptance = tex_metrics.acceptance(metrics)
        results.append({
            "name": f"LOD{i}",
            "ratio": factor,
            "resolution": [width, height],
            "output": written,
            "metrics": metrics,
            "status": acceptance["status"],
            "warnings": warnings,
        })
    report = {"source": os.path.abspath(source_path), "semantic": semantic,
              "lods": results}
    with open(os.path.join(out_dir, "texture_lod_report.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    return report
