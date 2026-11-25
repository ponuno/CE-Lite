"""Collision policy for scenery that the original game lets the player pass.

The Havok body filter is not sufficient for Fallout NV vegetation: several
plant models are authored on Static/Clutter (1/4) layers even though the game
treats them as soft scenery, and layered plants such as ``NVBuffaloGourd`` are
Clutter too.  The converter therefore applies a small, explicit model-name
policy.  Visual geometry is never removed.

BUGS B-07: the player must be able to walk through vines, agave, yucca,
mesquite, maize and similar plants.  A missing or renamed model simply falls
back to the NIF layer filter in ``nif.collision_shapes``.
"""

from __future__ import annotations

# Lower-case substrings of MODL/render_model paths.  Do not add a generic
# "tree" here: tree trunks should keep their collider.
VEGETATION_KEYWORDS = (
    "nevadaagave",
    "nvhoneymesquite",
    "nvbananayucca",
    "yuccacnv",
    "yuccabnv",
    "yuccaanv",
    "pricklypear",
    "creosotebush",
    "wastelandshrub",
    "nvbuffalogourd",
    "maize_healthypdrop",
    "wastelandfungus",
    "nvfungus",
    # interior vines and generic soft plants
    "vine",
    "ivy",
    "climbing",
    "\\plants\\",  # landscape\plants\...; do not match architecture "powerplant"
    "bush",
    "fern",
    "shrub",
    "weed",
    "cactus",
    "flower",
    "grass",
)


def is_vegetation_model(path: str | None) -> bool:
    """True for a model path that should not contribute solid collision."""
    if not path:
        return False
    low = path.replace("/", "\\").lower()
    return any(key in low for key in VEGETATION_KEYWORDS)
