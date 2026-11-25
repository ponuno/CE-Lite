"""Location graph: ESM cells -> refs -> base forms -> models/textures.

The graph is the deterministic input to profiling, candidates, evaluation,
validation and recipe writing.  It is a plain JSON-serializable mapping so a
session can be archived, diffed and replayed.  No source file is ever written.

Real game-data scanning reuses ``tools/assets/esm.py``, ``nif.py`` and
``gamefs.py``.  The synthetic builder produces the same shape without game data
and is what the fixture GUI uses.
"""

from __future__ import annotations

import os
import struct
import sys
from dataclasses import dataclass, field
from typing import Any, Iterable

from . import LOCATION_VERSION, REPORT_SCHEMA_VERSION
from .util import (as_float, as_int, form_id, normalized_relpath,
                   sha256_bytes, sha256_file, sha256_json)

# TES4 record flags.
PERSISTENT_REF_FLAG = 0x00000400
DELETED_REF_FLAG = 0x00000020

# Signatures that are gameplay-critical and must never be silently removed.
PROTECTED_SIGNATURES = {
    "DOOR": "door",
    "CONT": "container",
    "ACTI": "activator",
    "TERM": "terminal",
    "FLOR": "flora",
    "LVLI": "leveled_item",
    "NPC_": "actor_base",
    "CREA": "creature_base",
}
ACTOR_SIGNATURES = {"ACHR", "NPC_", "CREA"}
LIGHT_SIGNATURES = {"LIGH"}
DOOR_SIGNATURES = {"DOOR"}

# Deterministic texture estimate fallback when a DDS header cannot be read.
DEFAULT_TEXTURE_BYTES = 256 * 256 * 4


class LocationError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Model and texture facts
# ---------------------------------------------------------------------------


def read_dds_header(data: bytes) -> dict | None:
    """Parse the small DDS header fields needed for VRAM estimation."""
    if len(data) < 128 or data[:4] != b"DDS ":
        return None
    height, width = struct.unpack_from("<II", data, 12)
    fourcc = data[84:88].decode("ascii", "replace").strip("\x00")
    return {"width": int(width), "height": int(height),
            "fourcc": fourcc, "bytes": len(data)}


def estimated_texture_vram(width: int, height: int, fourcc: str = "") -> int:
    """Mipmapped GPU bytes, conservatively rounded to power-of-two blocks."""
    def pow2(value: int) -> int:
        out = 1
        while out < max(1, value):
            out <<= 1
        return out
    w = pow2(width)
    h = pow2(height)
    if fourcc in ("DXT1", "BC1", "ATI1", "BC4"):
        bpp = 0.5
    elif fourcc in ("DXT5", "BC3", "BC5", "ATI2"):
        bpp = 1.0
    else:
        bpp = 4.0
    return int(w * h * bpp * (4.0 / 3.0))


