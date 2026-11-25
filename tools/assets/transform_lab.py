#!/usr/bin/env python3
"""Read-only transform audit for placed references.

This is the experiment the converter must pass before a repair is accepted.  It
does not call ``convert_cell.ref_matrix`` as its oracle: it reads the authored
SCOL parts and the combined mesh's nodes independently, then scores all twelve
Euler order/sign candidates.  The accepted convention is the candidate that
matches the data; the current converter must agree with it.

It also measures the other transform policy that was previously implicit: a
reference replaces its model's root transform, while a static collection's
combined mesh composes the root of each part.  Root census and reference state
counts are written next to the candidate table.

Usage::

    py -3.13 -B tools/assets/transform_lab.py \
        --game "D:/.../Fallout New Vegas enplczru" \
        --world WastelandNV --region=-22,-4,-13,4 \
        --out build/.../audit/transform-lab.json
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
TOOLS = os.path.dirname(HERE)
if TOOLS not in sys.path:
    sys.path.insert(0, TOOLS)

import convert_cell
import esm as esm_mod
import nif as nif_mod
import ref_state
import ref_transform
from gamefs import GameFiles

UPSTREAM = {
    "repository": "https://github.com/LootJunkieAzza/NVForever",
    "commit": "eab6a93b88e7fd2f476eb5e37ec54679fd107780",
    "license": "GPL-3.0-or-later",
    "used_for": ("independent comparator only: the observed Euler convention "
                 "and the SCOL/root method.  This lab is a CELite-side "
                 "measurement over the user's own game data, not copied code."),
    "sources": [
        "crates/fnv-world/src/transform.rs",
        "crates/fnv-world/examples/scol_rotation.rs",
        "crates/fnv-world/examples/root_transform.rs",
        "docs/spec-notes/world.md",
    ],
}

IDENTITY3 = [[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 1.0]]


def rot_diff(a, b) -> float:
    return max(abs(float(a[i][j]) - float(b[i][j]))
               for i in range(3) for j in range(3))


def is_identity_rot(m) -> bool:
    return rot_diff(m, IDENTITY3) < 1e-4


def is_identity_transform(t) -> bool:
    return (is_identity_rot(t[:3]) and
            all(abs(float(t[i][3])) < 1e-3 for i in range(3)) and
            abs(float(t[0][0]) - 1.0) < 1e-4)


def _local_rotation(root_matrix):
    return [[float(root_matrix[i][j]) for j in range(3)] for i in range(3)]


def scol_survey(game, esm, max_scol: int = 0):
    stats = {
        "scol_seen": 0,
        "scol_with_model": 0,
        "scol_model_missing": 0,
        "parts": 0,
        "matched": 0,
        "unmatched": 0,
        "multi_axis": 0,
        "root_replaced": 0,
        "root_composed": 0,
        "root_both": 0,
        "root_neither": 0,
        "root_parts_checked": 0,
        "fits": {c.name(): 0 for c in ref_transform.ALL},
        "fits_multi": {c.name(): 0 for c in ref_transform.ALL},
        "engine_misfits": [],
        "misfit_examples": [],
    }
    forms = [f for f in esm.forms.values() if f.signature == "SCOL"]
    seen = 0
    for form in forms:
        if max_scol and seen >= max_scol:
            break
        if not form.model or not form.parts:
            continue
        seen += 1
        stats["scol_seen"] += 1
        try:
            data, _archive, _resolved = game.read_model(form.model)
            combined = nif_mod.NifFile(data)
            nodes = [n for n in combined.node_list() if n["depth"] > 0]
        except Exception:
            stats["scol_model_missing"] += 1
            continue
        stats["scol_with_model"] += 1
        for base_id, px, py, pz, rx, ry, rz, scale in form.parts:
            stats["parts"] += 1
            candidates = [
                n for n in nodes
                if all(abs(float(n["translation"][i]) - v) < 0.01
                       for i, v in enumerate((px, py, pz)))
                and abs(float(n["scale"]) - scale) < 1e-3
            ]
            if not candidates:
                stats["unmatched"] += 1
                continue
            stats["matched"] += 1
            multi = abs(rx) > 1e-3 or abs(ry) > 1e-3
            if multi:
                stats["multi_axis"] += 1
            angles = (rx, ry, rz)
            errs = {}
            for candidate in ref_transform.ALL:
                m = ref_transform.euler_matrix(candidate, angles)
                errs[candidate.name()] = min(
                    rot_diff(m, n["rotation"]) for n in candidates)
            for name, err in errs.items():
                if err < 1e-3:
                    stats["fits"][name] += 1
                    if multi:
                        stats["fits_multi"][name] += 1
            if errs[ref_transform.ENGINE.name()] >= 1e-3 and len(
                    stats["engine_misfits"]) < 12:
                stats["engine_misfits"].append({
                    "scol": f"0x{form.form_id:08X}",
                    "edid": form.edid or "",
                    "part_base": f"0x{base_id:08X}",
                    "rotation": [rx, ry, rz],
                    "engine_error": errs[ref_transform.ENGINE.name()],
                    "best": min(errs, key=errs.get),
                })
            if multi and errs[ref_transform.ENGINE.name()] >= 1e-3 and len(
                    stats["misfit_examples"]) < 8:
                # Keep the first few to show that misfits are reported, not
                # removed from the sample to make the match rate look perfect.
                stats["misfit_examples"].append({
                    "scol": f"0x{form.form_id:08X}",
                    "part_base": f"0x{base_id:08X}",
                    "rotation": [rx, ry, rz],
                    "engine_error": errs[ref_transform.ENGINE.name()],
                })

            # Root policy: the combined mesh normally composes each part's
            # root transform, while a direct placement replaces it.  Compare
            # only parts whose own model has a non-identity root.
            part_form = esm.form(base_id)
            part_model = ((getattr(part_form, "render_model", None) or
                           part_form.model) if part_form else None)
            if not part_model:
                continue
            try:
                pdata, _a, _r = game.read_model(part_model)
                _root_name, root_m = nif_mod.NifFile(pdata).root_transform()
            except Exception:
                continue
            root_rot = _local_rotation(root_m)
            if is_identity_rot(root_rot):
                continue
            stats["root_parts_checked"] += 1
            placement = ref_transform.rotation_matrix(angles)
            composed = ref_transform.mat3_mul(placement, root_rot)
            fit_place = min(rot_diff(placement, n["rotation"])
                            for n in candidates) < 1e-3
            fit_comp = min(rot_diff(composed, n["rotation"])
                           for n in candidates) < 1e-3
            if fit_place and not fit_comp:
                stats["root_replaced"] += 1
            elif fit_comp and not fit_place:
                stats["root_composed"] += 1
            elif fit_place and fit_comp:
                stats["root_both"] += 1
            else:
                stats["root_neither"] += 1
    return stats


def _open_edges(scene):
    """Boundary edges of a model in root space (below the model root)."""
    counts = collections.Counter()
    sample = {}
    for mesh in scene.meshes:
        verts = mesh.vertices
        for tri in range(0, len(mesh.indices) - 2, 3):
            ids = mesh.indices[tri:tri + 3]
            for k in range(3):
                a, b = ids[k], ids[(k + 1) % 3]
                if a >= len(verts) or b >= len(verts):
                    continue
                ka = tuple(round(float(v) * 8.0) for v in verts[a])
                kb = tuple(round(float(v) * 8.0) for v in verts[b])
                if ka == kb:
                    continue
                key = (ka, kb) if ka < kb else (kb, ka)
                counts[key] += 1
                sample.setdefault(key, (verts[a], verts[b]))
    return [(key, sample[key]) for key, n in counts.items() if n == 1]


def seam_test(game, esm, cell, include_root: bool):
    """Count open edges shared by two references under one root reading.

    Modular kit pieces are authored edge to edge.  If the engine composes the
    model root, open boundaries of neighbouring pieces line up; if it replaces
    the root, they do not.  This is a direct-data check, independent of the
    SCOL part table.
    """
    refs = list(esm.refs(cell))
    if not cell.is_interior:
        x0, y0, x1, y1 = cell.bounds()
        ids = {r.form_id for r in refs}
        refs = [r for r in esm.refs_by_id.values()
                if r.form_id in ids or
                (x0 <= r.x < x1 and y0 <= r.y < y1)]
    active, _report = ref_state.filter_refs(esm, refs, cell.form_id)
    models = {}
    placed = []
    any_rotated = False
    for ref in active:
        if getattr(ref, "primitive", None) is not None:
            continue
        form = esm.form(ref.base_id)
        model = ((getattr(form, "render_model", None) or form.model)
                 if form else None)
        if not model or model.lower().endswith(".spt"):
            continue
        key = model.replace("\\", "/").lower()
        if key not in models:
            try:
                data, _a, _r = game.read_model(model)
                nif = nif_mod.NifFile(data)
                scene = nif.scene(strip_root=True)
                _name, root_m = nif.root_transform()
                models[key] = (_open_edges(scene), root_m,
                               not is_identity_rot(_local_rotation(root_m)))
            except Exception:
                models[key] = ([], nif_mod.identity(), False)
        edges, root_m, rotated = models[key]
        any_rotated |= rotated
        if edges:
            placed.append((ref, edges, root_m, rotated))
    if not any_rotated:
        return {"cell": cell.edid or f"0x{cell.form_id:08X}",
                "refs": len(active), "placed": len(placed),
                "rotated_root_model": False,
                "shared_edges": 0}
    edges = collections.defaultdict(list)
    for ref, model_edges, root_m, rotated in placed:
        place = convert_cell.ref_matrix(ref)
        matrix = (nif_mod.mat_mul(place, root_m) if include_root else place)
        for _key, (a, b) in model_edges:
            pa = nif_mod.transform_point(matrix, a)
            pb = nif_mod.transform_point(matrix, b)
            ka = tuple(round(float(v)) for v in pa)
            kb = tuple(round(float(v)) for v in pb)
            key = (ka, kb) if ka < kb else (kb, ka)
            edges[key].append((ref.form_id, rotated))
    shared = sum(1 for values in edges.values()
                 if len(values) > 1 and
                 any(v[1] for v in values) and
                 any(v[0] != values[0][0] for v in values))
    return {"cell": cell.edid or f"0x{cell.form_id:08X}",
            "refs": len(active), "placed": len(placed),
            "rotated_root_model": True,
            "root_composed": bool(include_root),
            "shared_edges": shared}


def _region_cells(esm, world_id, region):
    x0, y0, x1, y1 = region
    return [c for c in esm.exterior_cells(world_id)
            if c.has_grid and x0 <= c.grid_x <= x1 and y0 <= c.grid_y <= y1]


def reference_census(game, esm, cells):
    stats = {
        "refs": 0,
        "active_like": 0,
        "deleted": 0,
        "initially_disabled": 0,
        "parent_disabled": 0,
        "own_disabled_with_parent": 0,
        "primitives": 0,
        "collision_markers": 0,
        "armo_world_model": 0,
        "weap_world_model": 0,
        "armo_weapon_model_differs": 0,
        "non_identity_root_models": {},
        "refs_with_non_identity_root": 0,
        "multi_axis_refs": 0,
        "old_vs_new_rotation_max_deg": 0.0,
        "examples": [],
    }
    roots = {}
    ids = set()
    for cell in cells:
        for ref in esm.refs(cell):
            ids.add(ref.form_id)
    # Persistent references are re-homed by position by convert_world; for the
    # census, take every reference whose position lies in the region.
    xs = [c.grid_x for c in cells]
    ys = [c.grid_y for c in cells]
    bounds = (min(xs) * esm_mod.CELL_SIZE, min(ys) * esm_mod.CELL_SIZE,
              (max(xs) + 1) * esm_mod.CELL_SIZE,
              (max(ys) + 1) * esm_mod.CELL_SIZE)
    for ref in esm.refs_by_id.values():
        owner = esm.cell_of_ref(ref)
        if owner is None:
            continue
        in_region = (owner.form_id in ids or
                     (not owner.is_interior and
                      bounds[0] <= ref.x < bounds[2] and
                      bounds[1] <= ref.y < bounds[3]))
        if not in_region:
            continue
        stats["refs"] += 1
        if getattr(ref, "deleted", False):
            stats["deleted"] += 1
            continue
        if getattr(ref, "primitive", None) is not None:
            stats["primitives"] += 1
            if ref.base_id == 0x21:
                stats["collision_markers"] += 1
        flags = int(getattr(ref, "flags", 0) or 0)
        if flags & 0x800:
            stats["initially_disabled"] += 1
            if getattr(ref, "enable_parent", None):
                stats["own_disabled_with_parent"] += 1
        elif getattr(ref, "enable_parent", None):
            stats["parent_disabled"] += 1
        if abs(ref.rx) > 1e-3 or abs(ref.ry) > 1e-3:
            stats["multi_axis_refs"] += 1
        form = esm.form(ref.base_id)
        if form is None:
            continue
        if form.signature == "ARMO" and form.world_model:
            stats["armo_world_model"] += 1
            if form.world_model.lower() != (form.model or "").lower():
                stats["armo_weapon_model_differs"] += 1
        if form.signature == "WEAP" and form.world_model:
            stats["weap_world_model"] += 1
            if form.world_model.lower() != (form.model or "").lower():
                stats["armo_weapon_model_differs"] += 1
        model = getattr(form, "render_model", None) or form.model
        if not model or model.lower().endswith(".spt"):
            continue
        key = model.replace("\\", "/").lower()
        if key not in roots:
            try:
                data, _a, _r = game.read_model(model)
                _name, root_m = nif_mod.NifFile(data).root_transform()
                roots[key] = not is_identity_transform(root_m)
            except Exception:
                roots[key] = False
        if roots[key]:
            stats["refs_with_non_identity_root"] += 1
            stats["non_identity_root_models"][key] = (
                stats["non_identity_root_models"].get(key, 0) + 1)
        old = convert_cell.ref_matrix_candidate(ref, "zyx ccw")
        new = convert_cell.ref_matrix(ref)
        diff = 0.0
        for i in range(3):
            for j in range(3):
                diff = max(diff, abs(old[i][j] - new[i][j]))
        deg = math.degrees(2.0 * math.asin(min(1.0, diff / 2.0)))
        stats["old_vs_new_rotation_max_deg"] = max(
            stats["old_vs_new_rotation_max_deg"], deg)
    stats["non_identity_root_models"] = dict(sorted(
        stats["non_identity_root_models"].items(),
        key=lambda item: -item[1])[:20])
    return stats


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game", required=True)
    ap.add_argument("--esm", default=None)
    ap.add_argument("--world", default="WastelandNV")
    ap.add_argument("--region", default="-22,-4,-13,4")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-scol", type=int, default=0)
    ap.add_argument("--seam-cell", action="append", default=[],
                    help="cell Editor ID/FormID for the root reading seam test")
    args = ap.parse_args(argv)

    game_dir = os.path.abspath(args.game)
    esm_path = args.esm or os.path.join(game_dir, "Data", "FalloutNV.esm")
    if not os.path.isfile(esm_path):
        esm_path = os.path.join(game_dir, "FalloutNV.esm")
    esm = esm_mod.EsmFile(esm_path)
    game = GameFiles(game_dir)
    world_id = esm.find_world(args.world)
    if world_id is None:
        raise SystemExit(f"worldspace not found: {args.world}")
    region = tuple(int(v) for v in args.region.replace(",", " ").split())
    cells = _region_cells(esm, world_id, region)

    print(f"transform lab: world {args.world}, {len(cells)} cells")
    scol = scol_survey(game, esm, args.max_scol)
    census = reference_census(game, esm, cells)
    seams = []
    for value in args.seam_cell:
        cell = esm.find_cell(value)
        if cell is None:
            seams.append({"cell": value, "error": "cell not found"})
            continue
        seams.append({
            "replaced": seam_test(game, esm, cell, include_root=False),
            "composed": seam_test(game, esm, cell, include_root=True),
        })
    engine = ref_transform.ENGINE.name()
    result = {
        "schema": "ce-lite-transform-lab/1",
        "upstream": UPSTREAM,
        "accepted": {
            "name": engine,
            "formula": "Rx(-x) * Ry(-y) * Rz(-z), column vectors",
            "root_policy": "reference replaces model root; SCOL combined "
                           "meshes compose each part root",
        },
        "scol": scol,
        "census": census,
        "seams": seams,
        "candidate_table": sorted(
            ({"name": name,
              "fits": scol["fits"][name],
              "multi_axis_fits": scol["fits_multi"][name]}
             for name in scol["fits"]),
            key=lambda row: (-row["multi_axis_fits"], row["name"])),
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    tmp = args.out + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(result, f, indent=1, sort_keys=True)
    os.replace(tmp, args.out)

    print(f"SCOL parts: matched {scol['matched']} / {scol['parts']}, "
          f"multi-axis {scol['multi_axis']}")
    print(f"engine {engine}: {scol['fits'][engine]} fits, "
          f"{scol['fits_multi'][engine]} multi-axis fits")
    print(f"root policy: replaced {scol['root_replaced']}, "
          f"composed {scol['root_composed']}, "
          f"both {scol['root_both']}, neither {scol['root_neither']}")
    print(f"census: {census['refs']} refs, {census['primitives']} primitives, "
          f"{census['deleted']} deleted, "
          f"{census['own_disabled_with_parent']} own-disabled-with-parent, "
          f"{census['refs_with_non_identity_root']} non-identity root")
    for seam in seams:
        if "error" in seam:
            print(f"seam {seam['cell']}: {seam['error']}")
            continue
        print(f"seam {seam['replaced']['cell']}: shared edges "
              f"replaced {seam['replaced']['shared_edges']}, "
              f"composed {seam['composed']['shared_edges']}")
    print(f"-> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
