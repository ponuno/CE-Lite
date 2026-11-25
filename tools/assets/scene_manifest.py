#!/usr/bin/env python3
"""Resolved scene manifest: one record per source reference, before baking.

The converter used to decide visibility separately in the visual batch, the
collision pass, the door graph, the item pass and the NPC pass.  This module
builds the single catalog those layers must agree on: the reference identity,
its owning and spatial cell, the source transform in world space, the resolved
initial enable state, and the intended runtime representation.

The manifest is written before mesh merging.  It deliberately keeps disabled
logical records: a reference the game starts hidden is not deleted from the
source, it is marked inactive so a later runtime activation still has an
identity and a placement.  Unsupported enable chains are kept and named.

Output is JSON Lines (one object per reference), sorted by owning cell and
FormID, so two runs over the same inputs are byte-comparable.
"""

from __future__ import annotations

import hashlib
import json
import os

import convert_cell
import dynamic_objects
import item_objects
import nif
import ref_state
import ref_transform

SCHEMA = "ce-lite-resolved-scene/2"

ITEM_SIGNATURES = frozenset(getattr(item_objects, "ITEM_SIGNATURES", ()))
CONTAINER_SIGNATURES = frozenset(
    getattr(item_objects, "CONTAINER_SIGNATURES", ()))


def _hex(value):
    return None if value is None else f"0x{int(value) & 0xFFFFFFFF:08X}"


def _round(values, places=4):
    return [round(float(value), places) for value in values]


def _matrix_values(matrix):
    return [round(float(matrix[row][col]), 6)
            for row in range(4) for col in range(4)]


class ModelIndex:
    """Resolve and hash each source model once."""

    def __init__(self, game):
        self.game = game
        self.cache: dict[str, dict] = {}

    def describe(self, model: str | None) -> dict:
        if not model:
            return {"status": "no_model"}
        key = model.replace("\\", "/").lstrip("/").lower()
        if key in self.cache:
            return self.cache[key]
        try:
            data, archive, resolved = self.game.read_model(model)
        except Exception as exc:
            entry = {"status": "missing", "requested": model,
                     "error": f"{type(exc).__name__}: {exc}"}
            self.cache[key] = entry
            return entry
        try:
            root_name, root_matrix = nif.NifFile(data).root_transform()
            root = {"name": root_name, "matrix": _matrix_values(root_matrix)}
        except Exception as exc:
            root = {"status": "unreadable", "error": f"{type(exc).__name__}: {exc}"}
        entry = {
            "status": "resolved",
            "requested": model.replace("\\", "/"),
            "resolved": resolved,
            "archive": archive,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            # A placed reference replaces this root transform; it is kept so a
            # reader can verify which rule the bake used.
            "root_transform": root,
            "root_replaced": True,
        }
        self.cache[key] = entry
        return entry


def _representation(esm, ref, form):
    """Intended runtime representation for a reference.

    This is the same signature-level classification the builders use.  A
    dynamic *candidate* still needs a collision primitive; the actual outcome
    is recorded in ``coverage-report.json`` so a candidate that stayed static
    is visible rather than silently assumed.
    """
    primitive = getattr(ref, "primitive", None)
    if primitive is not None:
        # XPRM is an editor primitive.  The base model is never drawn, even for
        # trigger activators that kept a copied model.  Only CollisionMarker
        # primitives are collision; room, portal, occlusion and trigger volumes
        # are reported unsupported rather than guessed as scenery.
        if ref.base_id == 0x21:
            return "primitive_collision", "collision_marker"
        return "excluded", "primitive"
    if form is None:
        return "excluded", "missing_base"
    if form.is_actor:
        return "npc", "actor"
    if form.signature == "DOOR":
        if ref.teleport is not None:
            return "door", "teleport"
        return "static_door", "no_teleport"
    if form.signature in CONTAINER_SIGNATURES:
        return "container", "signature"
    model_path = (getattr(form, "render_model", None) or
                  getattr(form, "world_model", None) or form.model)
    if form.signature in dynamic_objects.MOVABLE_SIGNATURES and model_path:
        return "dynamic_candidate", "movable_signature"
    if form.signature in ITEM_SIGNATURES:
        return "item", "signature"
    if not model_path:
        return "excluded", "no_model"
    # Marker/editor helper meshes are placed in the source but never rendered
    # by the game.  They are excluded by a reported rule, not silently by the
    # renderable-mesh counter.
    model = model_path.replace("\\", "/").lower()
    edid = (getattr(form, "edid", None) or "").lower()
    if ("marker" in model.rsplit("/", 1)[-1]
            or edid.startswith("marker") or "audiomarker" in edid):
        return "excluded", "editor_marker"
    return "static", "model"