def _model_info_from_scene(data: bytes) -> dict:
    """Read a NIF with ``tools/assets/nif.py`` and return portable facts."""
    try:
        import nif as nif_mod  # type: ignore
    except Exception as exc:  # noqa: BLE001 - reported, never fatal
        return {"error": f"nif reader unavailable: {exc}", "bytes": len(data)}
    info = {
        "triangles": 0,
        "vertices": 0,
        "materials": 0,
        "meshes": 0,
        "textures": [],
        "alpha_surfaces": 0,
        "collision_triangles": 0,
        "collision_shapes": 0,
        "bytes": len(data),
        "error": None,
    }
    try:
        nif = nif_mod.NifFile(data)
        scene = nif.scene()
        info["meshes"] = len(scene.meshes)
        info["triangles"] = sum(len(mesh.indices) // 3 for mesh in scene.meshes)
        info["vertices"] = sum(len(mesh.vertices) for mesh in scene.meshes)
        textures: set[str] = set()
        materials = 0
        alpha = 0
        seen_material_keys: set[tuple] = set()
        for mesh in scene.meshes:
            key = (mesh.texture, mesh.normal_texture,
                   tuple(mesh.texture_slots or ()))
            if key not in seen_material_keys:
                seen_material_keys.add(key)
                materials += 1
            for texture in (mesh.texture, mesh.normal_texture):
                if texture:
                    textures.add(normalized_relpath(texture).lower())
            for texture in mesh.texture_slots or ():
                if texture:
                    textures.add(normalized_relpath(texture).lower())
            if (mesh.alpha_blend or mesh.alpha_test
                    or float(mesh.material_alpha) < 0.999):
                alpha += 1
        info["materials"] = materials
        info["textures"] = sorted(textures)
        info["alpha_surfaces"] = alpha
        shapes = nif.collision_shapes()
        info["collision_shapes"] = len(shapes)
        # Packed triangle collision is not exposed as a triangle list by the
        # reader; a box hull is 12 triangles.  The number is an estimate and is
        # labelled as such in the report.
        info["collision_triangles"] = sum(
            12 if str(getattr(shape, "type", "")).endswith("BoxShape") else 20
            for shape in shapes)
    except Exception as exc:  # noqa: BLE001 - missing/broken models are data
        info["error"] = f"{type(exc).__name__}: {exc}"
    return info


def _assets_modules():
    assets = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "assets")
    if assets not in sys.path:
        sys.path.insert(0, assets)
    import esm  # type: ignore  # noqa: F401
    import gamefs  # type: ignore  # noqa: F401
    import nif  # type: ignore  # noqa: F401
    return esm, gamefs, nif


# ---------------------------------------------------------------------------
# Graph object
# ---------------------------------------------------------------------------


