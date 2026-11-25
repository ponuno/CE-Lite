#!/usr/bin/env python3
"""Independent acceptance pass over a converted world directory.

This tool intentionally re-reads the published bytes instead of trusting the
converter's own counters:

* ``world.idx`` header, grid range, cell/LOD counts;
* every ``cells/<gx>_<gy>.f3m``: magic, version, bounds, finite vertices,
  index range, per-mesh UV/normal presence;
* every ``cells/<gx>_<gy>.game``: terrain grid, doors, collision shapes,
  dynamics, NPCs, items and containers;
* every door edge: destination scene must exist in the index or in
  ``interiors/``, or be explicitly classified as a boundary/unknown edge;
* ``interiors/*.f3m/.game`` pairs and their own door edges;
* ``items.idx`` entries referenced by item records and containers;
* ``characters.idx`` rows and every C3M file they point at;
* ``journal.json`` fingerprints (size + SHA-256) of every published unit;
* the ``doors-report``/``inventory`` cross-check when those files exist.

Usage::

    py -3.13 tools/assets/validate_world.py --dir build/.../world \
        --out build/.../validation-report.json
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import c3m
import f3m
import game_data
import world_index


class Report:
    def __init__(self):
        self.checks: list[dict] = []
        self.failures = 0
        self.warnings = 0

    def add(self, name: str, ok: bool, detail: str = "",
            severity: str = "error") -> bool:
        if not ok:
            if severity == "error":
                self.failures += 1
            else:
                self.warnings += 1
        self.checks.append({"check": name, "ok": bool(ok),
                            "severity": severity, "detail": detail})
        return ok

    @property
    def status(self) -> str:
        if self.failures:
            return "failed"
        return "passed_with_warnings" if self.warnings else "passed"


def finite(value) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(float(value))


def finite_all(values) -> bool:
    try:
        return all(finite(v) for v in values)
    except TypeError:
        return False


def sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_json(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def check_f3m(report: Report, path: str, label: str,
              textures: set | None = None) -> dict | None:
    try:
        scene = f3m.read_f3m(path)
    except Exception as exc:
        report.add(f"{label}: f3m readable", False, f"{type(exc).__name__}: {exc}")
        return None
    report.add(f"{label}: f3m readable", True)
    meshes = scene["meshes"]
    report.add(f"{label}: has geometry", bool(meshes), f"{len(meshes)} meshes")
    bounds_ok = finite_all(scene["bounds_min"]) and finite_all(
        scene["bounds_max"])
    report.add(f"{label}: finite bounds", bounds_ok,
               f"{scene['bounds_min']}..{scene['bounds_max']}")
    bad_vertices = bad_indices = bad_uv = bad_normals = 0
    triangles = 0
    for mesh in meshes:
        triangles += len(mesh.indices) // 3
        if textures is not None:
            for value in (mesh.texture, mesh.normal_texture):
                if value:
                    textures.add(value.replace("\\", "/"))
        if not all(finite_all(v) for v in mesh.vertices):
            bad_vertices += 1
        if mesh.indices and (min(mesh.indices) < 0 or
                             max(mesh.indices) >= len(mesh.vertices)):
            bad_indices += 1
        if mesh.uvs and not all(finite_all(uv) for uv in mesh.uvs):
            bad_uv += 1
        if mesh.normals and not all(finite_all(n) for n in mesh.normals):
            bad_normals += 1
    report.add(f"{label}: finite vertices", bad_vertices == 0,
               f"{bad_vertices} meshes")
    report.add(f"{label}: indices in range", bad_indices == 0,
               f"{bad_indices} meshes")
    report.add(f"{label}: finite uv", bad_uv == 0, f"{bad_uv} meshes",
               severity="warning")
    report.add(f"{label}: finite normals", bad_normals == 0,
               f"{bad_normals} meshes", severity="warning")
    lo, hi = scene["bounds_min"], scene["bounds_max"]
    inverted = any(float(lo[i]) > float(hi[i]) + 1e-3 for i in range(3))
    report.add(f"{label}: bounds not inverted", not inverted)
    return {"meshes": len(meshes), "triangles": triangles,
            "bounds_min": [float(v) for v in lo],
            "bounds_max": [float(v) for v in hi],
            "sha256": sha256(path), "size": os.path.getsize(path)}


def check_g5m(report: Report, path: str, label: str) -> dict | None:
    try:
        scenes = game_data.read_g5m(path)
    except Exception as exc:
        report.add(f"{label}: g5m readable", False, f"{type(exc).__name__}: {exc}")
        return None
    report.add(f"{label}: g5m readable", True)
    doors = shapes = dynamics = npcs = items = containers = 0
    bad_terrain = bad_shape = 0
    door_rows = []
    for scene in scenes:
        report.add(f"{label}: scene bounds finite",
                   finite_all(scene.spawn) and finite(scene.spawn_yaw),
                   f"spawn {scene.spawn}")
        for cell in scene.cells:
            if any(not finite(v) for v in cell.terrain):
                bad_terrain += 1
            for shape in cell.shapes:
                if (not finite_all(shape.transform) or
                        not finite_all(shape.dims) or
                        not finite_all(shape.vertices)):
                    bad_shape += 1
                elif shape.indices and max(shape.indices) >= (
                        len(shape.vertices) // 3):
                    bad_shape += 1
            doors += len(cell.doors)
            shapes += len(cell.shapes)
            dynamics += len(cell.dynamics)
            npcs += len(cell.npcs)
            items += len(cell.items)
            containers += len(cell.containers)
            for door in cell.doors:
                door_rows.append({
                    "form_id": door.form_id,
                    "dest_scene": door.dest_scene,
                    "dest_cell": door.dest_cell,
                    "dest_pos": list(door.dest_pos),
                    "landing_finite": finite_all(door.dest_pos),
                })
    report.add(f"{label}: terrain finite", bad_terrain == 0,
               f"{bad_terrain} cells")
    report.add(f"{label}: collision finite", bad_shape == 0,
               f"{bad_shape} shapes")
    return {"scenes": len(scenes), "doors": doors, "shapes": shapes,
            "dynamics": dynamics, "npcs": npcs, "items": items,
            "containers": containers, "door_rows": door_rows,
            "sha256": sha256(path), "size": os.path.getsize(path),
            "_scenes": scenes}


def check_index(report: Report, world_dir: str, index) -> dict:
    files = set()
    for cell in index.cells:
        base = os.path.join(world_dir, "cells", f"{cell.gx}_{cell.gy}")
        files.add(base + ".f3m")
        files.add(base + ".game")
    report.add("index: cells have scene+game",
               all(os.path.isfile(p) for p in files),
               f"{len(index.cells)} cells")
    report.add("index: grid range matches cells",
               (len(index.cells) == 0 or
                (min(c.gx for c in index.cells) == index.grid_min[0] and
                 min(c.gy for c in index.cells) == index.grid_min[1] and
                 max(c.gx for c in index.cells) == index.grid_max[0] and
                 max(c.gy for c in index.cells) == index.grid_max[1])),
               f"{index.grid_min}..{index.grid_max}")
    bad_bounds = [c for c in index.cells
                  if not (finite_all(c.bounds_min) and
                          finite_all(c.bounds_max))]
    report.add("index: finite cell bounds", not bad_bounds,
               f"{len(bad_bounds)} bad")
    lod_files = [os.path.join(world_dir, "lod", f"{b.bx}_{b.by}.f3m")
                 for b in index.lod]
    report.add("index: lod files exist",
               all(os.path.isfile(p) for p in lod_files),
               f"{len(lod_files)} blocks")
    return {"cells": len(index.cells), "lod": len(index.lod),
            "grid_min": list(index.grid_min),
            "grid_max": list(index.grid_max),
            "spawn": [float(v) for v in index.spawn],
            "spawn_yaw": float(index.spawn_yaw)}


def check_doors(report: Report, world_dir: str, index, cell_games: dict,
                interior_games: dict) -> dict:
    cell_ids = set()
    for data in cell_games.values():
        for scene in data.get("_scenes", ()):
            cell_ids.add(f"0x{scene.form_id:08X}")
    bad = []
    boundary = []
    interior_edges = 0
    exterior_edges = 0
    total = 0
    for key, data in cell_games.items():
        for row in data["door_rows"]:
            total += 1
            if not row["landing_finite"]:
                bad.append({"source": key, "door": row["form_id"],
                            "reason": "non-finite landing"})
                continue
            if row["dest_scene"] == game_data.DOOR_INTERIOR:
                interior_edges += 1
                dest = os.path.join(world_dir, "interiors",
                                    f"{row['dest_cell']:08X}")
                if not (os.path.isfile(dest + ".f3m") and
                        os.path.isfile(dest + ".game")):
                    bad.append({"source": key, "door": row["form_id"],
                                "reason": f"missing interior 0x{row['dest_cell']:08X}"})
            elif row["dest_scene"] == game_data.DOOR_EXTERIOR:
                exterior_edges += 1
                if f"0x{row['dest_cell']:08X}" not in cell_ids:
                    boundary.append({"source": key, "door": row["form_id"],
                                     "dest_cell": f"0x{row['dest_cell']:08X}"})
            elif row["dest_scene"] == game_data.DOOR_SAME_CELL:
                if f"0x{row['dest_cell']:08X}" not in cell_ids:
                    # Single-cell scenes encode the destination as the scene
                    # index (0), which is not a form ID.
                    if row["dest_cell"] != 0:
                        bad.append({"source": key, "door": row["form_id"],
                                    "reason": f"bad same-cell {row['dest_cell']}"})
            else:
                bad.append({"source": key, "door": row["form_id"],
                            "reason": f"unresolved scene {row['dest_scene']}"})
    for key, data in interior_games.items():
        for row in data["door_rows"]:
            total += 1
            if not row["landing_finite"]:
                bad.append({"source": key, "door": row["form_id"],
                            "reason": "non-finite landing"})
                continue
            if row["dest_scene"] == game_data.DOOR_INTERIOR:
                interior_edges += 1
                dest = os.path.join(world_dir, "interiors",
                                    f"{row['dest_cell']:08X}")
                if not (os.path.isfile(dest + ".f3m") and
                        os.path.isfile(dest + ".game")):
                    bad.append({"source": key, "door": row["form_id"],
                                "reason": f"missing interior 0x{row['dest_cell']:08X}"})
            elif row["dest_scene"] == game_data.DOOR_EXTERIOR:
                exterior_edges += 1
                if f"0x{row['dest_cell']:08X}" not in cell_ids:
                    boundary.append({"source": key, "door": row["form_id"],
                                     "dest_cell": f"0x{row['dest_cell']:08X}"})
    report.add("doors: every in-scope destination exists", not bad,
               f"{len(bad)} broken of {total}")
    report.add("doors: no unresolved teleport scenes",
               all(b["reason"].startswith("missing interior") for b in bad),
               f"{len(bad)} broken", severity="warning")
    return {"total": total, "interior_edges": interior_edges,
            "exterior_edges": exterior_edges,
            "broken": bad, "boundary": boundary}


def check_items(report: Report, world_dir: str, games: list) -> dict:
    path = os.path.join(world_dir, "items.idx")
    if not os.path.isfile(path):
        report.add("items: catalog present", False, "items.idx missing")
        return {"present": False}
    with open(path, "rb") as f:
        head = f.read(8)
    report.add("items: catalog magic",
               head[:4] == b"I5M1", head[:4].decode("ascii", "replace"))
    # ``item_index`` owns the reader; import lazily so this tool still works
    # when only a subset of the converter is installed.
    try:
        import item_index
        entries = item_index.read(path)
    except Exception as exc:
        report.add("items: catalog readable", False, str(exc))
        return {"present": True, "entries": 0}
    known = {entry.base_form_id for entry in entries}
    missing = 0
    used = 0
    for data in games:
        for scene in data.get("_scenes", ()):
            for cell in scene.cells:
                for item in cell.items:
                    used += 1
                    if item.base_form_id not in known:
                        missing += 1
                for container in cell.containers:
                    for base_id, _count in container.items:
                        used += 1
                        if base_id not in known:
                            missing += 1
                for npc in cell.npcs:
                    for base_id, _count in npc.items:
                        used += 1
                        if base_id not in known:
                            missing += 1
    report.add("items: every referenced base in catalog", missing == 0,
               f"{missing} missing of {used} references")
    return {"present": True, "entries": len(entries), "used": used,
            "missing": missing}


def check_characters(report: Report, world_dir: str) -> dict:
    path = os.path.join(world_dir, "characters.idx")
    if not os.path.isfile(path):
        report.add("characters: index present", False, "characters.idx missing",
                   severity="warning")
        return {"present": False}
    try:
        import character_index
        rows = character_index.read(path)
    except Exception as exc:
        report.add("characters: index readable", False, str(exc))
        return {"present": True, "rows": 0}
    invalid = []
    for _base_id, key in rows:
        asset = os.path.join(world_dir, "characters", key + ".c3m")
        if not os.path.isfile(asset):
            invalid.append({"key": key, "reason": "missing file"})
            continue
        result = c3m.validate_c3m_file(asset)
        if result.get("status") != "passed":
            invalid.append({"key": key,
                            "reason": "; ".join(result.get("errors", [])[:3])})
    report.add("characters: every indexed asset validates", not invalid,
               f"{len(invalid)} invalid of {len(rows)}")
    return {"present": True, "rows": len(rows), "invalid": invalid}


def check_journal(report: Report, world_dir: str) -> dict:
    path = os.path.join(world_dir, "journal.json")
    data = read_json(path)
    if not data:
        report.add("journal: present", False, "journal.json missing",
                   severity="warning")
        return {"present": False}
    bad = []
    checked = 0
    for unit, entry in data.get("units", {}).items():
        if entry.get("state") == "skipped":
            # A skipped unit deliberately produced no file (an empty horizon
            # cell: the LOD carpet covers it).  It is complete, not broken.
            continue
        if entry.get("state") != "validated":
            bad.append({"unit": unit, "reason": entry.get("state")})
            continue
        for name, fingerprint in (entry.get("files") or {}).items():
            for base in ("cells", "interiors", "lod", "characters"):
                candidate = os.path.join(world_dir, base, name)
                if os.path.isfile(candidate):
                    break
            else:
                bad.append({"unit": unit, "reason": f"{name} not found"})
                continue
            checked += 1
            if (os.path.getsize(candidate) != fingerprint.get("size")
                    or sha256(candidate) != fingerprint.get("sha256")):
                bad.append({"unit": unit,
                            "reason": f"{name} fingerprint mismatch"})
    report.add("journal: validated units match published bytes", not bad,
               f"{len(bad)} of {checked} files")
    return {"present": True, "units": len(data.get("units", {})),
            "files_checked": checked, "bad": bad}


def check_coverage(report: Report, world_dir: str, world_root: str) -> dict:
    data = None
    for root in (world_dir, world_root):
        path = os.path.join(root, "coverage-report.json")
        data = read_json(path)
        if data:
            break
    if not data:
        report.add("coverage: report present", False, "coverage-report.json",
                   severity="warning")
        return {"present": False}
    unexpected = data.get("unexpected_skips", [])
    report.add("coverage: no budget/signature ref skips", not unexpected,
               f"{len(unexpected)} cells")
    totals = data.get("totals", {})
    report.add("coverage: full detail layer", bool(data.get("full_detail")),
               json.dumps(data.get("budget_knobs", {})))
    return {"present": True, "full_detail": data.get("full_detail"),
            "unexpected_skips": len(unexpected),
            "totals": totals,
            "unindexed_base_ids": data.get("unindexed_base_ids", [])}


def check_inventory(report: Report, world_dir: str, world_root: str) -> dict:
    """Cross-check the pre-conversion inventory against the published tree."""
    data = read_json(os.path.join(world_root, "inventory.json"))
    if not data:
        report.add("inventory: present", False, "inventory.json",
                   severity="warning")
        return {"present": False}
    inventory_cells = data.get("cells", [])
    missing = []
    for cell in inventory_cells:
        base = os.path.join(world_dir, "cells",
                            f"{cell['gx']}_{cell['gy']}")
        for suffix in (".f3m", ".game"):
            if not os.path.isfile(base + suffix):
                missing.append(os.path.basename(base) + suffix)
    report.add("inventory: every inventoried cell has output", not missing,
               f"{len(missing)} missing of {len(inventory_cells)}")
    interiors = data.get("interiors", [])
    missing_interiors = []
    for interior in interiors:
        form_id = interior["form_id"].replace("0x", "").upper()
        base = os.path.join(world_dir, "interiors", form_id)
        if not (os.path.isfile(base + ".f3m") and
                os.path.isfile(base + ".game")):
            missing_interiors.append(interior.get("edid") or form_id)
    report.add("inventory: every reachable interior built",
               not missing_interiors,
               f"{len(missing_interiors)} missing of {len(interiors)}")
    graph = data.get("door_graph", {})
    unresolved = len(graph.get("unresolved", []))
    report.add("inventory: no unresolved door targets", unresolved == 0,
               f"{unresolved} unresolved")
    return {"present": True, "cells": len(inventory_cells),
            "interiors": len(interiors),
            "door_edges": len(graph.get("edges", [])),
            "boundary": len(graph.get("boundary", [])),
            "unresolved": unresolved,
            "missing_cells": missing,
            "missing_interiors": missing_interiors}


def check_textures(report: Report, world_dir: str,
                   referenced: set) -> dict:
    missing = []
    for rel in sorted(referenced):
        path = os.path.join(world_dir, *rel.split("/"))
        if not os.path.isfile(path):
            missing.append(rel)
    report.add("textures: every referenced t3x exists", not missing,
               f"{len(missing)} missing of {len(referenced)}")
    on_disk = 0
    tex_root = os.path.join(world_dir, "textures")
    for root, _dirs, names in os.walk(tex_root):
        on_disk += sum(1 for name in names if name.endswith(".t3x"))
    pak = os.path.join(world_dir, "textures.pak")
    pak_entries = None
    if os.path.isfile(pak):
        with open(pak, "rb") as f:
            blob = f.read()
        if blob[:4] == b"TXP1":
            pak_entries = struct.unpack_from("<I", blob, 4)[0]
            report.add("textures: pak entry count matches disk",
                       pak_entries == on_disk,
                       f"{pak_entries} in pak, {on_disk} on disk")
    else:
        report.add("textures: pak present (optional)", False,
                   "textures.pak not built", severity="warning")
    return {"referenced": len(referenced), "on_disk": on_disk,
            "missing": missing, "pak_entries": pak_entries}


def check_landings(report: Report, interior_scenes: dict,
                   interior_games: dict) -> dict:
    """Interior spawn/landing must be inside the interior it belongs to.

    The G5M scene stores the XTEL landing that the exterior door teleports to.
    A landing outside the interior's own F3M bounds means the converter paired
    a door with the wrong cell (the old XY-grid heuristic did exactly that).
    """
    checked = 0
    outside = []
    for stem, scene in interior_scenes.items():
        game = interior_games.get(stem)
        if not game:
            continue
        lo = scene["bounds_min"]
        hi = scene["bounds_max"]
        margin = 512.0
        for gscene in game.get("_scenes", ()):
            checked += 1
            p = gscene.spawn
            if not (lo[0] - margin <= p[0] <= hi[0] + margin and
                    lo[1] - margin <= p[1] <= hi[1] + margin and
                    lo[2] - margin <= p[2] <= hi[2] + margin):
                outside.append({"interior": stem,
                                "spawn": [float(v) for v in p],
                                "bounds": [lo, hi]})
    report.add("interiors: landing inside its own cell bounds", not outside,
               f"{len(outside)} outside of {checked}")
    return {"checked": checked, "outside": outside}


def check_resident_budget(report: Report, world_dir: str, index,
                          cell_scenes: dict) -> dict:
    """Estimate the worst plus-shaped resident window against the linear heap.

    The runtime keeps one centre cell plus its four neighbours in full detail
    (``WORLD_NEAR_RADIUS 1``).  Each resident cell is the F3M file plus its
    G5M sidecar held in memory, so the sum is the real streaming constraint.
    The 3DS build has a 20 MiB linear heap; this is a warning threshold, not a
    hard assertion, because textures live in the separate VRAM pool.
    """
    sizes = {}
    for cell in index.cells:
        key = f"{cell.gx}_{cell.gy}"
        total = 0
        for suffix in (".f3m", ".game"):
            path = os.path.join(world_dir, "cells", key + suffix)
            if os.path.isfile(path):
                total += os.path.getsize(path)
        sizes[(cell.gx, cell.gy)] = total
    worst = (0, None)
    for (gx, gy), size in sizes.items():
        window = size
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            window += sizes.get((gx + dx, gy + dy), 0)
        if window > worst[0]:
            worst = (window, (gx, gy))
    mib = worst[0] / (1024 * 1024)
    report.add("runtime: worst 5-cell resident window <= 20 MiB", mib <= 20.0,
               f"{mib:.1f} MiB around {worst[1]}", severity="warning")
    largest = max(sizes.values()) / (1024 * 1024) if sizes else 0.0
    return {"worst_window_mib": round(mib, 2), "window_centre": worst[1],
            "largest_cell_mib": round(largest, 2),
            "linear_heap_mib": 20}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dir", required=True, help="converted world directory")
    ap.add_argument("--root", default=None,
                    help="audit root that holds coverage/doors reports "
                         "(default: parent of --dir)")
    ap.add_argument("--out", default=None, help="validation-report.json path")
    ap.add_argument("--quick", action="store_true",
                    help="skip per-file hashing (structure only)")
    args = ap.parse_args(argv)

    world_dir = os.path.abspath(args.dir)
    world_root = os.path.abspath(args.root or os.path.dirname(world_dir))
    report = Report()
    result: dict = {"world_dir": world_dir}

    index_path = os.path.join(world_dir, "world.idx")
    try:
        index = world_index.read_world_index(index_path)
        report.add("index: readable", True)
    except Exception as exc:
        report.add("index: readable", False, f"{type(exc).__name__}: {exc}")
        result["status"] = "failed"
        result["checks"] = report.checks
        _write(args.out, result)
        return 1
    result["index"] = check_index(report, world_dir, index)

    cell_games = {}
    cell_scenes = {}
    textures: set = set()
    total_triangles = 0
    for number, cell in enumerate(index.cells, 1):
        key = f"{cell.gx}_{cell.gy}"
        base = os.path.join(world_dir, "cells", key)
        scene = check_f3m(report, base + ".f3m", f"cell {key}", textures)
        game = check_g5m(report, base + ".game", f"cell {key}")
        if scene:
            cell_scenes[key] = scene
            total_triangles += scene["triangles"]
            report.add(f"cell {key}: bounds match index",
                       all(abs(scene["bounds_min"][i] - cell.bounds_min[i]) < 1e-2
                           and abs(scene["bounds_max"][i] - cell.bounds_max[i]) < 1e-2
                           for i in range(3)))
        if game:
            cell_games[key] = game
        for variant, suffix in (("lod", ".lod.f3m"), ("far", ".far.f3m")):
            path = base + suffix
            if os.path.isfile(path):
                info = check_f3m(report, path, f"cell {key} {variant}", textures)
                if info:
                    report.add(f"cell {key}: {variant} has geometry",
                               info["meshes"] > 0)
            else:
                report.add(f"cell {key}: {variant} present", False,
                           f"missing: {path}", severity="warning")

    interior_games = {}
    interior_scenes = {}
    inter_dir = os.path.join(world_dir, "interiors")
    interior_ids = sorted(os.listdir(inter_dir)) if os.path.isdir(inter_dir) else []
    for name in interior_ids:
        if not name.endswith(".f3m"):
            continue
        stem = name[:-4]
        scene = check_f3m(report, os.path.join(inter_dir, name),
                          f"interior {stem}", textures)
        game = check_g5m(report, os.path.join(inter_dir, stem + ".game"),
                         f"interior {stem}")
        if scene:
            interior_scenes[stem] = scene
            total_triangles += scene["triangles"]
        if game:
            interior_games[stem] = game
        report.add(f"interior {stem}: scene+game pair",
                   os.path.isfile(os.path.join(inter_dir, stem + ".game")))

    result["doors"] = check_doors(report, world_dir, index, cell_games,
                                  interior_games)
    result["landings"] = check_landings(report, interior_scenes,
                                        interior_games)
    totals = collections.Counter()
    for data in list(cell_games.values()) + list(interior_games.values()):
        for key in ("doors", "shapes", "dynamics", "npcs", "items",
                    "containers"):
            totals[key] += int(data.get(key, 0))
    result["content"] = dict(totals)
    result["textures"] = check_textures(report, world_dir, textures)
    result["items"] = check_items(report, world_dir,
                                  list(cell_games.values()) +
                                  list(interior_games.values()))
    result["characters"] = check_characters(report, world_dir)
    if not args.quick:
        result["journal"] = check_journal(report, world_dir)
    result["coverage"] = check_coverage(report, world_dir, world_root)
    result["inventory"] = check_inventory(report, world_dir, world_root)
    result["cells"] = len(cell_scenes)
    result["interiors"] = len(interior_scenes)
    result["triangles"] = total_triangles
    result["resident_budget"] = check_resident_budget(
        report, world_dir, index, cell_scenes)
    result["status"] = report.status
    result["summary"] = {"checks": len(report.checks),
                         "failures": report.failures,
                         "warnings": report.warnings}
    result["checks"] = report.checks
    _write(args.out, result)

    print(f"status: {result['status']} "
          f"({len(report.checks)} checks, {report.failures} failed, "
          f"{report.warnings} warnings)")
    if result["status"] == "failed":
        for check in report.checks:
            if not check["ok"] and check["severity"] == "error":
                print(f"  FAIL {check['check']}: {check['detail']}")
        return 1
    return 0


def _write(path: str | None, data: dict) -> None:
    if not path:
        return
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
    os.replace(tmp, path)


if __name__ == "__main__":
    raise SystemExit(main())
