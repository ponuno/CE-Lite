"""Shared synthetic fixtures for converter tests (no game files)."""

from __future__ import annotations

import hashlib
import json
import os
import sys

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
_NIFLOD_TESTS = os.path.join(_TOOLS, "niflod", "tests")
if _NIFLOD_TESTS not in sys.path:
    sys.path.insert(0, _NIFLOD_TESTS)

import helpers  # noqa: E402


def sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def make_dds(path: str, width: int = 256, height: int = 256,
             alpha: bool = False) -> str:
    import numpy as np
    from niflod.texture.dds_write import write_dds
    os.makedirs(os.path.dirname(path), exist_ok=True)
    x = np.linspace(0, 255, width, dtype=np.uint8)
    y = np.linspace(0, 255, height, dtype=np.uint8)
    rgba = np.zeros((height, width, 4), dtype=np.uint8)
    rgba[..., 0] = x[None, :]
    rgba[..., 1] = y[:, None]
    rgba[..., 2] = (x[None, :] // 2 + y[:, None] // 2)
    rgba[..., 3] = 255 if not alpha else np.where(
        (x[None, :] > 16) & (y[:, None] > 16), 255, 0)
    write_dds(path, [rgba], "dxt5" if alpha else "dxt1")
    return path


def make_data(root: str, *, texture: bool = True, texture_side: int = 256,
              skinning: bool = False, extra_model: str | None = None) -> dict:
    data = os.path.join(root, "Data")
    os.makedirs(os.path.join(data, "meshes", "test"), exist_ok=True)
    model_path = os.path.join(data, "meshes", "test", "grid.nif")
    texture_name = "textures/test/wall.dds" if texture else None
    helpers.write_nif(model_path, texture=texture_name, skinning=skinning)
    files = {"data": data, "model": model_path, "texture": None}
    if texture:
        texture_path = os.path.join(data, "textures", "test", "wall.dds")
        make_dds(texture_path, texture_side, texture_side)
        files["texture"] = texture_path
    if extra_model:
        path = os.path.join(data, "meshes", "test", extra_model)
        helpers.write_nif(path)
        files["extra_model"] = path
    return files


def recipe(kind: str, name: str, source_sha: str, *,
           review: str = "approved", operations=None,
           validation=None, output_sha: str | None = None) -> dict:
    normalized = sha("normalized:" + name)
    return {
        "kind": kind,
        "recipe_version": 1,
        "asset_id": os.path.splitext(name)[0].lower() + "_" + source_sha[:8],
        "source": name,
        "source_sha256": source_sha,
        "normalized_asset_hash": normalized,
        "normalized_mesh_hash": normalized if kind == "model" else None,
        "normalized_texture_hash": normalized if kind == "texture" else None,
        "tool_version": "0.1.0",
        "operations": operations or [
            {"type": "resize", "settings": {"ratio": 0.5}}],
        "validation": validation or {},
        "result": {"output_sha256": output_sha or sha("output:" + name)},
        "review": {"status": review, "author": "test", "notes": ""},
    }


def write_pack(root: str, recipes=(), *, name: str = "test-pack") -> str:
    from converter.recipe_pack import (write_json_pack_manifest,
                                       write_manifest_index)
    os.makedirs(os.path.join(root, "models"), exist_ok=True)
    os.makedirs(os.path.join(root, "textures"), exist_ok=True)
    for item in recipes:
        kind = item["kind"]
        path = os.path.join(root, kind + "s",
                            item["source_sha256"] + ".json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(item, handle, indent=2)
    manifest = write_manifest_index(
        root, name=name, version="1", target_game="fnv",
        target_platform="n3ds-fnv", author="test", license="CC0",
        created="2026-01-01T00:00:00Z")
    write_json_pack_manifest(root, manifest)
    return root