@dataclass
class LocationGraph:
    location: str
    kind: str = "cell"
    cells: list[dict] = field(default_factory=list)
    refs: list[dict] = field(default_factory=list)
    models: dict[str, dict] = field(default_factory=dict)
    textures: dict[str, dict] = field(default_factory=dict)
    source_sha256: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    missing: dict[str, list] = field(default_factory=lambda: {
        "forms": [], "models": [], "textures": []})
    tool_version: str = LOCATION_VERSION
    schema_version: int = REPORT_SCHEMA_VERSION

    # -- lookup ----------------------------------------------------------
    def cell(self, edid: str) -> dict | None:
        for cell in self.cells:
            if str(cell.get("edid", "")).lower() == str(edid).lower():
                return cell
        return None

    def refs_for_cell(self, edid: str) -> list[dict]:
        return [ref for ref in self.refs
                if str(ref.get("cell", "")).lower() == str(edid).lower()]

    def ref(self, ref_id: str) -> dict | None:
        target = form_id(ref_id).lower()
        for ref in self.refs:
            if str(ref.get("ref", "")).lower() == target:
                return ref
        return None

    def protected_refs(self) -> list[dict]:
        return [ref for ref in self.refs if ref.get("protected")]

    def protected_ref_ids(self) -> list[str]:
        return sorted(ref["ref"] for ref in self.protected_refs())

    def model(self, path: str | None) -> dict | None:
        if not path:
            return None
        return self.models.get(normalized_relpath(path).lower())

    # -- statistics ------------------------------------------------------
    def statistics(self) -> dict:
        stats = _empty_stats()
        for cell in self.cells:
            cell_refs = self.refs_for_cell(cell.get("edid", ""))
            for ref in cell_refs:
                _accumulate_ref(stats, ref, self.model(ref.get("model")))
            cell["measured"] = _cell_statistics(
                cell, cell_refs, self.models, self.textures)
        stats["cells"] = len(self.cells)
        stats["refs"] = len(self.refs)
        stats["protected_refs"] = len(self.protected_refs())
        stats["models"] = len(self.models)
        stats["textures"] = len(self.textures)
        stats["missing_forms"] = len(self.missing.get("forms", []))
        stats["missing_models"] = len(self.missing.get("models", []))
        stats["missing_textures"] = len(self.missing.get("textures", []))
        used_textures: set[str] = set()
        used_models: set[str] = set()
        for ref in self.refs:
            model = self.model(ref.get("model"))
            if ref.get("model"):
                used_models.add(normalized_relpath(ref["model"]).lower())
            for texture in (model or {}).get("textures") or ():
                used_textures.add(normalized_relpath(texture).lower())
        stats["unique_models"] = len(used_models)
        stats["texture_vram"] = sum(
            as_int(self.textures.get(key, {}).get("vram"))
            for key in used_textures)
        stats["stream_bytes"] += sum(
            as_int(self.textures.get(key, {}).get("bytes"))
            for key in used_textures)
        return stats

    def graph_hash(self) -> str:
        return sha256_json(self.to_dict(include_hash=False))

    def to_dict(self, *, include_hash: bool = True) -> dict:
        value = {
            "schema_version": self.schema_version,
            "tool_version": self.tool_version,
            "location": self.location,
            "kind": self.kind,
            "source_sha256": dict(self.source_sha256),
            "cells": sorted(self.cells, key=lambda c: (
                str(c.get("world", "")), as_int(c.get("gx")),
                as_int(c.get("gy")), str(c.get("edid", "")).lower())),
            "refs": sorted(self.refs, key=lambda r: str(r.get("ref", ""))),
            "models": {key: self.models[key] for key in sorted(self.models)},
            "textures": {key: self.textures[key]
                         for key in sorted(self.textures)},
            "warnings": sorted(set(self.warnings)),
            "missing": {
                key: sorted(value, key=lambda item: str(
                    item.get("id") if isinstance(item, dict) else item))
                for key, value in self.missing.items()
            },
        }
        if include_hash:
            value["graph_sha256"] = self.graph_hash()
        return value

    @classmethod
    def from_dict(cls, value: dict) -> "LocationGraph":
        if not isinstance(value, dict):
            raise LocationError("location graph must be an object")
        graph = cls(
            location=str(value.get("location") or "unknown"),
            kind=str(value.get("kind") or "cell"),
            cells=list(value.get("cells") or []),
            refs=list(value.get("refs") or []),
            models=dict(value.get("models") or {}),
            textures=dict(value.get("textures") or {}),
            source_sha256=dict(value.get("source_sha256") or {}),
            warnings=list(value.get("warnings") or []),
            missing=dict(value.get("missing") or {"forms": [], "models": [],
                                                  "textures": []}),
            tool_version=str(value.get("tool_version") or LOCATION_VERSION),
            schema_version=as_int(value.get("schema_version"),
                                  REPORT_SCHEMA_VERSION),
        )
        for key in ("forms", "models", "textures"):
            graph.missing.setdefault(key, [])
        return graph


def _empty_stats() -> dict:
    return {
        "triangles": 0,
        "vertices": 0,
        "draw_calls": 0,
        "unique_models": 0,
        "texture_vram": 0,
        "collision_triangles": 0,
        "lights": 0,
        "actors": 0,
        "doors": 0,
        "transparent_surfaces": 0,
        "stream_bytes": 0,
        "refs": 0,
    }


def _ref_scale(ref: dict) -> float:
    return max(0.01, as_float(ref.get("scale", 1.0), 1.0))


def _ref_geometry_counts(ref: dict, model: dict | None) -> tuple[int, int]:
    if not model:
        return 0, 0
    scale = _ref_scale(ref)
    factor = max(1.0, scale * scale)
    tris = int(round(as_int(model.get("triangles")) * factor))
    verts = int(round(as_int(model.get("vertices")) * factor))
    return tris, verts


def _ref_draw_calls(ref: dict, model: dict | None) -> int:
    if not model:
        return 0
    batches = max(1, as_int(model.get("materials"))
                  or len(model.get("textures") or ()) or 1)
    return batches


def ref_geometry_counts(ref: dict, model: dict | None) -> tuple[int, int]:
    """Public per-ref triangle/vertex estimate (scale aware)."""
    return _ref_geometry_counts(ref, model)


