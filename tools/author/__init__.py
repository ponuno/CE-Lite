"""CE-Lite AI recipe authoring tool.

``ce-author`` is the recipe creation tool.  It is deliberately separate from
``ce-convert``: the authoring tool inspects assets, generates deterministic
candidates, optionally asks a provider-neutral AI adapter for a decision, and
writes reviewable recipes.  Applying a finished recipe never needs an AI.

The deterministic core must keep working when the provider is unavailable.
Nothing in this package edits binary source assets.
"""

from __future__ import annotations

AUTHOR_VERSION = "0.1.0"
REQUEST_VERSION = 1
RESPONSE_VERSION = 1
SESSION_VERSION = 1
DECISION_VERSION = 1

# Content-addressed cache key components.  A cache entry made for one target
# profile must never be reused for another without an explicit migration.
CACHE_KEY_VERSION = 1

__all__ = [
    "AUTHOR_VERSION",
    "REQUEST_VERSION",
    "RESPONSE_VERSION",
    "SESSION_VERSION",
    "DECISION_VERSION",
    "CACHE_KEY_VERSION",
]
