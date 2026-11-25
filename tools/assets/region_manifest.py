#!/usr/bin/env python3
"""Deterministic region -> winning-asset manifest for canary selection.

A *region* is a set of ESM cells (a town, or a dense worldspace area).  The
manifest lists every winning VFS asset the region references: placed models,
their textures/LODs/animations (from the converter asset graph), landscape
and water textures, and flags which models carry collision.  No filenames
are guessed; everything comes from ESM records plus the resolved VFS.

Usage:
    python tools/assets/region_manifest.py \
        --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
        --region goodsprings \
        --vfs D:/ce-lite-fnv-v1/reports/02-vfs.json \
        --graph D:/ce-lite-fnv-v1/reports/02-graph.json \
        --out D:/ce-lite-fnv-v1/canary/goodsprings/manifest.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import esm as esm_mod  # noqa: E402

# The three canary regions required by docs/PROMPT-fnv-full-conversion.md §5.
CANARY_REGIONS = {
    "goodsprings": {"edid_prefix": "goodsprings"},
    "primm": {"edid_prefix": "primm"},
    "vegas": {"world_edids": ["freesideworld", "thestripworldnew"],
              "exterior_only": True},
}


def normalize_virtual_path(path: str | None) -> str:
    """MODL/TX00/NNAM style path -> VFS virtual path (lower, forward slashes)."""
    value = (path or "").replace("\\", "/").strip().lstrip("/")
    if value.lower().startswith("data/"):
        value = value[5:]
    return value.lower()


def model_virtual_path(path: str | None) -> str:
    """ESM MODL paths omit the leading ``meshes/`` that VFS paths use."""
    value = normalize_virtual_path(path)
    if value and not value.startswith("meshes/"):
        value = "meshes/" + value
    return value


def texture_virtual_path(path: str | None) -> str:
    """TX00/NIF texture refs omit ``textures/`` (or carry ``Data\\``)."""
    value = normalize_virtual_path(path)
    if value and not value.startswith("textures/"):
        value = "textures/" + value
    return value


def default_esm(game: str) -> str:
    data = os.path.join(game, "Data")
    if not os.path.isdir(data):
        data = game
    return os.path.join(data, "FalloutNV.esm")


def host_path(value: str) -> str:
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


def cells_for_region(esm: esm_mod.EsmFile, spec: dict) -> list:
    """Resolve a region spec to cells, deterministically ordered."""
    prefix = (spec.get("edid_prefix") or "").lower()
    world_edids = [w.lower() for w in spec.get("world_edids") or []]
    exterior_only = bool(spec.get("exterior_only"))
    if prefix:
        cells = [c for c in esm.cells()
                 if (c.edid or "").lower().startswith(prefix)]
    elif world_edids:
        world_ids = [esm.world_by_edid(w) for w in world_edids]
        cells = []
        for world_id in world_ids:
            if world_id is None:
                continue
            cells.extend(esm.exterior_cells(world_id))
    else:
        raise ValueError(f"region spec needs edid_prefix or world_edids: {spec}")
    if exterior_only:
        cells = [c for c in cells if not c.is_interior]
    return sorted(cells, key=lambda c: (c.edid or "").lower())


def _add(assets: dict, vpath: str, role: str, cell_edid: str, kind_hint: str):
    entry = assets.setdefault(vpath, {
        "virtual_path": vpath, "kind": kind_hint, "roles": [],
        "referenced_by_cells": [],
    })
    if role not in entry["roles"]:
        entry["roles"].append(role)
    if cell_edid and cell_edid not in entry["referenced_by_cells"]:
        entry["referenced_by_cells"].append(cell_edid)


def region_manifest(esm: esm_mod.EsmFile, cells: list, vfs_files: list,
                    graph: dict | None = None) -> dict:
    """Build the region asset manifest.

    ``vfs_files`` is the ``files`` list of a resolved VFS report;
    ``graph`` is an optional converter asset graph used to expand models
    into their textures, LODs and animations.
    """
    vfs_by_path = {}
    for item in vfs_files or []:
        vfs_by_path[normalize_virtual_path(item["virtual_path"])] = item

    nodes_by_path = {}
    if graph:
        for node in graph.get("nodes", {}).values():
            nodes_by_path[normalize_virtual_path(node.get("path"))] = node

    assets: dict[str, dict] = {}
    unresolved: list[dict] = []

    def reference(raw_path: str, role: str, cell_edid: str, kind_hint: str):
        if kind_hint == "model":
            vpath = model_virtual_path(raw_path)
        elif kind_hint == "texture":
            vpath = texture_virtual_path(raw_path)
        else:
            vpath = normalize_virtual_path(raw_path)
        if not vpath:
            return
        _add(assets, vpath, role, cell_edid, kind_hint)
        if vpath not in vfs_by_path:
            unresolved.append({"virtual_path": vpath, "role": role,
                               "cell": cell_edid})

    for cell in cells:
        cell_edid = cell.edid or f"0x{cell.form_id:08X}"
        for ref in esm.refs(cell):
            form = esm.form(ref.base_id)
            model = ((getattr(form, "render_model", None) or form.model)
                     if form else None)
            if not model:
                continue
            edid = (form.edid or "").lower()
            if edid.startswith("marker") or "audiomarker" in edid:
                continue
            role = "actor_model" if form.is_actor else "model"
            reference(model, role, cell_edid, "model")
        land = esm.land(cell)
        if land is not None:
            if land.texture:
                reference(land.texture, "land_texture", cell_edid, "texture")
            for layer in land.base_layers + land.alpha_layers:
                path = layer.texture or esm.land_texture_path(layer.texture_id)
                if path:
                    reference(path, "land_texture", cell_edid, "texture")
        water = esm.water_type(cell)
        if water is not None and water.texture:
            reference(water.texture, "water_texture", cell_edid, "texture")

    # Expand referenced models through the graph: textures, LODs, animations,
    # and collision hosts (FNV embeds collision shapes inside the NIF).
    for vpath, entry in list(assets.items()):
        if entry["kind"] != "model":
            continue
        node = nodes_by_path.get(vpath)
        if not node:
            continue
        meta = node.get("meta") or {}
        cell_edid = entry["referenced_by_cells"][0] if entry["referenced_by_cells"] else ""
        for tex in meta.get("textures") or []:
            reference(tex, "texture", cell_edid, "texture")
        for lod in meta.get("lods") or []:
            reference(lod, "lod_model", cell_edid, "model")
        for anim in meta.get("animations") or []:
            reference(anim, "animation", cell_edid, "animation")
        collision = meta.get("collision") or {}
        if collision.get("count"):
            if "collision" not in entry["roles"]:
                entry["roles"].append("collision")

    # Attach VFS provenance to every resolved asset.
    resolved = {}
    unresolved_paths = {u["virtual_path"] for u in unresolved}
    for vpath, entry in assets.items():
        item = vfs_by_path.get(vpath)
        if item is None:
            continue
        entry["kind"] = item.get("kind", entry["kind"])
        entry["source_sha256"] = item.get("sha256", "")
        entry["bytes"] = item.get("bytes", 0)
        entry["source_type"] = item.get("source_type")
        entry["archive"] = item.get("archive")
        resolved[vpath] = entry

    return {
        "cells": [{"edid": c.edid, "form_id": f"0x{c.form_id:08X}",
                   "interior": c.is_interior} for c in cells],
        "assets": dict(sorted(resolved.items())),
        "unresolved": sorted(unresolved, key=lambda u: u["virtual_path"]),
        "unresolved_paths": sorted(unresolved_paths),
        "counts": {
            "cells": len(cells),
            "assets": len(resolved),
            "unresolved": len(unresolved_paths),
            "by_kind": _count_by_kind(resolved),
        },
    }


def _count_by_kind(assets: dict) -> dict:
    counts: dict[str, int] = {}
    for entry in assets.values():
        counts[entry["kind"]] = counts.get(entry["kind"], 0) + 1
    return counts


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Deterministic region -> asset manifest (canary sets).")
    ap.add_argument("--game", required=True,
                    help="game root (contains Data/) or the Data folder")
    ap.add_argument("--esm", default=None, help="master file (default: FalloutNV.esm)")
    ap.add_argument("--region", required=True,
                    help=f"region name: {sorted(CANARY_REGIONS)}")
    ap.add_argument("--vfs", required=True, help="resolved VFS report JSON")
    ap.add_argument("--graph", default=None, help="asset graph JSON (optional)")
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    if args.region not in CANARY_REGIONS:
        ap.error(f"unknown region {args.region!r}; choose from {sorted(CANARY_REGIONS)}")
    esm_path = host_path(args.esm or default_esm(host_path(args.game)))
    esm = esm_mod.EsmFile(esm_path)
    spec = CANARY_REGIONS[args.region]
    cells = cells_for_region(esm, spec)
    if not cells:
        print(f"error: region {args.region!r} matched no cells", file=sys.stderr)
        return 1

    with open(host_path(args.vfs)) as handle:
        vfs = json.load(handle)
    graph = None
    if args.graph:
        with open(host_path(args.graph)) as handle:
            graph = json.load(handle)

    manifest = region_manifest(esm, cells, vfs.get("files", []), graph)
    manifest["region"] = args.region
    manifest["esm"] = os.path.basename(esm_path)

    out = host_path(args.out)
    parent = os.path.dirname(os.path.abspath(out))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=1, sort_keys=True)
    print(json.dumps({"region": args.region, "counts": manifest["counts"],
                      "out": out}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
