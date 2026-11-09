#!/usr/bin/env python3
"""Build a contiguous exterior area (a radius around a point) into one scene.

The tool selects exterior cells from ``WRLD`` groups, runs ``convert_cell.py``
for each cell with the same world-space centre/radius filter, merges the
resulting per-cell F3M1 scenes and writes one ``area.f3m`` plus a shared
``textures/`` tree.  Terrain, LOD and water are not converted yet; the result
contains the static objects placed in the selected cells.

Example::

    python tools/assets/convert_area.py \
        --game "D:/.../Fallout New Vegas enplczru" \
        --cell Goodsprings --radius 3000 --out D:/fnv-area \
        --max-texture 128 --max-normal 32
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import convert_cell
import esm as esm_mod
import f3m


def host_path(value: str) -> str:
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


def safe_name(value: str) -> str:
    out = "".join(c if c.isalnum() or c in "._-" else "_" for c in value)
    return out or "cell"


def parse_point(value: str) -> tuple[float, float]:
    parts = [p for p in value.replace(",", " ").split() if p]
    if len(parts) < 2:
        raise ValueError("--center must be x,y")
    return float(parts[0]), float(parts[1])


def area_camera(bounds_min, bounds_max, radius: float):
    """Look down at the area from the south instead of eye-level.

    The interior auto camera looks horizontally from the centre; for an
    exterior chunk that puts the ground and most objects below the frustum.
    """
    cx = (bounds_min[0] + bounds_max[0]) * 0.5
    cy = (bounds_min[1] + bounds_max[1]) * 0.5
    cz = (bounds_min[2] + bounds_max[2]) * 0.5
    span = max(bounds_max[0] - bounds_min[0],
               bounds_max[1] - bounds_min[1])
    distance = max(radius * 1.2, span * 0.6, 1200.0)
    eye = [cx, cy - distance, cz + distance * 0.62]
    return eye, 90.0, -30.0


def infer_world(esm: esm_mod.EsmFile, x: float, y: float) -> int | None:
    best = None
    for cell in esm.exterior_cells():
        if not cell.has_grid:
            continue
        cx, cy = cell.center()
        d = (cx - x) ** 2 + (cy - y) ** 2
        if best is None or d < best[0]:
            best = (d, cell.world_id)
    return best[1] if best else None


GRID = 33


def _terrain_normals(mesh):
    """Recompute terrain normals after an edge-height blend."""
    verts = mesh.vertices
    step = (verts[1][0] - verts[0][0]) if len(verts) > 1 else 128.0
    normals = []
    for iy in range(GRID):
        for ix in range(GRID):
            x0, x1 = max(ix - 1, 0), min(ix + 1, GRID - 1)
            y0, y1 = max(iy - 1, 0), min(iy + 1, GRID - 1)
            dx = (x1 - x0) * step
            dy = (y1 - y0) * step
            nx = -((verts[iy * GRID + x1][2] - verts[iy * GRID + x0][2]) / dx
                   if dx else 0.0)
            ny = -((verts[y1 * GRID + ix][2] - verts[y0 * GRID + ix][2]) / dy
                   if dy else 0.0)
            normals.append(f3m._normalize((nx, ny, 1.0)))
    mesh.normals = normals


def blend_terrain_edges(converted):
    """Average shared terrain edge heights so adjacent cells meet.

    The per-cell VHGT grids are not guaranteed to match exactly at their
    boundary; without this the multi-cell area has visible vertical gaps.
    Only the 33x33 grid vertices are changed, then normals are recomputed.
    """
    terrain = {}
    for item in converted:
        cell = item["cell"]
        if not cell.has_grid:
            continue
        for mesh in item["scene"]["meshes"]:
            if mesh.terrain:
                terrain[(cell.grid_x, cell.grid_y)] = mesh
    if len(terrain) < 2:
        return

    updates = {}

    def add(mesh, index, z):
        key = (id(mesh), index)
        acc = updates.setdefault(key, [0.0, 0])
        acc[0] += z
        acc[1] += 1

    for (gx, gy), a in terrain.items():
        east = terrain.get((gx + 1, gy))
        if east is not None:
            for iy in range(GRID):
                ia = iy * GRID + (GRID - 1)
                ib = iy * GRID
                z = (a.vertices[ia][2] + east.vertices[ib][2]) * 0.5
                add(a, ia, z)
                add(east, ib, z)
        north = terrain.get((gx, gy + 1))
        if north is not None:
            for ix in range(GRID):
                ia = (GRID - 1) * GRID + ix
                ib = ix
                z = (a.vertices[ia][2] + north.vertices[ib][2]) * 0.5
                add(a, ia, z)
                add(north, ib, z)

    for (mesh_id, index), (total, count) in updates.items():
        mesh = next(m for m in terrain.values() if id(m) == mesh_id)
        x, y, _z = mesh.vertices[index]
        mesh.vertices[index] = (x, y, total / count)
    for mesh in terrain.values():
        _terrain_normals(mesh)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Convert an exterior Fallout NV area into one F3M1 scene.")
    ap.add_argument("--game", required=True,
                    help="game root (contains Data/) or the Data folder")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--esm", default=None,
                    help="master file (default: <game>/Data/FalloutNV.esm)")
    ap.add_argument("--cell", default=None,
                    help="centre exterior cell EDID/FormID (defines the world)")
    ap.add_argument("--center", default=None,
                    help="centre x,y in world units (overrides the cell centre)")
    ap.add_argument("--world", default=None,
                    help="worldspace EDID/FormID (default: inferred/closest)")
    ap.add_argument("--radius", type=float, default=4096.0,
                    help="area radius in world units (default: one cell)")
    ap.add_argument("--max-cells", type=int, default=25,
                    help="at most this many exterior cells (default 25)")
    ap.add_argument("--max-texture", type=int, default=128)
    ap.add_argument("--max-normal", type=int, default=32)
    ap.add_argument("--max-refs", type=int, default=0,
                    help="per-cell reference cap (0 = all)")
    ap.add_argument("--skip-transparent", action="store_true")
    ap.add_argument("--skip-unlit", action="store_true")
    ap.add_argument("--no-normal-maps", action="store_true")
    ap.add_argument("--no-land", action="store_true",
                    help="do not add the LAND terrain heightmap")
    ap.add_argument("--land-uv", type=float, default=16.0,
                    help="terrain texture repeats per cell (default 16)")
    ap.add_argument("--no-textures", action="store_true")
    ap.add_argument("--no-flip-v", action="store_true")
    ap.add_argument("--camera", default="auto",
                    help="'auto' or x,y,z,yaw,pitch for the merged scene")
    ap.add_argument("--keep-temp", action="store_true",
                    help="keep per-cell cell.f3m/cell.json in <out>/_build")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    game = host_path(args.game)
    out = host_path(args.out)
    esm_path = host_path(args.esm) if args.esm else os.path.join(
        game, "Data", "FalloutNV.esm")
    if not os.path.isfile(esm_path):
        ap.error(f"ESM not found: {esm_path}")

    esm = esm_mod.EsmFile(esm_path)
    if args.cell:
        cell = esm.find_cell(args.cell)
        if cell is None:
            ap.error(f"cell {args.cell!r} not found")
        if not cell.has_grid:
            ap.error(f"cell {args.cell!r} is not an exterior cell")
        world_id = cell.world_id
        cx, cy = cell.center()
    else:
        world_id = None
        cx = cy = 0.0
    if args.center:
        cx, cy = parse_point(args.center)
    if args.world:
        world_id = esm.find_world(args.world)
        if world_id is None:
            ap.error(f"worldspace {args.world!r} not found")
    if world_id is None:
        world_id = infer_world(esm, cx, cy)

    cells = [c for c in esm.cells_near(cx, cy, args.radius, world_id)
             if esm.refs(c) or (not args.no_land and esm.land(c))]
    if args.max_cells and len(cells) > args.max_cells:
        cells = cells[:args.max_cells]
    if not cells:
        print("error: no exterior cells inside the radius", file=sys.stderr)
        return 1

    world_name = esm.worlds.get(world_id, f"0x{world_id:08X}" if world_id else "?")
    print(f"world: {world_name} ({hex(world_id) if world_id else '?'})")
    print(f"centre: {cx:.1f}, {cy:.1f}   radius: {args.radius:.0f}")
    print(f"cells: {len(cells)}")
    for cell in cells:
        print(f"  0x{cell.form_id:08X} {cell.edid or '(no edid)':32} "
              f"grid {cell.grid_x},{cell.grid_y}  refs {len(esm.refs(cell))}")

    if args.dry_run:
        print("dry run: nothing written")
        return 0

    here = os.path.dirname(os.path.abspath(__file__))
    convert_cell_py = os.path.join(here, "convert_cell.py")
    build = os.path.join(out, "_build")
    os.makedirs(build, exist_ok=True)

    converted = []
    errors = []
    for index, cell in enumerate(cells):
        cell_dir = os.path.join(build, safe_name(f"{cell.form_id:08X}"))
        cmd = [sys.executable, convert_cell_py,
               "--game", game, "--cell", f"0x{cell.form_id:08X}",
               "--out", cell_dir,
               f"--center={cx:.3f},{cy:.3f}",
               "--radius", f"{args.radius:.3f}",
               "--max-texture", str(args.max_texture),
               "--max-normal", str(args.max_normal)]
        if args.esm:
            cmd += ["--esm", host_path(args.esm)]
        if args.max_refs:
            cmd += ["--max-refs", str(args.max_refs)]
        if args.skip_transparent:
            cmd.append("--skip-transparent")
        if args.skip_unlit:
            cmd.append("--skip-unlit")
        if args.no_normal_maps:
            cmd.append("--no-normal-maps")
        if not args.no_land:
            cmd += ["--include-land", "--land-uv", str(args.land_uv)]
        if args.no_textures:
            cmd.append("--no-textures")
        if args.no_flip_v:
            cmd.append("--no-flip-v")
        print(f"[{index + 1}/{len(cells)}] {cell.edid or hex(cell.form_id)}")
        proc = subprocess.run(cmd)
        if proc.returncode != 0:
            errors.append(f"0x{cell.form_id:08X}: convert_cell.py exited "
                          f"{proc.returncode}")
            continue

        scene_path = os.path.join(cell_dir, "cell.f3m")
        report_path = os.path.join(cell_dir, "cell.json")
        try:
            scene = f3m.read_f3m(scene_path)
            with open(report_path, encoding="utf-8") as f:
                report = json.load(f)
        except Exception as exc:
            errors.append(f"0x{cell.form_id:08X}: {type(exc).__name__}: {exc}")
            continue
        src_tex = os.path.join(cell_dir, "textures")
        if os.path.isdir(src_tex):
            shutil.copytree(src_tex, os.path.join(out, "textures"),
                            dirs_exist_ok=True)
        converted.append({
            "cell": cell,
            "scene": scene,
            "report": report,
            "report_path": report_path,
        })

    if not converted:
        print("error: no cells converted", file=sys.stderr)
        return 1

    meshes = [mesh for item in converted for mesh in item["scene"]["meshes"]]
    blend_terrain_edges(converted)
    bounds_min, bounds_max = f3m.compute_bounds(meshes)
    try:
        if args.camera == "auto":
            eye, yaw, pitch = area_camera(bounds_min, bounds_max, args.radius)
        else:
            eye, yaw, pitch = convert_cell.parse_camera(
                args.camera, bounds_min, bounds_max)
    except ValueError as exc:
        ap.error(str(exc))

    area_path = os.path.join(out, "area.f3m")
    f3m.write_f3m(area_path, meshes, flip_v=not args.no_flip_v,
                  transparent_last=True)
    with open(os.path.join(out, "camera.txt"), "w", encoding="utf-8") as f:
        f.write(convert_cell.camera_text(eye, yaw, pitch))

    tex_gpu: dict[str, int] = {}
    tex_files: dict[str, int] = {}
    for item in converted:
        report = item["report"]
        for key, info in report.get("textures", {}).items():
            out_rel = info.get("output")
            if out_rel:
                tex_gpu[out_rel] = max(tex_gpu.get(out_rel, 0),
                                       info.get("gpu_bytes", 0))
        for key, info in report.get("normal_maps", {}).items():
            out_rel = info.get("output")
            if out_rel:
                tex_gpu[out_rel] = max(tex_gpu.get(out_rel, 0),
                                       info.get("gpu_bytes", 0))
    for rel in tex_gpu:
        host = os.path.join(out, *rel.split("/"))
        if os.path.isfile(host):
            tex_files[rel] = os.path.getsize(host)

    vertices = sum(len(m.vertices) for m in meshes)
    triangles = sum(len(m.indices) // 3 for m in meshes)
    f3m_size = os.path.getsize(area_path) if os.path.isfile(area_path) else 0
    texture_bytes = sum(tex_files.values())
    texture_gpu = sum(tex_gpu.values())
    estimate = vertices * 44 + sum(len(m.indices) * 2 for m in meshes) + texture_gpu
    budget = {
        "f3m_bytes": f3m_size,
        "f3m_limit": convert_cell.MAX_F3M_BYTES,
        "texture_bytes": texture_bytes,
        "texture_limit": convert_cell.MAX_TEXTURE_BYTES,
        "texture_gpu_bytes": texture_gpu,
        "estimated_gpu_bytes": estimate,
        "total_limit": convert_cell.MAX_TOTAL_BYTES,
        "ok": (f3m_size <= convert_cell.MAX_F3M_BYTES and
               texture_bytes <= convert_cell.MAX_TEXTURE_BYTES and
               estimate <= convert_cell.MAX_TOTAL_BYTES),
    }

    manifest = {
        "center": [cx, cy],
        "radius": args.radius,
        "world": world_name,
        "world_id": f"0x{world_id:08X}" if world_id else None,
        "cell_count": len(converted),
        "cells": [
            {
                "form_id": f"0x{item['cell'].form_id:08X}",
                "edid": item["cell"].edid,
                "grid": [item["cell"].grid_x, item["cell"].grid_y],
                "refs": item["report"].get("refs_used"),
                "scene": item["report"].get("scene"),
                "land": item["report"].get("land"),
                "errors": item["report"].get("errors", []),
                "missing_textures": item["report"].get("missing_textures", []),
                "missing_normals": item["report"].get("missing_normals", []),
            }
            for item in converted
        ],
        "scene": {
            "batches": len(meshes),
            "vertices": vertices,
            "triangles": triangles,
            "textures": len(tex_files),
        },
        "bounds_min": bounds_min,
        "bounds_max": bounds_max,
        "camera": {"eye": eye, "yaw": yaw, "pitch": pitch},
        "budget": budget,
        "errors": errors,
        "files": {"scene": "area.f3m", "camera": "camera.txt"},
    }
    with open(os.path.join(out, "area.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)

    if not args.keep_temp:
        shutil.rmtree(build, ignore_errors=True)
    print(f"wrote {area_path}: {f3m_size} bytes, {len(meshes)} batches, "
          f"{vertices} vertices, {triangles} triangles, "
          f"{len(tex_files)} textures")
    print(f"camera: eye {eye}, yaw {yaw}, pitch {pitch}")
    if not budget["ok"]:
        print(f"warning: budget exceeded: {budget}", file=sys.stderr)
    if errors:
        for error in errors:
            print(f"warning: {error}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
