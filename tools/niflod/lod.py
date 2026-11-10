"""Screen-space LOD policy and hysteresis.

LOD selection should use the object's projected size in pixels, not only a
triangle ratio. This module converts a model's bounding sphere and the target
viewport/FOV into per-LOD pixel thresholds, distances and a hysteresis state
machine. The result is stored in recipes so a runtime can implement it without
guessing.
"""

from __future__ import annotations

import math

import numpy as np

from .model import Model

# New 3DS top screen: 400x240. The horizontal size is larger, but vertical is
# the conservative fit for object height.
DEFAULT_VIEWPORT_HEIGHT = 240
DEFAULT_FOV_Y = 60.0
DEFAULT_THRESHOLDS = (200.0, 100.0, 40.0)
DEFAULT_SCREEN_ERRORS = (0.0, 0.01, 0.03, 0.07)


def object_diameter(model: Model) -> float:
    lo, hi = model.bounds()
    return max(float(np.linalg.norm(hi - lo)), 1e-9)


def projected_pixels(diameter: float, distance: float,
                     viewport_height: int = DEFAULT_VIEWPORT_HEIGHT,
                     fov_y: float = DEFAULT_FOV_Y) -> float:
    """Approximate projected diameter in pixels for a pinhole camera."""
    distance = max(float(distance), 1e-9)
    f = (viewport_height * 0.5) / math.tan(math.radians(fov_y) * 0.5)
    return diameter * f / distance


def distance_for_pixels(diameter: float, pixels: float,
                        viewport_height: int = DEFAULT_VIEWPORT_HEIGHT,
                        fov_y: float = DEFAULT_FOV_Y) -> float:
    pixels = max(float(pixels), 1e-9)
    f = (viewport_height * 0.5) / math.tan(math.radians(fov_y) * 0.5)
    return diameter * f / pixels


def make_policy(model: Model, ratios=(1.0, 0.5, 0.2, 0.08),
                viewport_height: int = DEFAULT_VIEWPORT_HEIGHT,
                fov_y: float = DEFAULT_FOV_Y,
                thresholds=DEFAULT_THRESHOLDS,
                screen_error_limits=DEFAULT_SCREEN_ERRORS,
                hysteresis: float = 0.25,
                screen_error_at_full: float | None = None) -> dict:
    diameter = object_diameter(model)
    thresholds = [float(t) for t in thresholds]
    lods = []
    # LOD0: full detail, used above the first threshold.
    lods.append({
        "name": "LOD0",
        "ratio": float(ratios[0]),
        "screen_error_limit": float(screen_error_limits[0]),
        "enter_px": None,
        "exit_px": thresholds[0] * (1.0 + hysteresis),
        "min_distance": distance_for_pixels(diameter,
                                            thresholds[0] * (1.0 + hysteresis),
                                            viewport_height, fov_y),
        "max_distance": None,
        "action": "full detail",
    })
    for i in range(1, min(len(ratios), len(thresholds) + 1)):
        enter_px = thresholds[i - 1]
        exit_px = enter_px * (1.0 + hysteresis)
        lods.append({
            "name": f"LOD{i}",
            "ratio": float(ratios[i]),
            "screen_error_limit": float(screen_error_limits[min(i, len(screen_error_limits) - 1)]),
            "enter_px": enter_px,
            "exit_px": exit_px,
            # enter at this distance or farther (object smaller than enter_px)
            "min_distance": distance_for_pixels(diameter, exit_px,
                                                viewport_height, fov_y),
            "max_distance": distance_for_pixels(diameter, enter_px,
                                                viewport_height, fov_y),
            "action": "switch down when projected size <= enter_px; "
                      "switch back up only at >= exit_px",
        })
    if screen_error_at_full is None:
        screen_error_at_full = 0.0
    for lod in lods:
        # Screen-space error budget in pixels at the LOD's far threshold.
        px = lod.get("enter_px") or thresholds[0]
        lod["screen_error_px"] = float(
            screen_error_at_full * projected_pixels(diameter,
                                                    distance_for_pixels(
                                                        diameter, px,
                                                        viewport_height, fov_y),
                                                    viewport_height, fov_y))
    return {
        "model": model.source_path,
        "diameter": diameter,
        "viewport_height": int(viewport_height),
        "fov_y": float(fov_y),
        "thresholds_px": thresholds,
        "hysteresis": float(hysteresis),
        "lods": lods,
        "rules": {
            "use_screen_size": True,
            "hysteresis": float(hysteresis),
            "unit": "projected bounding-sphere diameter in pixels",
            "note": "enter LOD when size <= enter_px; return to a higher LOD "
                    "only when size >= exit_px",
        },
    }


def policy_from_recipe(recipe: dict) -> dict:
    return {
        "model": recipe.get("asset_id"),
        "lods": recipe.get("lods", []),
        "rules": recipe.get("lod_rules", {}),
    }


def update_recipe_lods(recipe: dict, policy: dict) -> dict:
    """Merge a screen-space policy into a recipe's LOD entries."""
    by_name = {lod.get("name"): lod for lod in policy.get("lods", [])}
    for lod in recipe.get("lods", []):
        source = by_name.get(lod.get("name"))
        if not source:
            continue
        for key in ("enter_px", "exit_px", "min_distance", "max_distance",
                    "screen_error_px"):
            if key in source:
                lod[key] = source[key]
    recipe["lod_rules"] = policy.get("rules", {})
    recipe["lod_screen_space"] = {
        "diameter": policy.get("diameter"),
        "viewport_height": policy.get("viewport_height"),
        "fov_y": policy.get("fov_y"),
        "thresholds_px": policy.get("thresholds_px"),
        "hysteresis": policy.get("hysteresis"),
    }
    return recipe
