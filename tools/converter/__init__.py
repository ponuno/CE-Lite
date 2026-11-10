"""CE-Lite mod and asset converter.

The converter is a deterministic build frontend around ``tools/assets`` and
``tools/niflod``.  It resolves the virtual file system (game Data plus ordered
mod folders), selects portable recipes by content hash, applies safe fallbacks,
validates every replacement and writes a transactional overlay.

The module is deliberately import-light: ``scan``/``resolve`` work without
numpy or Pillow.  Optimization imports ``niflod`` lazily.
"""

from __future__ import annotations

CONVERTER_VERSION = "0.1.0"
CONVERTER_SCHEMA_VERSION = 1
RECIPE_PACK_VERSION = 1

TARGET_GAMES = ("fnv", "fo3")
TARGET_PLATFORMS = ("n3ds-fnv", "n3ds-fo3", "3ds")

# The canonical first-release target.  More profiles are added only when their
# runtime packaging and validation paths exist.
TARGET_PROFILES = {
    "n3ds-fnv": {
        "game": "fnv",
        "platform": "n3ds-fnv",
        "description": "Fallout: New Vegas static assets for New 3DS",
    },
    "n3ds-fo3": {
        "game": "fo3",
        "platform": "n3ds-fo3",
        "description": "Fallout 3 static assets for New 3DS",
    },
}

__all__ = [
    "CONVERTER_VERSION",
    "CONVERTER_SCHEMA_VERSION",
    "RECIPE_PACK_VERSION",
    "TARGET_GAMES",
    "TARGET_PLATFORMS",
    "TARGET_PROFILES",
]
