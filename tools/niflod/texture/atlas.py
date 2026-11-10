"""Simple deterministic texture atlas packer (shelf algorithm).

The atlas mapping is returned as JSON so the NIF module can rewrite UVs. No NIF
is modified here; atlas creation is an explicit recipe operation.
"""

from __future__ import annotations

import os

import numpy as np

from .image import TextureImage


class AtlasError(Exception):
    pass


def build_atlas(items: list[TextureImage], max_size: int = 2048,
                padding: int = 2, name: str = "atlas",
                require_compatible_alpha: bool = True) -> dict:
    if not items:
        raise AtlasError("no textures")
    alpha = {bool(item.has_alpha) for item in items}
    if require_compatible_alpha and len(alpha) > 1:
        raise AtlasError("textures mix alpha and opaque policies")
    ordered = sorted(items, key=lambda item: (-item.height, -item.width,
                                              item.path.lower()))
    x = y = padding
    shelf_h = 0
    placements = []
    for item in ordered:
        w, h = item.width, item.height
        if w + 2 * padding > max_size or h + 2 * padding > max_size:
            raise AtlasError(f"{item.path} does not fit in {max_size}px atlas")
        if x + w + padding > max_size:
            x = padding
            y += shelf_h + padding
            shelf_h = 0
        if y + h + padding > max_size:
            raise AtlasError("atlas is full")
        placements.append((item, x, y))
        x += w + padding
        shelf_h = max(shelf_h, h)
    width = max(p + item.width + padding for item, p, _ in placements)
    height = max(py + item.height + padding for item, _, py in placements)
    # Round up to a power of two for mip/GPU friendliness.
    def pow2(v):
        p = 1
        while p < v:
            p *= 2
        return p
    atlas_w, atlas_h = pow2(width), pow2(height)
    canvas = np.zeros((atlas_h, atlas_w, 4), dtype=np.uint8)
    canvas[..., 3] = 255
    mapping = []
    for item, px, py in placements:
        canvas[py:py + item.height, px:px + item.width] = item.rgba
        mapping.append({
            "source": item.path.replace("\\", "/"),
            "atlas": f"{name}.dds",
            "pixel_rect": [px, py, item.width, item.height],
            "uv_scale": [item.width / atlas_w, item.height / atlas_h],
            "uv_offset": [px / atlas_w, py / atlas_h],
        })
    used = sum(item.width * item.height for item, _, _ in placements)
    return {
        "name": name,
        "width": atlas_w,
        "height": atlas_h,
        "rgba": canvas,
        "mapping": mapping,
        "used_ratio": used / max(atlas_w * atlas_h, 1),
        "padding": padding,
    }
