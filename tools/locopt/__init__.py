"""locopt — deterministic location budget optimization for CELite.

The package models a *location* (a cell, an exterior grid area or a world
region) as a graph of refs, base forms, models, materials, textures, actors,
lights and doors.  It profiles that graph against New 3DS budgets, generates
deterministic candidate simplification plans, estimates cost, validates the
result and writes portable location recipes.

The AI layer is external and optional.  It may classify, choose a profile,
parameterize or select an existing candidate and request review.  It may never
edit binaries, change hashes, bypass validation or approve a recipe.  Applying a
finished location recipe never calls a provider.
"""

from __future__ import annotations

LOCATION_VERSION = "1"
REPORT_SCHEMA_VERSION = 1
RECIPE_SCHEMA_VERSION = 1
SUMMARY_SCHEMA_VERSION = 1
PROFILING_SCHEMA_VERSION = 1
TOOL_NAME = "locopt"

__all__ = [
    "LOCATION_VERSION",
    "REPORT_SCHEMA_VERSION",
    "RECIPE_SCHEMA_VERSION",
    "SUMMARY_SCHEMA_VERSION",
    "PROFILING_SCHEMA_VERSION",
    "TOOL_NAME",
]