def ref_draw_calls(ref: dict, model: dict | None) -> int:
    """Public per-ref draw-call estimate."""
    return _ref_draw_calls(ref, model)


def _accumulate_ref(stats: dict, ref: dict, model: dict | None) -> None:
    stats["refs"] += 1
    ref_kind = ref.get("kind") or "static"
    if ref_kind == "actor":
        stats["actors"] += 1
        return
    if ref_kind == "light":
        stats["lights"] += 1
        return
    if ref_kind == "door":
        stats["doors"] += 1
    if not model or model.get("error"):
        return
    tris, verts = _ref_geometry_counts(ref, model)
    stats["triangles"] += tris
    stats["vertices"] += verts
    stats["draw_calls"] += _ref_draw_calls(ref, model)
    stats["collision_triangles"] += as_int(model.get("collision_triangles"))
    stats["transparent_surfaces"] += as_int(model.get("alpha_surfaces"))
    stats["stream_bytes"] += as_int(model.get("bytes"))


def _cell_statistics(cell: dict, refs: list[dict],
                     models: dict[str, dict],
                     textures: dict[str, dict] | None = None) -> dict:
    textures = textures or {}
    stats = _empty_stats()
    model_keys: set[str] = set()
    texture_keys: set[str] = set()
    for ref in refs:
        model = models.get(normalized_relpath(ref.get("model") or "").lower())
        _accumulate_ref(stats, ref, model)
        if ref.get("model"):
            model_keys.add(normalized_relpath(ref["model"]).lower())
        if model:
            for texture in model.get("textures") or ():
                texture_keys.add(normalized_relpath(texture).lower())
    stats["unique_models"] = len(model_keys)
    stats["texture_vram"] = sum(
        as_int(textures.get(key, {}).get("vram")) for key in texture_keys)
    stats["stream_bytes"] += sum(
        as_int(textures.get(key, {}).get("bytes")) for key in texture_keys)
    cell["hotspots"] = []
    return stats


def classify_ref(ref: dict) -> dict:
    """Fill ``kind``, ``protected`` and ``protected_reasons`` deterministically."""
    reasons: list[str] = []
    signature = str(ref.get("signature") or "").upper()
    ref_kind = str(ref.get("kind") or "")
    if ref.get("teleport") or signature in DOOR_SIGNATURES:
        ref_kind = "door"
        reasons.append("door")
    elif signature in ACTOR_SIGNATURES or ref.get("actor"):
        ref_kind = "actor"
        reasons.append("actor")
    elif signature in LIGHT_SIGNATURES or ref.get("light"):
        ref_kind = "light"
    elif not ref_kind:
        ref_kind = "static"
    if signature in PROTECTED_SIGNATURES:
        reason = PROTECTED_SIGNATURES[signature]
        if reason not in reasons:
            reasons.append(reason)
    if as_int(ref.get("flags")) & PERSISTENT_REF_FLAG:
        reasons.append("persistent")
    if ref.get("quest_alias"):
        reasons.append("quest_alias")
    if ref.get("scripted"):
        reasons.append("scripted")
    if ref.get("protected"):
        for reason in ref.get("protected_reasons") or ("explicit",):
            reasons.append(str(reason))
    ref["kind"] = ref_kind
    ref["protected"] = bool(reasons)
    ref["protected_reasons"] = sorted(set(reasons))
    return ref


# ---------------------------------------------------------------------------
# Synthetic graph builder (fixture + tests)
# ---------------------------------------------------------------------------