def _entry(esm, ref, owning_cell, spatial_cell, state, models):
    form = esm.form(ref.base_id)
    representation, reason = _representation(esm, ref, form)
    if not state.enabled:
        representation = "inactive"
    matrix = convert_cell.ref_matrix(ref)
    model = ((getattr(form, "render_model", None) or
              getattr(form, "world_model", None) or form.model)
             if form else None)
    primitive = getattr(ref, "primitive", None)
    record = {
        "schema": SCHEMA,
        "reference": _hex(ref.form_id),
        "base": _hex(ref.base_id),
        "signature": getattr(form, "signature", None) if form else None,
        "owning_cell": _hex(owning_cell.form_id),
        "owning_edid": getattr(owning_cell, "edid", "") or "",
        "owning_kind": "interior" if owning_cell.is_interior else "exterior",
        "spatial_cell": _hex(spatial_cell.form_id),
        "grid": ([int(spatial_cell.grid_x), int(spatial_cell.grid_y)]
                 if spatial_cell is not None and spatial_cell.grid_x is not None
                 else None),
        "source": {
            "position": _round((ref.x, ref.y, ref.z)),
            "rotation": _round((ref.rx, ref.ry, ref.rz), 6),
            "scale": round(float(ref.scale if ref.scale else 1.0), 6),
        },
        "world_matrix": _matrix_values(matrix),
        "initial_flags": int(getattr(ref, "flags", 0) or 0),
        "deleted": bool(getattr(ref, "deleted", False)),
        "enable_parent": _hex(state.parent),
        "enable_parent_flags": int(getattr(ref, "enable_parent_flags", 0) or 0),
        "state": state.reason,
        "state_supported": bool(state.supported),
        "state_depth": int(state.depth),
        "representation": representation,
        "representation_reason": reason,
        "physics": ("body" if representation == "dynamic_candidate"
                    else "static_shape" if representation in
                    ("static", "item", "container", "door", "static_door",
                     "primitive_collision")
                    else "none"),
        "model": model,
        "world_model": getattr(form, "world_model", None) if form else None,
        "model_source": models.describe(model),
        "root_policy": "replace_root",
        "resolver": (f"ref_state/2+{ref_transform.RESOLVER_VERSION}+"
                     "root-replace/1"),
    }
    if primitive is not None:
        record["primitive"] = {
            "type": int(primitive.kind),
            "half_extents": _round((primitive.x, primitive.y, primitive.z)),
        }
    if ref.teleport is not None:
        record["teleport"] = {
            "target_ref": _hex(ref.teleport.dest_id),
            "landing": _round((ref.teleport.x, ref.teleport.y,
                               ref.teleport.z)),
            "yaw": round(float(ref.teleport.rz), 6),
            "flags": int(ref.teleport.flags),
        }
    return record


def build(esm, game, cells, refs_by_cell, interior_refs=None):
    """Return ``(records, stats)`` for every in-scope reference."""
    models = ModelIndex(game)
    state_cache: dict[int, ref_state.RefState] = {}
    records = []
    stats = {"records": 0, "active": 0, "inactive": 0, "unsupported": 0,
             "by_representation": {}, "by_state": {}, "missing_models": 0}

    def state_for(ref):
        state = state_cache.get(ref.form_id)
        if state is None:
            state = ref_state.resolve_ref(esm, ref)
            state_cache[ref.form_id] = state
        return state

    def add(ref, owning_cell, spatial_cell):
        state = state_for(ref)
        record = _entry(esm, ref, owning_cell, spatial_cell, state, models)
        records.append(record)
        stats["records"] += 1
        if not state.supported:
            stats["unsupported"] += 1
        elif state.enabled:
            stats["active"] += 1
        else:
            stats["inactive"] += 1
        stats["by_representation"][record["representation"]] = (
            stats["by_representation"].get(record["representation"], 0) + 1)
        stats["by_state"][record["state"]] = (
            stats["by_state"].get(record["state"], 0) + 1)
        if record["model_source"].get("status") == "missing":
            stats["missing_models"] += 1

    by_id = {cell.form_id: cell for cell in cells}
    for cell in sorted(cells, key=lambda c: (c.grid_y, c.grid_x)):
        for ref in refs_by_cell.get(cell.form_id, ()):
            # Assignment already re-homes persistent refs by position, so the
            # owning cell is the reference's source group and the spatial cell
            # is where the runtime must draw it.
            add(ref, cell, cell)
    if interior_refs:
        for form_id in sorted(interior_refs):
            cell = esm.cell_by_formid(form_id)
            if cell is None:
                continue
            for ref in interior_refs[form_id]:
                add(ref, cell, cell)
    records.sort(key=lambda item: (item["owning_cell"] or "",
                                   item["reference"] or ""))
    return records, stats


def write(path: str, records) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False,
                                    sort_keys=True) + "\n")
    os.replace(tmp, path)


__all__ = ["SCHEMA", "ModelIndex", "build", "write"]
