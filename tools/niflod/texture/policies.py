"""Texture policy profiles (semantic defaults)."""

from __future__ import annotations

import json
import os

PROFILES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "profiles")


def list_profiles() -> list[str]:
    if not os.path.isdir(PROFILES_DIR):
        return []
    return sorted(name[:-5] for name in os.listdir(PROFILES_DIR)
                  if name.endswith(".json"))


def load_policy(semantic: str = "diffuse") -> dict:
    name = semantic if semantic in list_profiles() else "default"
    path = os.path.join(PROFILES_DIR, f"{name}.json")
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
