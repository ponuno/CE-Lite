"""Particle/foliage helpers: atlas, alpha coverage, spawn rate and overdraw.

The runtime cost of particles and foliage is dominated by blended overdraw, not
triangle count. These deterministic helpers estimate screen coverage, cap spawn
rates for a particle budget, and pack particle textures into an alpha-aware
atlas with per-frame coverage metrics.
"""

from __future__ import annotations

import json
import os

import numpy as np

from .texture.atlas import build_atlas
from .texture.image import TextureImage, save_texture
from .texture import resize as tex_resize


def overdraw_estimate(particles: int, quad_px: float,
                      screen=(400, 240), alpha_coverage: float = 0.5,
                      max_ratio: float = 2.0) -> dict:
    particles = max(0, int(particles))
    screen_area = max(1.0, float(screen[0]) * float(screen[1]))
    quad_area = max(0.0, float(quad_px) ** 2)
    coverage = min(max(float(alpha_coverage), 0.0), 1.0)
    covered = particles * quad_area * coverage
    ratio = covered / screen_area
    return {
        "particles": particles,
        "quad_px": float(quad_px),
        "screen": [int(screen[0]), int(screen[1])],
        "alpha_coverage": coverage,
        "covered_px": covered,
        "overdraw_ratio": ratio,
        "budget_ratio": float(max_ratio),
        "status": "ok" if ratio <= max_ratio else "over_budget",
    }


def spawn_rate_policy(target_visible: int, lifetime_s: float,
                      max_spawn_per_s: float | None = None) -> dict:
    target = max(0, int(target_visible))
    lifetime = max(float(lifetime_s), 1e-6)
    rate = target / lifetime
    if max_spawn_per_s is not None:
        rate = min(rate, max(0.0, float(max_spawn_per_s)))
    return {
        "target_visible": target,
        "lifetime_s": lifetime,
        "spawn_per_s": rate,
        "max_alive": max(target, int(round(rate * lifetime))),
        "capped": (max_spawn_per_s is not None
                   and target / lifetime > float(max_spawn_per_s)),
    }


def build_particle_atlas(images: list[TextureImage], out_dir: str,
                         max_size: int = 1024, padding: int = 2,
                         name: str = "particles") -> dict:
    if not images:
        raise ValueError("no particle images")
    atlas = build_atlas(images, max_size=max_size, padding=padding,
                        name=name, require_compatible_alpha=False)
    os.makedirs(out_dir, exist_ok=True)
    atlas_name = f"{name}.dds"
    levels = tex_resize.generate_mipmaps(atlas["rgba"],
                                         semantic="diffuse")[0]
    written = save_texture(TextureImage(path=atlas_name, rgba=atlas["rgba"]),
                           os.path.join(out_dir, atlas_name), fmt="dxt5",
                           mipmaps=levels)
    mapping = []
    for entry in atlas["mapping"]:
        rect = entry["pixel_rect"]
        x, y, w, h = rect
        tile = atlas["rgba"][y:y + h, x:x + w]
        alpha = tile[..., 3].astype(np.float64) / 255.0
        mapping.append({**entry, "atlas": atlas_name,
                        "alpha_coverage": float((alpha > 0.5).mean()),
                        "mean_alpha": float(alpha.mean())})
    report = {
        "texture": written,
        "atlas": atlas_name,
        "width": atlas["width"],
        "height": atlas["height"],
        "used_ratio": atlas["used_ratio"],
        "mapping": mapping,
        "alpha_coverage": float(np.mean(
            [item["alpha_coverage"] for item in mapping])),
        "note": "use the same alpha mode for every source image group",
    }
    path = os.path.join(out_dir, "particle_atlas.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    report["mapping_path"] = os.path.abspath(path)
    return report


def foliage_lod_policy(distance: float, near: float = 40.0,
                       far: float = 120.0, max_size: int = 48) -> dict:
    distance = max(0.0, float(distance))
    if distance <= near:
        mode = "mesh"
    elif distance <= far:
        mode = "cross_billboard"
    else:
        mode = "impostor"
    budget = max(1, int(round(max_size * (1.0 - min(
        distance / max(far * 1.5, 1.0), 1.0)))))
    return {
        "distance": distance,
        "mode": mode,
        "texture_max_size": max_size,
        "billboard_px_budget": budget,
        "alpha_test": True,
        "two_sided": True,
    }