def build_synthetic_graph(spec: dict) -> LocationGraph:
    """Build a graph from a compact fixture description.

    ``spec`` is::

        {"location": "Goodsprings", "kind": "area",
         "cells": [{"edid": "...", "gx": -17, "gy": 1, "interior": false,
                    "refs": [{"ref": "0x...", "base": "0x...",
                              "signature": "STAT", "edid": "...",
                              "model": "meshes/...nif", "position": [0,0,0],
                              "scale": 1.0, "protected": false}]}],
         "models": {"meshes/...": {"triangles": 100, "vertices": 80,
                                    "textures": ["textures/..."],
                                    "materials": 2, "alpha_surfaces": 0,
                                    "collision_triangles": 12,
                                    "bytes": 4096}},
         "textures": {"textures/...": {"width": 256, "height": 256,
                                        "fourcc": "DXT1"}}}
    """
    models: dict[str, dict] = {}
    for key, value in (spec.get("models") or {}).items():
        normalized = normalized_relpath(key).lower()
        item = {
            "triangles": as_int(value.get("triangles")),
            "vertices": as_int(value.get("vertices")),
            "materials": as_int(value.get("materials"),
                                len(value.get("textures") or ()) or 1),
            "meshes": as_int(value.get("meshes"), 1),
            "textures": sorted(normalized_relpath(t).lower()
                               for t in value.get("textures") or ()),
            "alpha_surfaces": as_int(value.get("alpha_surfaces")),
            "collision_triangles": as_int(value.get("collision_triangles")),
            "collision_shapes": as_int(value.get("collision_shapes")),
            "bytes": as_int(value.get("bytes")),
            "error": value.get("error"),
        }
        models[normalized] = item

    textures: dict[str, dict] = {}
    for key, value in (spec.get("textures") or {}).items():
        normalized = normalized_relpath(key).lower()
        width = as_int(value.get("width"), 256)
        height = as_int(value.get("height"), 256)
        fourcc = str(value.get("fourcc") or "DXT1")
        textures[normalized] = {
            "width": width,
            "height": height,
            "fourcc": fourcc,
            "bytes": as_int(value.get("bytes"),
                            max(1, width * height // 2)),
            "vram": as_int(value.get("vram"),
                           estimated_texture_vram(width, height, fourcc)),
        }
    for model in models.values():
        model["texture_vram"] = sum(
            as_int(textures.get(texture, {}).get("vram"))
            for texture in model.get("textures") or ())
        for texture in model.get("textures") or ():
            if texture not in textures:
                textures[texture] = {
                    "width": 256, "height": 256, "fourcc": "DXT1",
                    "bytes": 32768,
                    "vram": estimated_texture_vram(256, 256, "DXT1"),
                    "estimated": True,
                }

    refs: list[dict] = []
    cells: list[dict] = []
    missing_models: list[dict] = []
    for cell_spec in spec.get("cells") or ():
        edid = str(cell_spec.get("edid") or "cell")
        cell_refs: list[dict] = []
        for index, ref_spec in enumerate(cell_spec.get("refs") or ()):
            ref = {
                "ref": form_id(ref_spec.get("ref") or (0x1000 + index)),
                "base": form_id(ref_spec.get("base") or (0x2000 + index)),
                "signature": str(ref_spec.get("signature") or "STAT"),
                "edid": ref_spec.get("edid"),
                "model": normalized_relpath(ref_spec.get("model")),
                "position": [round(as_float(v), 3)
                             for v in (ref_spec.get("position")
                                       or [0.0, 0.0, 0.0])][:3],
                "scale": round(as_float(ref_spec.get("scale", 1.0), 1.0), 3),
                "flags": as_int(ref_spec.get("flags")),
                "cell": edid,
                "quest_alias": bool(ref_spec.get("quest_alias")),
                "scripted": bool(ref_spec.get("scripted")),
            }
            if ref_spec.get("teleport"):
                ref["teleport"] = dict(ref_spec["teleport"])
            if ref_spec.get("protected"):
                ref["protected"] = True
                ref["protected_reasons"] = list(
                    ref_spec.get("protected_reasons") or ["explicit"])
            if ref_spec.get("kind"):
                ref["kind"] = str(ref_spec["kind"])
            classify_ref(ref)
            if ref["model"] and ref["model"] not in models:
                missing_models.append({"id": ref["model"], "cell": edid})
            cell_refs.append(ref)
            refs.append(ref)
        measured = _cell_statistics(
            {"edid": edid, "measured": {}}, cell_refs, models, textures)
        cells.append({
            "edid": edid,
            "form_id": form_id(cell_spec.get("form_id")
                               or (0x3000 + len(cells))),
            "gx": cell_spec.get("gx"),
            "gy": cell_spec.get("gy"),
            "interior": bool(cell_spec.get("interior")),
            "world": cell_spec.get("world"),
            "measured": measured,
            "protected_refs": sorted(ref["ref"] for ref in cell_refs
                                     if ref.get("protected")),
            "hotspots": [],
        })

    graph = LocationGraph(
        location=str(spec.get("location") or "synthetic"),
        kind=str(spec.get("kind") or "area"),
        cells=cells,
        refs=refs,
        models=models,
        textures=textures,
        source_sha256=dict(spec.get("source_sha256") or {}),
        warnings=list(spec.get("warnings") or []),
        missing={
            "forms": list(spec.get("missing_forms") or []),
            "models": missing_models,
            "textures": [],
        },
    )
    if not graph.source_sha256:
        graph.source_sha256 = {"fixture": graph.graph_hash()}
    graph.statistics()
    return graph


# ---------------------------------------------------------------------------
# Real ESM scan
# ---------------------------------------------------------------------------


def scan_location(game: str, location: str, *, kind: str = "cell",
                  radius: int = 1, esm_path: str | None = None,
                  read_models: bool = True, hash_source: bool = True,
                  max_cells: int = 64) -> LocationGraph:
    """Scan one cell, a grid area around it, or a whole world.

    Missing forms, models and textures are reported in ``graph.missing`` and are
    never fatal.  ``game`` may point at the game root (containing ``Data``) or
    directly at ``Data``.
    """
    esm_mod, gamefs_mod, _nif_mod = _assets_modules()
    data_dir = os.path.join(game, "Data")
    if not os.path.isdir(data_dir):
        data_dir = game
    esm_file = esm_path or os.path.join(data_dir, "FalloutNV.esm")
    if not os.path.isfile(esm_file):
        raise LocationError(f"ESM not found: {esm_file}")
    esm = esm_mod.EsmFile(esm_file)
    target = esm.find_cell(location)
    if target is None:
        raise LocationError(f"cell {location!r} not found in {esm_file}")

    cells: list = []
    if kind == "world":
        world_id = target.world_id
        cells = [cell for cell in esm.exterior_cells(world_id)
                 if cell.edid][:max_cells]
        if target not in cells:
            cells.insert(0, target)
    elif kind == "area":
        if target.has_grid:
            cells = [cell for cell in esm.cells_near(
                target.center()[0], target.center()[1],
                (radius + 0.5) * 4096.0, exterior_only=True)
                if cell.edid][:max_cells]
            if target not in cells:
                cells.insert(0, target)
        else:
            cells = [target]
            kind = "cell"
    else:
        cells = [target]
        kind = "interior" if target.is_interior else "cell"

    game_files = gamefs_mod.GameFiles(game) if read_models else None
    model_cache: dict[str, dict] = {}
    texture_cache: dict[str, dict] = {}
    models: dict[str, dict] = {}
    textures: dict[str, dict] = {}
    refs: list[dict] = []
    missing = {"forms": [], "models": [], "textures": []}
    warnings: list[str] = []

    for cell in cells:
        cell_refs = list(esm.refs(cell)) + list(
            getattr(cell, "actors", ()) or ())
        for ref_info in cell_refs:
            base = esm.form(ref_info.base_id)
            model = None
            if base is not None and base.model:
                model = normalized_relpath(base.model)
            elif base is None:
                missing["forms"].append({
                    "id": form_id(ref_info.base_id), "cell": cell.edid,
                    "ref": form_id(ref_info.form_id)})
            signature = (base.signature if base is not None
                         else ref_info.signature)
            ref = {
                "ref": form_id(ref_info.form_id),
                "base": form_id(ref_info.base_id),
                "signature": signature,
                "edid": base.edid if base is not None else None,
                "model": model,
                "position": [round(as_float(ref_info.x), 3),
                             round(as_float(ref_info.y), 3),
                             round(as_float(ref_info.z), 3)],
                "scale": round(as_float(ref_info.scale, 1.0), 3),
                "flags": as_int(ref_info.flags),
                "cell": cell.edid,
                "scripted": bool(as_int(ref_info.flags) & 0x00000200),
            }
            if ref_info.teleport is not None:
                ref["teleport"] = {
                    "dest": form_id(ref_info.teleport.dest_id),
                    "position": [round(as_float(ref_info.teleport.x), 3),
                                 round(as_float(ref_info.teleport.y), 3),
                                 round(as_float(ref_info.teleport.z), 3)],
                }
            classify_ref(ref)
            refs.append(ref)

            if not model or game_files is None:
                continue
            key = model.lower()
            if key not in model_cache:
                try:
                    data, _archive, _resolved = game_files.read_model(model)
                    info = _model_info_from_scene(data)
                    info["sha256"] = sha256_bytes(data)
                except FileNotFoundError as exc:
                    info = {"error": f"model not found: {exc}", "bytes": 0,
                            "triangles": 0, "vertices": 0, "materials": 0,
                            "meshes": 0, "textures": [],
                            "alpha_surfaces": 0, "collision_triangles": 0,
                            "collision_shapes": 0}
                    missing["models"].append({"id": model,
                                              "cell": cell.edid})
                except Exception as exc:  # noqa: BLE001
                    info = {"error": f"{type(exc).__name__}: {exc}",
                            "bytes": 0, "triangles": 0, "vertices": 0,
                            "materials": 0, "meshes": 0, "textures": [],
                            "alpha_surfaces": 0, "collision_triangles": 0,
                            "collision_shapes": 0}
                    warnings.append(f"{model}: {info['error']}")
                model_cache[key] = info
            models[key] = model_cache[key]

            for texture in model_cache[key].get("textures") or ():
                texture_key = normalized_relpath(texture).lower()
                if texture_key in texture_cache:
                    continue
                info = {"width": 256, "height": 256, "fourcc": "DXT1",
                        "bytes": 0, "estimated": True}
                try:
                    source = game_files.read_texture_source(texture)
                    if source is not None:
                        header = read_dds_header(source.read())
                        if header:
                            info.update({
                                "width": header["width"],
                                "height": header["height"],
                                "fourcc": header["fourcc"],
                                "bytes": header["bytes"],
                                "estimated": False,
                            })
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"{texture}: {exc}")
                info["vram"] = estimated_texture_vram(
                    as_int(info["width"], 256), as_int(info["height"], 256),
                    str(info.get("fourcc") or ""))
                texture_cache[texture_key] = info
                textures[texture_key] = info

    for model_key, model in models.items():
        model["texture_vram"] = sum(
            as_int(textures.get(texture, {}).get("vram"))
            for texture in model.get("textures") or ())

    graph = LocationGraph(
        location=str(target.edid or location),
        kind=kind,
        cells=[{
            "edid": cell.edid,
            "form_id": form_id(cell.form_id),
            "gx": cell.grid_x,
            "gy": cell.grid_y,
            "world": form_id(cell.world_id) if cell.world_id else None,
            "interior": bool(cell.is_interior),
            "bounds": [round(v, 3) for v in cell.bounds()],
            "measured": _cell_statistics(
                {"edid": cell.edid}, [
                    ref for ref in refs if ref["cell"] == cell.edid],
                models, textures),
            "protected_refs": sorted(
                ref["ref"] for ref in refs
                if ref["cell"] == cell.edid and ref.get("protected")),
            "hotspots": [],
        } for cell in cells],
        refs=refs,
        models=models,
        textures=textures,
        source_sha256={
            "esm": sha256_file(esm_file) if hash_source else "",
            "cell": sha256_json({
                "edid": target.edid,
                "form_id": form_id(target.form_id),
                "grid": [target.grid_x, target.grid_y],
            }),
        },
        warnings=warnings,
        missing=missing,
    )
    graph.statistics()
    return graph
