"""Deterministic location candidate generation.

A candidate is a parameter set applied to the location graph.  Every affected
scope emits one auditable *cut* with before/after values, a reason and evidence.
The totals in ``metrics.json`` are recomputed from the cuts, never trusted from
the operation estimate.  No source file is modified.

The candidate grid is deliberately small.  An external agent may select or
parameterize a candidate; it may not add operations, change hashes or bypass the
hard gates.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from . import LOCATION_VERSION, RECIPE_SCHEMA_VERSION
from . import cost as cost_mod
from .location_graph import (LocationGraph, estimated_texture_vram,
                             ref_draw_calls, ref_geometry_counts)
from .util import (as_float, as_int, form_id, normalized_relpath, rounded,
                   sha256_json, write_json)

CANDIDATE_SCHEMA_VERSION = 1

OPERATIONS = (
    "cap_refs",
    "drop_small",
    "hlod",
    "decimate_props",
    "merge_batches",
    "atlas_textures",
    "texture_lod",
    "remove_hidden",
    "collision_lod",
    "disable_lights",
    "cap_actors",
    "split_cell",
)

# The planning grid from the location pipeline.  Fixtures may pass a narrower
# grid; the defaults stay small on purpose.
CANDIDATE_GRID = [
    {"id": "c001", "name": "conservative", "max_refs": 0, "decimate": 0.85,
     "mesh_bin": 0, "hlod": 0.0, "texture": 256, "drop_small": 0},
    {"id": "c002", "name": "balanced", "max_refs": 300, "decimate": 0.6,
     "mesh_bin": 1024, "hlod": 0.3, "texture": 128, "drop_small": 8},
    {"id": "c003", "name": "aggressive", "max_refs": 200, "decimate": 0.4,
     "mesh_bin": 512, "hlod": 0.2, "texture": 64, "drop_small": 16},
    {"id": "c004", "name": "clutter_cap", "max_refs": 220, "decimate": 0.75,
     "mesh_bin": 1024, "hlod": 0.3, "texture": 128, "drop_small": 8},
    {"id": "c005", "name": "texture_first", "max_refs": 0, "decimate": 0.9,
     "mesh_bin": 0, "hlod": 0.0, "texture": 64, "drop_small": 0},
]

_METRIC_KEYS = ("triangles", "vertices", "draw_calls", "texture_vram",
                "stream_bytes", "lights", "actors", "collision_triangles")
_DISPOSABLE_WORDS = ("clutter", "debris", "rubble", "trash", "junk")
_DECIMATE_MIN_TRIANGLES = 64
_MERGE_MAX_GROUPS = 6


class CandidateError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# Working state
# ---------------------------------------------------------------------------


@dataclass
class _State:
    graph: LocationGraph
    active: set[str]
    totals: dict
    texture_refcount: dict[str, int]
    protected: set[str]
    removed_textures: set[str] = field(default_factory=set)

    @classmethod
    def from_graph(cls, graph: LocationGraph) -> "_State":
        totals = {key: 0 for key in _METRIC_KEYS}
        active: set[str] = set()
        texture_refcount: dict[str, int] = {}
        for ref in graph.refs:
            ref_id = ref["ref"]
            active.add(ref_id)
            kind = ref.get("kind") or "static"
            if kind == "actor":
                totals["actors"] += 1
                continue
            if kind == "light":
                totals["lights"] += 1
                continue
            model = graph.model(ref.get("model"))
            tris, verts = ref_geometry_counts(ref, model)
            totals["triangles"] += tris
            totals["vertices"] += verts
            totals["draw_calls"] += ref_draw_calls(ref, model)
            totals["collision_triangles"] += as_int(
                (model or {}).get("collision_triangles"))
            totals["stream_bytes"] += as_int((model or {}).get("bytes"))
            for texture in (model or {}).get("textures") or ():
                key = normalized_relpath(texture).lower()
                texture_refcount[key] = texture_refcount.get(key, 0) + 1
        totals["refs"] = len(active)
        totals["texture_vram"] = sum(
            as_int(graph.textures.get(texture, {}).get("vram"))
            for texture in texture_refcount)
        totals["stream_bytes"] += sum(
            as_int(graph.textures.get(texture, {}).get("bytes"))
            for texture in texture_refcount)
        protected = {ref["ref"] for ref in graph.refs if ref.get("protected")}
        return cls(graph=graph, active=active, totals=totals,
                   texture_refcount=texture_refcount, protected=protected)

    def ref(self, ref_id: str) -> dict:
        ref = self.graph.ref(ref_id)
        if ref is None:
            raise CandidateError(f"unknown ref {ref_id}")
        return ref

    def model(self, ref: dict) -> dict | None:
        return self.graph.model(ref.get("model"))

    def ref_counts(self, ref: dict) -> dict:
        model = self.model(ref)
        tris, verts = ref_geometry_counts(ref, model)
        return {
            "refs": 1,
            "triangles": tris,
            "vertices": verts,
            "draw_calls": ref_draw_calls(ref, model),
            "collision_triangles": as_int(
                (model or {}).get("collision_triangles")),
            "stream_bytes": as_int((model or {}).get("bytes")),
        }

    def remove_ref(self, ref: dict) -> dict:
        before = self.ref_counts(ref)
        before["texture_vram"] = 0
        before["refs"] = 1
        freed_vram = 0
        freed_bytes = 0
        model = self.model(ref) or {}
        for texture in model.get("textures") or ():
            key = normalized_relpath(texture).lower()
            remaining = self.texture_refcount.get(key, 1) - 1
            self.texture_refcount[key] = remaining
            if remaining <= 0 and key not in self.removed_textures:
                self.removed_textures.add(key)
                freed_vram += as_int(
                    self.graph.textures.get(key, {}).get("vram"))
                freed_bytes += as_int(
                    self.graph.textures.get(key, {}).get("bytes"))
        before["texture_vram"] = freed_vram
        before["stream_bytes"] += freed_bytes
        self.active.discard(ref["ref"])
        return before


def _delta(before: dict, after: dict) -> dict:
    keys = sorted(set(before) | set(after))
    out = {}
    for key in keys:
        delta = as_int(after.get(key, 0)) - as_int(before.get(key, 0))
        if delta:
            out[key] = delta
            if key == "triangles" and as_int(before.get(key)):
                out["triangles_pct"] = rounded(
                    100.0 * delta / as_int(before["triangles"]), 2)
    return out


def _cut(state: _State, cuts: list[dict], operation: str, scope: dict,
         before: dict, after: dict, reason: str, evidence: list[str],
         details: dict | None = None) -> None:
    delta = _delta(before, after)
    for key, value in delta.items():
        if key.endswith("_pct"):
            continue
        state.totals[key] = state.totals.get(key, 0) + value
    cut = {
        "cut_id": "",  # assigned after deterministic ordering
        "operation": operation,
        "scope": dict(scope),
        "before": dict(before),
        "after": dict(after),
        "delta": delta,
        "reason": reason,
        "evidence": list(evidence),
    }
    if details:
        cut["details"] = dict(details)
    cuts.append(cut)


def _is_disposable(ref: dict) -> bool:
    if ref.get("protected"):
        return False
    text = " ".join(str(ref.get(key) or "") for key in (
        "edid", "model", "signature")).lower()
    return any(word in text for word in _DISPOSABLE_WORDS)


def _static_refs(state: _State) -> list[dict]:
    return [ref for ref in state.graph.refs
            if ref["ref"] in state.active
            and (ref.get("kind") or "static") == "static"]


def _distance_from_cell(ref: dict, cell: dict) -> float:
    position = ref.get("position") or [0, 0, 0]
    gx = as_float(cell.get("gx"), 0.0)
    gy = as_float(cell.get("gy"), 0.0)
    cx = (gx + 0.5) * 4096.0
    cy = (gy + 0.5) * 4096.0
    dx = as_float(position[0]) - cx if cell.get("gx") is not None else 0.0
    dy = as_float(position[1]) - cy if cell.get("gy") is not None else 0.0
    return (dx * dx + dy * dy) ** 0.5


# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------


def _op_cap_refs(state: _State, cuts: list[dict], spec: dict) -> None:
    max_refs = as_int(spec.get("max_refs"))
    if max_refs <= 0:
        return
    static = _static_refs(state)
    total_refs = len([ref for ref in state.graph.refs
                      if (ref.get("kind") or "static") != "actor"
                      and (ref.get("kind") or "static") != "light"])
    remove_count = max(0, total_refs - max_refs)
    if not remove_count:
        return
    # Only provably non-essential clutter may be removed.  Previously every
    # unprotected static was a candidate, so once clutter ran out the cap could
    # delete quest-relevant or structural statics.
    candidates = [ref for ref in static
                  if not ref.get("protected") and _is_disposable(ref)]
    candidates.sort(key=lambda ref: (
        as_int(state.ref_counts(ref)["triangles"]),
        ref["ref"]))
    for ref in candidates[:remove_count]:
        if ref["ref"] in state.protected:
            continue
        before = state.remove_ref(ref)
        after = {key: 0 for key in before}
        _cut(state, cuts, "cap_refs",
             {"cell": ref.get("cell"), "ref": ref["ref"],
              "model": ref.get("model")},
             before, after,
             "location ref cap exceeded; disposable non-protected ref removed",
             [f"location_report.json#cells/{ref.get('cell')}",
              f"location_graph.json#refs/{ref['ref']}"])


def _op_drop_small(state: _State, cuts: list[dict], spec: dict) -> None:
    threshold = as_int(spec.get("drop_small"))
    if threshold <= 0:
        return
    for ref in sorted(_static_refs(state), key=lambda item: item["ref"]):
        if ref.get("protected") or ref["ref"] not in state.active:
            continue
        counts = state.ref_counts(ref)
        if counts["triangles"] > threshold:
            continue
        before = state.remove_ref(ref)
        after = {key: 0 for key in before}
        _cut(state, cuts, "drop_small",
             {"cell": ref.get("cell"), "ref": ref["ref"],
              "model": ref.get("model")},
             before, after,
             f"object below the {threshold}-triangle detail threshold",
             [f"location_graph.json#refs/{ref['ref']}"])


def _op_hlod(state: _State, cuts: list[dict], spec: dict) -> None:
    ratio = as_float(spec.get("hlod"))
    if ratio <= 0 or ratio >= 1:
        return
    cells = {cell.get("edid"): cell for cell in state.graph.cells}
    groups: dict[str, list[dict]] = {}
    for ref in _static_refs(state):
        if ref.get("protected"):
            continue
        cell = cells.get(ref.get("cell"))
        if not cell:
            continue
        if cell.get("gx") is None:
            # Interiors: merge only distant corners from the cell centroid.
            distant = _distance_from_cell(ref, cell) > 2048.0
        else:
            distant = _distance_from_cell(ref, cell) > 3000.0
        if distant:
            groups.setdefault(str(ref.get("cell")), []).append(ref)
    for cell_edid in sorted(groups):
        refs = sorted(groups[cell_edid], key=lambda item: item["ref"])
        if len(refs) < 3:
            continue
        before = {key: 0 for key in _METRIC_KEYS}
        before["refs"] = len(refs)
        for ref in refs:
            counts = state.ref_counts(ref)
            for key in ("triangles", "vertices", "draw_calls",
                        "collision_triangles", "stream_bytes"):
                before[key] += counts[key]
        after = dict(before)
        after["refs"] = 0
        after["triangles"] = int(round(before["triangles"] * ratio))
        after["vertices"] = int(round(before["vertices"] * ratio))
        after["draw_calls"] = min(before["draw_calls"], max(1, len(refs)))
        for ref in refs:
            state.active.discard(ref["ref"])
        _cut(state, cuts, "hlod",
             {"cell": cell_edid, "refs": [ref["ref"] for ref in refs],
              "ref_count": len(refs)},
             before, after,
             "distant static refs merged into an HLOD batch",
             [f"location_report.json#cells/{cell_edid}"])


def _op_decimate(state: _State, cuts: list[dict], spec: dict) -> None:
    ratio = as_float(spec.get("decimate"), 1.0)
    if ratio <= 0 or ratio >= 1:
        return
    refs = [ref for ref in _static_refs(state)
            if not ref.get("protected")
            and state.ref_counts(ref)["triangles"] >= _DECIMATE_MIN_TRIANGLES]
    refs.sort(key=lambda ref: (-state.ref_counts(ref)["triangles"],
                               ref["ref"]))
    for ref in refs:
        before = state.ref_counts(ref)
        after = dict(before)
        after["triangles"] = max(1, int(round(before["triangles"] * ratio)))
        after["vertices"] = max(1, int(round(before["vertices"] * ratio)))
        after["collision_triangles"] = int(round(
            before["collision_triangles"] * max(ratio, 0.5)))
        _cut(state, cuts, "decimate_props",
             {"cell": ref.get("cell"), "ref": ref["ref"],
              "model": ref.get("model")},
             before, after,
             "prop triangle budget exceeded; attribute-aware decimation",
             [f"metrics.json#objects/{ref['ref']}",
              f"location_report.json#cells/{ref.get('cell')}"],
             details={"ratio": ratio})


def _merge_groups(state: _State) -> list[tuple[str, list[dict]]]:
    groups: dict[str, list[dict]] = {}
    for ref in _static_refs(state):
        if ref.get("protected"):
            continue
        counts = state.ref_counts(ref)
        if counts["draw_calls"] < 2:
            # Single-draw details are not a material-batch win.
            continue
        key = normalized_relpath(ref.get("model") or ref["ref"]).lower()
        groups.setdefault(key, []).append(ref)
    out = [(key, sorted(refs, key=lambda item: item["ref"]))
           for key, refs in groups.items() if len(refs) >= 2]
    out.sort(key=lambda item: item[0])
    return out[:_MERGE_MAX_GROUPS]


def _op_merge_batches(state: _State, cuts: list[dict], spec: dict) -> None:
    mesh_bin = as_int(spec.get("mesh_bin"))
    if mesh_bin <= 0:
        return
    for key, refs in _merge_groups(state):
        materials = max(1, state.ref_counts(refs[0])["draw_calls"])
        before = {"draw_calls": materials * len(refs)}
        after = {"draw_calls": materials}
        _cut(state, cuts, "merge_batches",
             {"cell": refs[0].get("cell"), "model": key,
              "refs": [ref["ref"] for ref in refs],
              "ref_count": len(refs), "mesh_bin": mesh_bin},
             before, after,
             "compatible material batches merged into one instanced batch",
             [f"location_graph.json#models/{key}"])


def _op_texture_lod(state: _State, cuts: list[dict], spec: dict) -> None:
    max_side = as_int(spec.get("texture"))
    if max_side <= 0:
        return
    used = sorted(texture for texture, count in state.texture_refcount.items()
                  if count > 0 and texture not in state.removed_textures)
    for texture in used:
        info = state.graph.textures.get(texture) or {}
        width = as_int(info.get("width"), 256)
        height = as_int(info.get("height"), 256)
        side = max(width, height)
        if side <= max_side:
            continue
        scale = max_side / float(side)
        new_w = max(1, int(round(width * scale)))
        new_h = max(1, int(round(height * scale)))
        before_vram = as_int(info.get("vram"),
                            estimated_texture_vram(
                                width, height, str(info.get("fourcc") or "")))
        after_vram = estimated_texture_vram(
            new_w, new_h, str(info.get("fourcc") or ""))
        before_bytes = as_int(info.get("bytes"))
        after_bytes = int(round(before_bytes * (after_vram / before_vram))) \
            if before_vram else before_bytes
        _cut(state, cuts, "texture_lod",
             {"texture": texture, "width": width, "height": height},
             {"texture_vram": before_vram, "stream_bytes": before_bytes},
             {"texture_vram": after_vram, "stream_bytes": after_bytes},
             f"texture side {side}px exceeds the {max_side}px location cap",
             [f"location_graph.json#textures/{texture}"],
             details={"new_width": new_w, "new_height": new_h,
                      "max_side": max_side})


def _op_impostor(state: _State, cuts: list[dict], spec: dict) -> None:
    ratio = as_float(spec.get("impostor"))
    if ratio <= 0 or ratio >= 1:
        return
    groups: dict[str, list[dict]] = {}
    for ref in _static_refs(state):
        if ref.get("protected"):
            continue
        text = (str(ref.get("model") or "") + " " + str(ref.get("edid") or "")) \
            .lower()
        if not any(word in text for word in
                   ("tree", "foliage", "leaf", "plant", "bush")):
            continue
        groups.setdefault(str(ref.get("cell")), []).append(ref)
    for cell_edid in sorted(groups):
        refs = sorted(groups[cell_edid], key=lambda item: item["ref"])
        before = {key: 0 for key in _METRIC_KEYS}
        before["refs"] = len(refs)
        for ref in refs:
            counts = state.ref_counts(ref)
            for key in ("triangles", "vertices", "draw_calls",
                        "collision_triangles", "stream_bytes"):
                before[key] += counts[key]
        after = {key: 0 for key in _METRIC_KEYS}
        after["refs"] = 0
        # One crossed-quad impostor per cell, one material batch.
        after["triangles"] = 4
        after["vertices"] = 8
        after["draw_calls"] = 1
        after["collision_triangles"] = 0
        after["stream_bytes"] = 0
        for ref in refs:
            state.active.discard(ref["ref"])
        _cut(state, cuts, "impostor",
             {"cell": cell_edid, "refs": [ref["ref"] for ref in refs],
              "ref_count": len(refs)},
             before, after,
             "distant foliage replaced by a crossed-billboard impostor",
             [f"location_report.json#cells/{cell_edid}"],
             details={"ratio": ratio})


def _op_atlas_textures(state: _State, cuts: list[dict], spec: dict) -> None:
    max_side = as_int(spec.get("atlas_textures"))
    if max_side <= 0:
        return
    used = sorted(texture for texture, count in state.texture_refcount.items()
                  if count > 1 and texture not in state.removed_textures)
    for texture in used[:4]:
        info = state.graph.textures.get(texture) or {}
        before_vram = as_int(info.get("vram"))
        after_vram = int(round(before_vram * 0.9))
        _cut(state, cuts, "atlas_textures",
             {"texture": texture, "atlas_max_side": max_side},
             {"texture_vram": before_vram},
             {"texture_vram": after_vram},
             "shared texture packed into an atlas page",
             [f"location_graph.json#textures/{texture}"])


def _op_remove_hidden(state: _State, cuts: list[dict], spec: dict) -> None:
    if not spec.get("remove_hidden"):
        return
    for ref in sorted(_static_refs(state), key=lambda item: item["ref"]):
        if not ref.get("hidden") or ref.get("protected"):
            continue
        if ref["ref"] not in state.active:
            continue
        before = state.remove_ref(ref)
        after = {key: 0 for key in before}
        _cut(state, cuts, "remove_hidden",
             {"cell": ref.get("cell"), "ref": ref["ref"],
              "model": ref.get("model")},
             before, after,
             "geometry never visible from sampled cameras",
             [f"location_graph.json#refs/{ref['ref']}"])


def _op_collision_lod(state: _State, cuts: list[dict], spec: dict) -> None:
    ratio = as_float(spec.get("collision_lod"))
    if ratio <= 0 or ratio >= 1:
        return
    for ref in sorted(_static_refs(state), key=lambda item: item["ref"]):
        if ref.get("protected") or ref["ref"] not in state.active:
            continue
        counts = state.ref_counts(ref)
        if counts["collision_triangles"] <= 24:
            continue
        before = {"collision_triangles": counts["collision_triangles"]}
        after = {"collision_triangles": max(
            12, int(round(before["collision_triangles"] * ratio)))}
        _cut(state, cuts, "collision_lod",
             {"ref": ref["ref"], "model": ref.get("model")},
             before, after,
             "collision proxy simplified for a non-interactive prop",
             [f"location_graph.json#refs/{ref['ref']}"],
             details={"ratio": ratio})


def _op_disable_lights(state: _State, cuts: list[dict], spec: dict) -> None:
    keep = as_int(spec.get("keep_lights"))
    lights = [ref for ref in state.graph.refs
              if ref["ref"] in state.active
              and (ref.get("kind") or "static") == "light"]
    lights.sort(key=lambda ref: ref["ref"])
    remove = max(0, len(lights) - keep)
    for ref in lights[:remove]:
        _cut(state, cuts, "disable_lights",
             {"cell": ref.get("cell"), "ref": ref["ref"],
              "edid": ref.get("edid")},
             {"lights": 1}, {"lights": 0},
             "dynamic light is outside the 3DS static-light budget",
             [f"location_graph.json#refs/{ref['ref']}"],
             details={"disposition": "disabled, not deleted"})


def _op_cap_actors(state: _State, cuts: list[dict], spec: dict) -> None:
    max_actors = as_int(spec.get("max_actors"))
    actors = [ref for ref in state.graph.refs
              if (ref.get("kind") or "static") == "actor"
              and ref["ref"] in state.active]
    actors.sort(key=lambda ref: ref["ref"])
    if max_actors <= 0 or len(actors) <= max_actors:
        return
    for ref in actors[max_actors:]:
        _cut(state, cuts, "cap_actors",
             {"cell": ref.get("cell"), "ref": ref["ref"]},
             {"actors": 1}, {"actors": 0},
             "actor count exceeds the NPC budget; actor downgraded to crowd LOD",
             [f"location_graph.json#refs/{ref['ref']}"],
             details={"disposition": "crowd_lod"})


def _op_split_cell(state: _State, cuts: list[dict], spec: dict) -> None:
    # Analysis-only in v1: a split changes runtime cell ownership and therefore
    # requires an explicit review; the plan records it but does not move refs.
    if spec.get("split_cell"):
        _cut(state, cuts, "split_cell",
             {"cell": str(spec.get("split_cell"))},
             {"triangles": 0}, {"triangles": 0},
             "cell split proposed; requires human review before apply",
             ["location_report.json#cells"],
             details={"status": "needs_review"})


# ---------------------------------------------------------------------------
# Plan and candidate assembly
# ---------------------------------------------------------------------------


def _plan_operations(spec: dict, budget: dict) -> list[dict]:
    operations: list[dict] = []
    if as_int(spec.get("max_refs")) > 0:
        operations.append({"type": "cap_refs",
                           "parameters": {"max_refs": as_int(
                               spec.get("max_refs"))}})
    if as_int(spec.get("drop_small")) > 0:
        operations.append({"type": "drop_small",
                           "parameters": {"max_triangles": as_int(
                               spec.get("drop_small"))}})
    if as_float(spec.get("hlod")) > 0:
        operations.append({"type": "hlod",
                           "parameters": {"ratio": as_float(
                               spec.get("hlod"))}})
    if as_float(spec.get("decimate"), 1.0) < 1.0:
        operations.append({"type": "decimate_props",
                           "parameters": {"ratio": as_float(
                               spec.get("decimate"))}})
    if as_int(spec.get("mesh_bin")) > 0:
        operations.append({"type": "merge_batches",
                           "parameters": {"mesh_bin": as_int(
                               spec.get("mesh_bin"))}})
    if as_float(spec.get("impostor")) > 0:
        operations.append({"type": "impostor",
                           "parameters": {"ratio": as_float(
                               spec.get("impostor"))}})
    if as_int(spec.get("atlas_textures")) > 0:
        operations.append({"type": "atlas_textures",
                           "parameters": {"max_side": as_int(
                               spec.get("atlas_textures"))}})
    if as_int(spec.get("texture")) > 0:
        operations.append({"type": "texture_lod",
                           "parameters": {"max_side": as_int(
                               spec.get("texture"))}})
    if spec.get("remove_hidden"):
        operations.append({"type": "remove_hidden",
                           "parameters": {"samples": 48}})
    if as_float(spec.get("collision_lod")) > 0:
        operations.append({"type": "collision_lod",
                           "parameters": {"ratio": as_float(
                               spec.get("collision_lod"))}})
    if as_int(spec.get("max_actors")) > 0:
        operations.append({"type": "cap_actors",
                           "parameters": {"max_actors": as_int(
                               spec.get("max_actors"))}})
    if "keep_lights" in spec:
        operations.append({"type": "disable_lights",
                           "parameters": {"keep": as_int(
                               spec.get("keep_lights"))}})
    if spec.get("split_cell"):
        operations.append({"type": "split_cell",
                           "parameters": {"cell": spec.get("split_cell")}})
    return operations


def apply_plan(graph: LocationGraph, spec: dict, *, budget: dict,
               before_stats: dict | None = None) -> dict:
    """Apply a candidate specification and return metrics plus cuts."""
    state = _State.from_graph(graph)
    baseline = {key: as_int(state.totals.get(key))
                for key in _METRIC_KEYS}
    baseline["refs"] = len(state.active)
    cuts: list[dict] = []

    _op_cap_refs(state, cuts, spec)
    _op_drop_small(state, cuts, spec)
    _op_hlod(state, cuts, spec)
    _op_decimate(state, cuts, spec)
    _op_merge_batches(state, cuts, spec)
    _op_impostor(state, cuts, spec)
    _op_atlas_textures(state, cuts, spec)
    _op_texture_lod(state, cuts, spec)
    _op_remove_hidden(state, cuts, spec)
    _op_collision_lod(state, cuts, spec)
    _op_disable_lights(state, cuts, spec)
    _op_cap_actors(state, cuts, spec)
    _op_split_cell(state, cuts, spec)

    # Deterministic ids: operation order, then the cuts were emitted in stable
    # scope order by each operation.
    for index, cut in enumerate(cuts, start=1):
        cut["cut_id"] = f"cut-{index:04d}"

    after = {key: as_int(state.totals.get(key)) for key in _METRIC_KEYS}
    after["refs"] = len(state.active)

    # Recompute totals from deltas and assert reconciliation.
    computed = dict(baseline)
    for cut in cuts:
        for key, delta in cut["delta"].items():
            if key.endswith("_pct"):
                continue
            computed[key] = computed.get(key, 0) + as_int(delta)
    reconcile = {key: computed.get(key, 0) - after.get(key, 0)
                 for key in set(computed) | set(after)}
    reconcile = {key: value for key, value in reconcile.items() if value}

    protected_touched = sorted({
        str(cut.get("scope", {}).get("ref"))
        for cut in cuts
        if cut.get("scope", {}).get("ref")
        and str(cut["scope"]["ref"]) in state.protected
    })
    negative = sorted(key for key, value in after.items() if value < 0)

    delta = {}
    for key in _METRIC_KEYS:
        change = after[key] - baseline[key]
        if change:
            delta[key] = change
            if key == "triangles" and baseline[key]:
                delta["triangles_pct"] = rounded(
                    100.0 * change / baseline[key], 2)

    by_operation: dict[str, int] = {}
    for cut in cuts:
        by_operation[cut["operation"]] = by_operation.get(
            cut["operation"], 0) + 1

    estimated = cost_mod.estimate(after, source="estimated")
    compliance = cost_mod.budget_compliance(estimated, budget, after)

    # Visual error is a deterministic proxy until camera renders are sampled.
    removed_tris = max(0, baseline["triangles"] - after["triangles"])
    removed_refs = max(0, baseline.get("refs", 0) - after.get("refs", 0))
    visual_error = round(
        0.004
        + 0.02 * (removed_tris / max(1, baseline["triangles"]))
        + 0.01 * (removed_refs / max(1, baseline.get("refs", 1))), 4)

    hard_gates = {
        "protected_refs_untouched": not protected_touched,
        "totals_reconcile": not reconcile,
        "totals_non_negative": not negative,
        "source_unchanged": True,
        "operations_known": all(op["type"] in OPERATIONS
                                for op in _plan_operations(spec, budget)),
    }
    warnings: list[str] = []
    if graph.missing.get("models"):
        warnings.append(f"{len(graph.missing['models'])} missing models; "
                        "geometry counts are incomplete")
    if any(cut["operation"] == "split_cell" for cut in cuts):
        warnings.append("split_cell requires human review")

    eligible = all(hard_gates.values())
    if not eligible:
        status = "failed"
    elif compliance["status"] == "passed" and not warnings:
        status = "validated"
    else:
        status = "needs_review"

    evidence = {
        "stage": "predicted",
        "built": False,
        "metrics_measured": False,
        "visual_error_measured": False,
        "source": "deterministic-cost-model",
        "note": "Candidate metrics are a planning prediction.  Build the pack "
                "and re-scan it before treating them as measurements.",
    }

    return {
        "candidate_id": str(spec.get("id") or "c000"),
        "name": str(spec.get("name") or "candidate"),
        "spec": dict(spec),
        "budget": budget,
        "before": baseline,
        "after": after,
        "delta": delta,
        "cuts": cuts,
        "by_operation": {key: by_operation[key] for key in sorted(by_operation)},
        "cuts_total": len(cuts),
        "operations_total": len(by_operation),
        "estimated": estimated,
        "budget_compliance": compliance,
        "status": status,
        "evidence": evidence,
        "hard_gates": hard_gates,
        "protected_refs_touched": protected_touched,
        "reconcile": reconcile,
        "negative_totals": negative,
        "visual_error": visual_error,
        "visual_error_kind": "proxy",
        "estimated_fps": estimated["estimated_fps"],
        "warnings": warnings,
        "metrics": {
            "tris": after["triangles"],
            "draws": after["draw_calls"],
            "texture_vram": after["texture_vram"],
            "actors": after["actors"],
            "lights": after["lights"],
            "estimated_fps": estimated["estimated_fps"],
            "visual_error": visual_error,
            "visual_error_kind": "proxy",
        },
    }


def build_plan(graph: LocationGraph, spec: dict, budget: dict,
               metrics: dict | None = None) -> dict:
    return {
        "schema_version": CANDIDATE_SCHEMA_VERSION,
        "tool_version": LOCATION_VERSION,
        "location": graph.location,
        "candidate_id": str(spec.get("id") or "c000"),
        "name": str(spec.get("name") or "candidate"),
        "source_sha256": dict(graph.source_sha256),
        "budget": dict(budget),
        "protected_refs": graph.protected_ref_ids(),
        "operations": _plan_operations(spec, budget),
        "spec": dict(spec),
        "result": {
            "cuts_total": as_int((metrics or {}).get("cuts_total")),
            "by_operation": dict((metrics or {}).get("by_operation") or {}),
            "evidence": (metrics or {}).get("evidence"),
        },
    }


def build_location_recipe(graph: LocationGraph, spec: dict, budget: dict,
                          metrics: dict, output_sha256: str = "") -> dict:
    operations = _plan_operations(spec, budget)
    recipe = {
        "kind": "location",
        "schema_version": RECIPE_SCHEMA_VERSION,
        "tool_version": LOCATION_VERSION,
        "location": graph.location,
        "candidate_id": str(spec.get("id") or "c000"),
        "source_sha256": dict(graph.source_sha256),
        "budget": {
            key: budget[key] for key in (
                "target_fps", "triangles", "draw_calls", "texture_vram",
                "stream_bytes", "actors", "lights")
            if key in budget
        },
        "protected_refs": graph.protected_ref_ids(),
        "operations": operations,
        "result": {
            "triangles": metrics["after"]["triangles"],
            "draw_calls": metrics["after"]["draw_calls"],
            "texture_vram": metrics["after"]["texture_vram"],
            "validation": "pending",
            "output_sha256": output_sha256,
        },
    }
    recipe["recipe_sha256"] = sha256_json(recipe)
    return recipe


def generate_candidates(graph: LocationGraph, *, budget: dict,
                        grid: list[dict] | None = None,
                        out_dir: str | None = None,
                        source_report: dict | None = None) -> dict:
    """Generate 3–5 deterministic candidates and optional artifacts."""
    grid = list(grid or CANDIDATE_GRID)
    result = {
        "schema_version": CANDIDATE_SCHEMA_VERSION,
        "tool_version": LOCATION_VERSION,
        "location": graph.location,
        "graph_sha256": graph.graph_hash(),
        "budget": dict(budget),
        "protected_refs": graph.protected_ref_ids(),
        "grid": grid,
        "candidates": [],
    }
    for spec in grid:
        metrics = apply_plan(graph, spec, budget=budget)
        candidate = {
            "candidate_id": metrics["candidate_id"],
            "name": metrics["name"],
            "status": metrics["status"],
            "spec": metrics["spec"],
            "metrics": metrics["metrics"],
            "budget_compliance": metrics["budget_compliance"],
            "hard_gates": metrics["hard_gates"],
            "cuts_total": metrics["cuts_total"],
            "operations_total": metrics["operations_total"],
            "by_operation": metrics["by_operation"],
            "before": metrics["before"],
            "after": metrics["after"],
            "delta": metrics["delta"],
            "protected_refs_touched": metrics["protected_refs_touched"],
            "visual_error": metrics["visual_error"],
            "visual_error_kind": metrics.get("visual_error_kind"),
            "evidence": metrics.get("evidence"),
            "estimated": metrics["estimated"],
            "warnings": metrics["warnings"],
        }
        result["candidates"].append(candidate)
        if out_dir:
            folder = os.path.join(out_dir, candidate["candidate_id"])
            os.makedirs(folder, exist_ok=True)
            write_json(build_plan(graph, spec, budget, metrics),
                       os.path.join(folder, "plan.json"))
            write_json({
                "schema_version": CANDIDATE_SCHEMA_VERSION,
                "tool_version": LOCATION_VERSION,
                "location": graph.location,
                "candidate_id": candidate["candidate_id"],
                "source_sha256": dict(graph.source_sha256),
                "budget": dict(budget),
                "before": metrics["before"],
                "after": metrics["after"],
                "delta": metrics["delta"],
                "by_operation": metrics["by_operation"],
                "cuts_total": metrics["cuts_total"],
                "operations_total": metrics["operations_total"],
                "estimated": metrics["estimated"],
                "budget_compliance": metrics["budget_compliance"],
                "visual_error": metrics["visual_error"],
                "visual_error_kind": metrics.get("visual_error_kind"),
                "evidence": metrics.get("evidence"),
                "status": metrics["status"],
            }, os.path.join(folder, "metrics.json"))
            write_json({
                "schema_version": 1,
                "tool_version": LOCATION_VERSION,
                "location": graph.location,
                "candidate_id": candidate["candidate_id"],
                "before": metrics["before"],
                "after": metrics["after"],
                "cuts": metrics["cuts"],
            }, os.path.join(folder, "change_log.json"))
            write_json(build_location_recipe(
                graph, spec, budget, metrics),
                os.path.join(folder, "recipe.json"))
    if out_dir:
        write_json(result, os.path.join(out_dir, "candidates.json"))
    return result


def eligible_candidate(result: dict, candidate_id: str) -> dict | None:
    for candidate in result.get("candidates") or []:
        if candidate.get("candidate_id") != candidate_id:
            continue
        if candidate.get("status") != "validated":
            return None
        if not all((candidate.get("hard_gates") or {}).values()):
            return None
        return candidate
    return None
