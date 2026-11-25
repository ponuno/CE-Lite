#!/usr/bin/env python3
"""Build a contiguous exterior area (a radius around a point) into one scene.

The tool selects exterior cells from ``WRLD`` groups, runs ``convert_cell.py``
for each cell with the same world-space centre/radius filter, merges the
resulting per-cell F3M1 scenes (LAND terrain, XCLW water, placed objects) and
adds the baked level-4 terrain LOD around them.  Output is one ``area.f3m``
plus a shared ``textures/`` tree.

Example::

    python tools/assets/convert_area.py \
        --game "D:/.../Fallout New Vegas enplczru" \
        --cell Goodsprings --radius 3000 --out D:/fnv-area \
        --max-texture 128 --max-normal 32 --lod-max-texture 64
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

import character
import collision_policy
import convert_cell
import convert_textures
import dynamic_objects
import esm as esm_mod
import f3m
import game_data
import item_objects
import nif as nif_mod
import npc_objects
from gamefs import GameFiles


def host_path(value: str) -> str:
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


# An area is bigger than one cell: the file itself may grow to ~5 MiB
# (geometry + terrain + LOD) while the 8 MiB linear heap still fits it.
MAX_AREA_F3M_BYTES = 5 * 1024 * 1024
MAX_AREA_TOTAL_BYTES = 7 * 1024 * 1024

# F3M_MAX_CELLS in platform/fnvload/render_f3m.h.  Each cell can contribute a
# full entry and a .mid entry, plus the shared 'lod' carpet.
MAX_STREAM_ENTRIES = 48

# F3M_MAX_MESHES in platform/fnvload/render_f3m.h.  A cell over this fails the
# whole load on the console with only "could not start", so the converter
# refuses to write one.  --mesh-bin is what drives the count up.
MAX_CELL_MESHES = 192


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
    """Average every shared terrain vertex across all incident cells.

    VHGT grids match in shape at the boundary but each cell has its own
    vertical offset.  Averaging vertex-by-vertex (not edge-by-edge) keeps
    cell corners consistent too: a corner belongs to up to four cells and a
    pairwise pass would average it twice and break the fourth cell.
    """
    terrains = []
    for item in converted:
        cell = item["cell"]
        if not cell.has_grid:
            continue
        for mesh in item["scene"]["meshes"]:
            if mesh.terrain:
                terrains.append((cell, mesh))
    if len(terrains) < 2:
        return

    span = GRID - 1
    shared: dict[tuple[int, int], list[tuple[object, int]]] = {}
    moved: set[int] = set()
    for cell, mesh in terrains:
        for iy in range(GRID):
            for ix in range(GRID):
                if ix not in (0, span) and iy not in (0, span):
                    continue
                key = (cell.grid_x * span + ix, cell.grid_y * span + iy)
                shared.setdefault(key, []).append((mesh, iy * GRID + ix))

    for items in shared.values():
        if len(items) < 2:
            continue
        z = sum(mesh.vertices[index][2] for mesh, index in items) / len(items)
        for mesh, index in items:
            x, y, old_z = mesh.vertices[index]
            if abs(z - old_z) <= 0.01:
                continue
            mesh.vertices[index] = (x, y, z)
            moved.add(id(mesh))
    for _cell, mesh in terrains:
        if id(mesh) in moved:
            _terrain_normals(mesh)


# ---- pre-baked terrain LOD ---------------------------------------------------

LOD_BLOCK_CELLS = 4          # landscape\lod\<world>\<world>.level4.* covers 4x4 cells


def lod_block_keys(near_cells, rings: int = 1) -> list[tuple[int, int]]:
    """Level-4 LOD blocks covering the near cells plus ``rings`` around them."""
    base = {((gx // LOD_BLOCK_CELLS) * LOD_BLOCK_CELLS,
             (gy // LOD_BLOCK_CELLS) * LOD_BLOCK_CELLS)
            for gx, gy in near_cells}
    blocks = set()
    for bx, by in base:
        for ox in range(-rings, rings + 1):
            for oy in range(-rings, rings + 1):
                blocks.add((bx + ox * LOD_BLOCK_CELLS,
                            by + oy * LOD_BLOCK_CELLS))
    return sorted(blocks)


def normalize_texture_path(path: str) -> str:
    value = path.replace("\\", "/").lstrip("/")
    if value.lower().startswith("data/"):
        value = value[5:]
    return value


def _point_in_cells(x: float, y: float, rects) -> bool:
    for x0, y0, x1, y1 in rects:
        if x0 <= x <= x1 and y0 <= y <= y1:
            return True
    return False


def clip_lod_mesh(mesh, rects) -> int:
    """Drop LOD triangles fully covered by high-resolution cells.

    Triangles that straddle the boundary are kept: the high-res terrain is
    drawn on top of them, so overlap is invisible while gaps cannot appear.
    Returns the number of kept triangles.
    """
    keep = []
    for i in range(0, len(mesh.indices) - 2, 3):
        i0, i1, i2 = mesh.indices[i], mesh.indices[i + 1], mesh.indices[i + 2]
        if max(i0, i1, i2) >= len(mesh.vertices):
            continue
        inside = 0
        for index in (i0, i1, i2):
            x, y, _z = mesh.vertices[index]
            if _point_in_cells(x, y, rects):
                inside += 1
        if inside != 3:
            keep.extend((i0, i1, i2))
    mesh.indices = keep
    return len(keep) // 3


def build_lod(esm: esm_mod.EsmFile, game: GameFiles, world_id: int | None,
              cells, out_dir: str, rings: int = 1, max_blocks: int = 24,
              max_texture: int = 128, z_offset: float = 16.0,
              convert_texture: bool = True,
              covered_cells=None) -> tuple[list, dict]:
    """Load the baked level-4 terrain LOD around the selected cells.

    ``covered_cells`` are the cells that actually got a high-resolution
    terrain mesh; LOD is only clipped there.  Cells without LAND keep their
    LOD triangles so the ground does not disappear under objects/water.
    """
    report = {
        "enabled": False,
        "world": None,
        "blocks": [],
        "missing_blocks": [],
        "meshes": 0,
        "vertices": 0,
        "triangles": 0,
        "textures": {},
        "missing_textures": [],
        "errors": [],
    }
    if world_id is None or world_id not in esm.worlds:
        report["errors"].append("worldspace has no EDID; LOD path unknown")
        return [], report
    world_edid = esm.worlds[world_id]
    world_key = world_edid.lower()
    report["world"] = world_edid

    near = {(cell.grid_x, cell.grid_y) for cell in cells if cell.has_grid}
    if covered_cells is None:
        covered_cells = [cell for cell in cells if esm.land(cell) is not None]
    rects = [cell.bounds() for cell in covered_cells if cell.has_grid]
    blocks = lod_block_keys(near, rings)
    if max_blocks and len(blocks) > max_blocks:
        cx = sum(gx for gx, _gy in near) / max(1, len(near))
        cy = sum(gy for _gx, gy in near) / max(1, len(near))
        blocks.sort(key=lambda b: (b[0] + LOD_BLOCK_CELLS * 0.5 - cx) ** 2 +
                                  (b[1] + LOD_BLOCK_CELLS * 0.5 - cy) ** 2)
        report["errors"].append(
            f"{len(blocks)} LOD blocks, keeping the {max_blocks} nearest")
        blocks = blocks[:max_blocks]

    meshes = []
    for bx, by in blocks:
        inner = (f"landscape/lod/{world_key}/{world_key}"
                 f".level4.x{bx}.y{by}.nif")
        try:
            data, _archive, resolved = game.read_model(inner)
        except FileNotFoundError:
            report["missing_blocks"].append(inner)
            continue
        try:
            scene = nif_mod.NifFile(data).scene()
        except Exception as exc:
            report["errors"].append(f"{inner}: {type(exc).__name__}: {exc}")
            continue
        kept = 0
        for mesh in scene.meshes:
            if not mesh.vertices or not mesh.indices:
                continue
            mesh.lod = True
            if mesh.texture:
                mesh.texture = normalize_texture_path(mesh.texture)
            # Distant LOD does not need a normal map: dropping it saves the
            # RGB8 textures and avoids "texture missing" logs at runtime.
            mesh.normal_texture = None
            triangles = clip_lod_mesh(mesh, rects)
            if not triangles:
                continue
            if z_offset:
                mesh.vertices = [(x, y, z - z_offset)
                                 for x, y, z in mesh.vertices]
            mesh.lod_block = (bx, by)
            meshes.append(mesh)
            kept += 1
        report["blocks"].append({
            "block": [bx, by],
            "asset": resolved,
            "meshes": kept,
            "vertices": sum(len(m.vertices) for m in scene.meshes),
            "triangles": sum(len(m.indices) // 3 for m in scene.meshes),
        })

    if meshes and convert_texture:
        tex3ds = convert_textures.find_tex3ds()
        sources = game.all_texture_sources()
        for mesh in meshes:
            if not mesh.texture:
                continue
            key = normalize_texture_path(mesh.texture).lower()
            if key in report["textures"]:
                mesh.texture = report["textures"][key]["output"]
                continue
            if key in report["missing_textures"]:
                mesh.texture = None
                continue
            source = sources.get(key) or game.read_texture_source(key)
            if source is None:
                report["missing_textures"].append(key)
                mesh.texture = None
                continue
            try:
                info = convert_textures.convert_one(
                    source, out_dir, max_texture, "auto-etc1", True, False,
                    tex3ds, [])
            except Exception as exc:
                report["missing_textures"].append(key)
                report["errors"].append(
                    f"LOD texture {key}: {type(exc).__name__}: {exc}")
                mesh.texture = None
                continue
            report["textures"][key] = info
            mesh.texture = info["output"]
    elif meshes:
        for mesh in meshes:
            mesh.texture = None

    report["enabled"] = True
    report["meshes"] = len(meshes)
    report["vertices"] = sum(len(m.vertices) for m in meshes)
    report["triangles"] = sum(len(m.indices) // 3 for m in meshes)
    return meshes, report


def parse_spawn(value: str):
    parts = [p for p in value.replace(",", " ").split() if p]
    if len(parts) not in (3, 4):
        raise ValueError("--spawn must be x,y,z[,yaw_deg]")
    pos = [float(parts[0]), float(parts[1]), float(parts[2])]
    yaw = math.radians(float(parts[3])) if len(parts) == 4 else 0.0
    return pos, yaw


def door_spawn(esm: esm_mod.EsmFile, cell_edid: str):
    """Landing position of the first door of an interior cell.

    A door reference sits *in* its frame, so spawning on it puts the player
    inside the wall.  The ``XTEL`` subrecord carries the position the game
    actually teleports to, which is the ground in front of the door.
    """
    cell = esm.cell_by_edid(cell_edid)
    if cell is None:
        return None
    for ref in esm.refs(cell):
        if ref.teleport is None:
            continue
        return [ref.teleport.x, ref.teleport.y, ref.teleport.z], ref.teleport.rz
    return None


def find_spawn(esm: esm_mod.EsmFile, converted, override: str | None,
               door_cell: str | None = None):
    """Explicit --spawn, then --spawn-door, then PlayerStart, then cell centre."""
    if override:
        return parse_spawn(override)
    if door_cell:
        found = door_spawn(esm, door_cell)
        if found is not None:
            return found
        print(f"warning: --spawn-door {door_cell}: no door with XTEL found")
    for item in converted:
        for ref in esm.refs(item["cell"]):
            form = esm.form(ref.base_id)
            edid = (form.edid or "").lower() if form else ""
            if "playerstart" in edid:
                return [ref.x, ref.y, ref.z + 32.0], ref.rz
    for item in converted:
        if not item["cell"].is_interior:
            continue
        for ref in esm.refs(item["cell"]):
            if ref.teleport is not None:
                return [ref.x, ref.y, ref.z], ref.rz
    for item in converted:
        cell = item["cell"]
        mesh = None
        for candidate in item["scene"]["meshes"]:
            if candidate.terrain and len(candidate.vertices) == \
                    game_data.TERRAIN_POINTS:
                mesh = candidate
                break
        x = (cell.grid_x + 0.5) * esm_mod.CELL_SIZE
        y = (cell.grid_y + 0.5) * esm_mod.CELL_SIZE
        z = 0.0
        if mesh is not None:
            z = mesh.vertices[16 * game_data.TERRAIN_GRID + 16][2]
        return [x, y, z + 32.0], 0.0
    return [0.0, 0.0, 0.0], 0.0


def append_collision_shapes(game_cell, ref, shapes) -> None:
    """Append world-space collision primitives for one placed reference."""
    ref_m = convert_cell.ref_matrix(ref)
    for shape in shapes:
        world_m = nif_mod.mat_mul(ref_m, shape.transform)
        if shape.type == "box":
            flat = [v for row in world_m for v in row]
            dims = list(shape.dims)
            # Bake any REFR/body scale into the half extents and
            # keep the SAT axes unit length.
            for r in range(3):
                ax = flat[r * 4:r * 4 + 3]
                length = math.sqrt(sum(v * v for v in ax))
                if length > 1e-6:
                    dims[r] *= length
                    for i in range(3):
                        flat[r * 4 + i] /= length
            bounds = game_data.box_bounds(flat, dims)
            game_cell.shapes.append(game_data.GameShape(
                type_=game_data.SHAPE_BOX,
                transform=flat,
                dims=dims,
                bounds=bounds))
        elif shape.type == "mesh":
            verts = [nif_mod.transform_point(world_m, v)
                     for v in shape.vertices]
            if not verts or not shape.indices:
                continue
            game_cell.shapes.append(game_data.GameShape(
                type_=game_data.SHAPE_TRIANGLE_MESH,
                transform=game_data.identity(),
                bounds=game_data.points_bounds(verts),
                vertices=[c for v in verts for c in v],
                indices=shape.indices))


def append_primitive_collision(game_cell, ref) -> int:
    """Collision for a REFR.XPRM CollisionMarker.

    XPRM primitives never draw their base model, so any collider they create is
    an invisible wall.  The original game uses them for map/room blockers, but
    in this runtime the dataset edge and cell admission already stop the player
    safely; keeping XPRM collision only reproduced the “invisible wall” bug.
    The function stays as the single policy point and returns 0.
    """
    return 0


def build_game_scene(esm: esm_mod.EsmFile, converted, world_id, spawn,
                     spawn_yaw: float, lod_meshes, no_doors: bool = False,
                     game=None, no_collision: bool = False,
                     center=None, radius: float = 0.0,
                     no_dynamic: bool = False, dynamic_stats: dict | None = None,
                     no_npcs: bool = False, no_items: bool = False,
                     active_refs: list | None = None,
                     skip_vegetation_collision: bool = True):
    """Build the G5M scene that mirrors the converted F3M cells.

    ``active_refs`` is the initial-state-filtered reference list for a
    single-cell interior.  When given, collision, doors, pickups and NPCs are
    built from exactly that list, not from every REFR the ESM files in the
    cell; otherwise a hidden object still leaves a collider or a pickup behind.
    """
    active_ids = ({ref.form_id for ref in active_refs}
                  if active_refs is not None else None)
    cells = []
    cell_index = {item["cell"].form_id: index
                  for index, item in enumerate(converted)}
    game_cells_by_grid = {}
    model_shapes: dict[str, list] = {}
    is_interior_scene = bool(converted) and all(
        item["cell"].is_interior for item in converted)
    for item in converted:
        cell = item["cell"]
        gx = cell.grid_x if cell.grid_x is not None else 0
        gy = cell.grid_y if cell.grid_y is not None else 0
        game_cell = game_data.GameCell(
            form_id=cell.form_id, gx=gx, gy=gy)
        game_cell.flags = 0
        if cell.is_interior:
            game_cell.flags |= game_data.CELL_INTERIOR
        for mesh in item["scene"]["meshes"]:
            terrain = game_data.terrain_from_mesh(mesh)
            if terrain is not None:
                game_cell.terrain = terrain
                game_cell.flags |= game_data.CELL_HAS_TERRAIN
                break
        cells.append(game_cell)
        game_cells_by_grid[(gx, gy)] = game_cell
        if not no_npcs:
            npc_objects.append_npcs(game_cell, esm, cell, dynamic_stats,
                                    refs=active_refs)

        if game is None:
            continue
        used_models = {(m.get("model") or "").replace("\\", "/").lower()
                       for m in item["report"].get("models", [])}
        if not used_models:
            continue
        for ref in esm.refs_by_id.values():
            if active_ids is not None and ref.form_id not in active_ids:
                continue
            if not no_collision and getattr(ref, "primitive", None) is not None:
                if is_interior_scene:
                    if ref.cell_id != cell.form_id:
                        continue
                else:
                    rgx = math.floor(ref.x / esm_mod.CELL_SIZE)
                    rgy = math.floor(ref.y / esm_mod.CELL_SIZE)
                    if (rgx, rgy) != (gx, gy):
                        continue
                if center is not None and radius > 0:
                    if math.hypot(ref.x - center[0],
                                  ref.y - center[1]) > radius:
                        continue
                before = len(game_cell.shapes)
                append_primitive_collision(game_cell, ref)
                if dynamic_stats is not None:
                    dynamic_stats["shapes"] = (
                        dynamic_stats.get("shapes", 0) +
                        len(game_cell.shapes) - before)
                continue
            form = esm.form(ref.base_id)
            model_path = (getattr(form, "render_model", None) or
                          getattr(form, "model", None)) if form else None
            if form is None or not model_path:
                continue
            vegetation = (skip_vegetation_collision and
                          collision_policy.is_vegetation_model(model_path))
            if form.signature == "DOOR":
                # Doors are interaction triggers; their collision boxes would
                # block the doorway and push the player off the threshold.
                continue
            model_key = model_path.replace("\\", "/").lower()
            if model_key not in used_models:
                continue
            if is_interior_scene:
                if ref.cell_id != cell.form_id:
                    continue
            else:
                rgx = math.floor(ref.x / esm_mod.CELL_SIZE)
                rgy = math.floor(ref.y / esm_mod.CELL_SIZE)
                if (rgx, rgy) != (gx, gy):
                    continue
            if center is not None and radius > 0:
                if math.hypot(ref.x - center[0], ref.y - center[1]) > radius:
                    continue
            shapes = model_shapes.get(model_key)
            if shapes is None:
                try:
                    data, _archive, _resolved = game.read_model(model_path)
                    shapes = nif_mod.NifFile(data).collision_shapes(
                        strip_root=True)
                except Exception:
                    shapes = []
                model_shapes[model_key] = shapes
            if not shapes:
                continue
            # A reference that becomes a dynamic body must not keep a static
            # collision copy at its spawn point: the copy would block the shot
            # before the body and leave an invisible wall after the prop moves.
            is_dynamic = (not no_dynamic and
                          dynamic_objects.is_dynamic_form(form, shapes))
            if not no_collision and not is_dynamic and not vegetation:
                append_collision_shapes(game_cell, ref, shapes)
            if is_dynamic:
                dynamic_objects.append_dynamic(
                    game_cell, ref, form, shapes,
                    convert_cell.ref_matrix(ref),
                    persistent=bool(ref.flags & 0x400),
                    stats=dynamic_stats)
                if vegetation and game_cell.dynamics:
                    # Keep the pickable body (gourd/maize) but let the player
                    # walk through it.  Removing the body would remove the
                    # pickup as well.
                    game_cell.dynamics[-1].flags |= \
                        game_data.FLAG_NO_PLAYER_COLLIDE

    if not no_items:
        # Loose items and container contents.  A reference that already became
        # a dynamic body is skipped: that body carries G5M_FLAG_PICKUP, so
        # emitting an item record too would offer the same object twice.
        for item, game_cell in zip(converted, cells):
            skip = {body.form_id for body in game_cell.dynamics}
            refs = (active_refs if active_refs is not None
                    and len(converted) == 1 else None)
            item_objects.append_items(game_cell, esm, item["cell"],
                                      dynamic_stats, skip, refs=refs)

    if not no_doors:
        # Doors are often persistent references: their REFR lives in a
        # persistent cell group, not in the cell whose temporary group
        # contains the visible props.  Match by world position instead of
        # by ESM group membership.
        for ref in esm.refs_by_id.values():
            if active_ids is not None and ref.form_id not in active_ids:
                continue
            if ref.teleport is None:
                continue
            form = esm.form(ref.base_id)
            if form is None or form.signature != "DOOR":
                continue
            if is_interior_scene:
                if ref.cell_id != cell.form_id:
                    continue
            else:
                gx = math.floor(ref.x / esm_mod.CELL_SIZE)
                gy = math.floor(ref.y / esm_mod.CELL_SIZE)
                game_cell = game_cells_by_grid.get((gx, gy))
                if game_cell is None:
                    continue
            if is_interior_scene:
                game_cell = game_cells_by_grid.get((0, 0))
            if game_cell is None:
                continue
            dest_scene, dest_cell_id = game_data.door_destination(
                esm, ref, cell_index)
            if dest_scene == game_data.DOOR_SAME_CELL:
                dest_cell_id = cell_index[dest_cell_id]
            game_cell.doors.append(game_data.GameDoor(
                form_id=ref.form_id,
                pos=(ref.x, ref.y, ref.z),
                yaw=ref.rz,
                aabb=game_data.door_aabb((ref.x, ref.y, ref.z), ref.rz),
                dest_scene=dest_scene,
                dest_cell=dest_cell_id,
                dest_pos=(ref.teleport.x, ref.teleport.y, ref.teleport.z),
                dest_yaw=ref.teleport.rz,
            ))
        if not no_dynamic:
            for game_cell in cells:
                dynamic_objects.append_door_bodies(game_cell, dynamic_stats)

    flags = (game_data.SCENE_INTERIOR
             if converted and all(item["cell"].is_interior
                                 for item in converted)
             else game_data.SCENE_EXTERIOR)
    water_heights = [item["cell"].water_height for item in converted
                     if item["cell"].water_height is not None]
    if water_heights:
        flags |= game_data.SCENE_HAS_WATER
    scene = game_data.GameScene(
        form_id=world_id or (converted[0]["cell"].form_id if converted else 0),
        grid_x=(converted[0]["cell"].grid_x or 0) if converted else 0,
        grid_y=(converted[0]["cell"].grid_y or 0) if converted else 0,
        flags=flags)
    scene.water_height = water_heights[0] if water_heights else 0.0
    scene.spawn = tuple(spawn)
    scene.spawn_yaw = float(spawn_yaw)
    scene.cells = cells
    if lod_meshes:
        lo, hi = f3m.compute_bounds(lod_meshes)
        scene.lod_aabb = (*lo, *hi)
    return scene


def convert_interior(args, esm: esm_mod.EsmFile, game_root: str) -> int:
    """Build one interior cell into interior.f3m + interior.game."""
    out = host_path(args.out)
    cell = esm.find_cell(args.interior)
    if cell is None:
        print(f"error: cell {args.interior!r} not found", file=sys.stderr)
        return 1
    if not cell.is_interior:
        print(f"error: {args.interior!r} is not an interior cell",
              file=sys.stderr)
        return 1
    print(f"interior: {cell.edid} (0x{cell.form_id:08X}), "
          f"refs {len(esm.refs(cell))}")
    here = os.path.dirname(os.path.abspath(__file__))
    convert_cell_py = os.path.join(here, "convert_cell.py")
    build = os.path.join(out, "_build")
    os.makedirs(build, exist_ok=True)
    cell_dir = os.path.join(build, safe_name(f"{cell.form_id:08X}"))
    cmd = [sys.executable, convert_cell_py,
           "--game", game_root, "--cell", f"0x{cell.form_id:08X}",
           "--out", cell_dir,
           "--max-texture", str(args.max_texture),
           "--max-normal", str(args.max_normal)]
    if args.esm:
        cmd += ["--esm", host_path(args.esm)]
    if args.center:
        cmd += ["--center", args.center]
    if args.radius:
        cmd += ["--radius", str(args.radius)]
    if args.max_refs:
        cmd += ["--max-refs", str(args.max_refs)]
    for value in args.include_ref:
        cmd += ["--include-ref", value]
    if args.signatures:
        cmd += ["--signatures", args.signatures]
    if args.skip_transparent:
        cmd.append("--skip-transparent")
    if args.skip_unlit:
        cmd.append("--skip-unlit")
    if args.no_normal_maps:
        cmd.append("--no-normal-maps")
    if args.no_textures:
        cmd.append("--no-textures")
    if getattr(args, "dynamic_visuals", False) and not args.no_dynamic:
        cmd += ["--dynamic-visuals", "--prop-dir", out]
    # The per-cell F3M is an intermediate: keep raw NIF V here and flip once
    # when the merged scene is written below (avoids a double flip).
    cmd.append("--no-flip-v")
    proc = subprocess.run(cmd)
    if proc.returncode != 0:
        print(f"error: convert_cell.py exited {proc.returncode}",
              file=sys.stderr)
        return 1

    scene_path = os.path.join(cell_dir, "cell.f3m")
    report_path = os.path.join(cell_dir, "cell.json")
    scene = f3m.read_f3m(scene_path)
    with open(report_path, encoding="utf-8") as f:
        report = json.load(f)
    src_tex = os.path.join(cell_dir, "textures")
    if os.path.isdir(src_tex):
        shutil.copytree(src_tex, os.path.join(out, "textures"),
                        dirs_exist_ok=True)
    item = {"cell": cell, "scene": scene, "report": report,
            "report_path": report_path}
    meshes = convert_cell.group_meshes(scene["meshes"])
    if not meshes:
        print("error: interior scene has no geometry", file=sys.stderr)
        return 1
    lo, hi = f3m.compute_bounds(meshes)
    try:
        eye, yaw, pitch = convert_cell.parse_camera(args.camera, lo, hi)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    f3m_path = os.path.join(out, "interior.f3m")
    game_path = os.path.join(out, "interior.game")
    f3m.write_f3m(f3m_path, meshes, flip_v=not args.no_flip_v,
                  transparent_last=True)
    with open(os.path.join(out, "camera.txt"), "w", encoding="utf-8") as f:
        f.write(convert_cell.camera_text(eye, yaw, pitch))

    spawn_pos, spawn_yaw = find_spawn(esm, [item], args.spawn)
    game_files = None
    if args.game_data and not args.no_collision:
        game_files = GameFiles(game_root, quiet=True)
        for warning in game_files.warnings:
            print(f"warning: {warning}", file=sys.stderr)
    game_report = {"enabled": False}
    if args.game_data:
        gscene = build_game_scene(
            esm, [item], None, spawn_pos, spawn_yaw, [],
            no_doors=args.no_doors, game=game_files,
            no_collision=args.no_collision, no_dynamic=args.no_dynamic,
            no_npcs=args.no_npcs, no_items=args.no_items)
        game_data.write_g5m(game_path, [gscene])
        game_report = {
            "enabled": True,
            "file": "interior.game",
            "bytes": os.path.getsize(game_path),
            "cells": len(gscene.cells),
            "doors": sum(len(c.doors) for c in gscene.cells),
            "shapes": sum(len(c.shapes) for c in gscene.cells),
            "triangles": sum(len(s.indices) // 3
                             for c in gscene.cells for s in c.shapes),
            "dynamic": sum(len(c.dynamics) for c in gscene.cells),
            "spawn": [round(v, 3) for v in gscene.spawn],
            "spawn_yaw": round(gscene.spawn_yaw, 6),
        }
        print(f"wrote {game_path}: {game_report['bytes']} bytes, "
              f"{game_report['cells']} cells, {game_report['doors']} doors, "
              f"{game_report['shapes']} shapes, "
              f"{game_report['triangles']} collision triangles, "
              f"{game_report['dynamic']} dynamic")
        if not args.no_characters:
            char_stats: dict = {}
            character.build_all(
                esm, game_files, out,
                character.collect_actor_ids(esm, gscene.cells),
                max_texture=args.character_max_texture,
                triangle_budget=args.character_triangles,
                mode=args.character_mode,
                stats=char_stats)
            game_report["characters"] = {
                "assets": char_stats.get("assets", 0),
                "actors": char_stats.get("actors", 0),
                "triangles": char_stats.get("triangles", 0),
                "vertices": char_stats.get("vertices", 0),
                "mode": char_stats.get("mode"),
                "validated": char_stats.get("validated", 0),
                "deformation_preserving_simplification": False,
                "capabilities": char_stats.get("capabilities", {}),
                "errors": char_stats.get("errors", []),
                "warnings": char_stats.get("warnings", []),
                "review": char_stats.get("review", []),
            }
    else:
        print("game data: skipped (use --game-data)")

    stats = convert_cell.scene_stats(meshes)
    manifest = {
        "cell": cell.edid,
        "form_id": f"0x{cell.form_id:08X}",
        "interior": True,
        "scene": stats,
        "camera": {"eye": eye, "yaw": yaw, "pitch": pitch},
        "spawn": {"pos": list(spawn_pos), "yaw": spawn_yaw},
        "game": game_report,
        "errors": report.get("errors", []),
        "missing_textures": report.get("missing_textures", []),
        "missing_normals": report.get("missing_normals", []),
        "files": {"scene": "interior.f3m", "camera": "camera.txt",
                  **({"game": "interior.game"} if args.game_data else {})},
    }
    with open(os.path.join(out, "interior.json"), "w",
              encoding="utf-8") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)
    if not args.keep_temp:
        shutil.rmtree(build, ignore_errors=True)
    print(f"wrote {f3m_path}: {os.path.getsize(f3m_path)} bytes, "
          f"{stats['batches']} batches, {stats['vertices']} vertices, "
          f"{stats['triangles']} triangles")
    return 0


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
    ap.add_argument("--interior", default=None,
                    help="build one interior cell into interior.f3m + "
                         "interior.game (stage 5 M4)")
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
    ap.add_argument("--include-ref", action="append", default=[],
                    help="force-include a REFR form ID in every cell "
                         "(repeatable), e.g. a persistent building/door")
    ap.add_argument("--signatures", default=None,
                    help="comma-separated base-form signatures for "
                         "convert_cell (e.g. STAT,FURN,DOOR,ACTI,CONT,TERM)")
    ap.add_argument("--skip-transparent", action="store_true")
    ap.add_argument("--skip-unlit", action="store_true")
    ap.add_argument("--no-normal-maps", action="store_true")
    ap.add_argument("--no-land", action="store_true",
                    help="do not add the LAND terrain heightmap")
    ap.add_argument("--land-uv", type=float, default=16.0,
                    help="legacy single-texture terrain repeats per cell; "
                         "only used with --no-bake-terrain (default 16)")
    ap.add_argument("--bake-terrain", dest="bake_terrain",
                    action="store_true", default=True,
                    help="composite LAND base/alpha layers into one per-cell "
                         "texture (default)")
    ap.add_argument("--no-bake-terrain", dest="bake_terrain",
                    action="store_false",
                    help="use only the first base texture, tiled")
    ap.add_argument("--mesh-bin", type=float, default=0.0,
                    help="split merged material batches into squares of this "
                         "size in world units (0 = off).  Merging by material "
                         "gives a batch a cell-wide bounding box, which the "
                         "runtime frustum and occlusion tests can never "
                         "reject; 1024-2048 restores per-object granularity "
                         "at the cost of more draw calls")
    ap.add_argument("--terrain-bake-size", type=int, default=128,
                    help="baked terrain texture side in pixels (default 128; "
                         "512 costs 170 KiB per cell and misses the "
                         "slow-texture budget on hardware)")
    ap.add_argument("--terrain-tiling", type=float, default=2.0)
    ap.add_argument("--terrain-texture-size", type=int, default=128)
    ap.add_argument("--no-water", action="store_true",
                    help="do not add XCLW water planes")
    ap.add_argument("--water-uv", type=float, default=4.0,
                    help="water normal-map repeats per cell (default 4)")
    ap.add_argument("--water-alpha", type=float, default=None,
                    help="override water opacity (0..1; default: WATR.ANAM)")
    ap.add_argument("--no-lod", action="store_true",
                    help="do not add the baked level-4 terrain LOD")
    ap.add_argument("--no-mid-lod", dest="mid_lod", action="store_false",
                    help="do not write the simplified cell_<gx>_<gy>.mid "
                         "entries used by the streaming mid ring")
    ap.add_argument("--mid-drop-size", type=float, default=96.0,
                    help="skip props smaller than this (world units) in the "
                         "mid tier (default 96)")
    ap.add_argument("--stream", action="store_true",
                    help="write F3M2 with one entry per cell (+ a 'lod' entry) "
                         "for camera-based streaming")
    ap.add_argument("--game-data", action="store_true",
                    help="write area.game (G5M1): terrain heights, spawn, "
                         "doors and static shapes for stage 5")
    ap.add_argument("--spawn-door", default=None, metavar="CELL_EDID",
                    help="spawn at the XTEL landing position of the first "
                         "door of this interior cell (e.g. GSDocMitchellHouse)")
    ap.add_argument("--spawn", default=None,
                    help="player spawn x,y,z[,yaw_deg] (feet position; "
                         "default: first PlayerStart-like reference or the "
                         "centre of the first cell on the terrain)")
    ap.add_argument("--no-doors", action="store_true",
                    help="do not write REFR.XTEL door links into area.game")
    ap.add_argument("--no-collision", action="store_true",
                    help="do not extract bhk collision shapes into area.game")
    ap.add_argument("--no-npcs", action="store_true",
                    help="do not write G5M v4 NPC records")
    ap.add_argument("--no-items", action="store_true",
                    help="do not write G5M v5 item, container or NPC "
                         "inventory records")
    ap.add_argument("--no-dynamic", action="store_true",
                    help="do not extract G5M v3 dynamic physics objects")
    ap.add_argument("--dynamic-visuals", action="store_true",
                    help="write props/<base>.f3m for dynamic references and "
                         "remove their static visual/collision copies")
    ap.add_argument("--no-characters", action="store_true",
                    help="do not write characters.idx / characters/*.c3m "
                         "(skinned actor bodies)")
    ap.add_argument("--character-max-texture", type=int, default=128,
                    help="largest actor diffuse texture side (default 128)")
    ap.add_argument("--character-triangles", type=int, default=900,
                    help="triangle budget per actor body in experimental mode "
                         "(default 900)")
    ap.add_argument("--character-mode", choices=character.BUILD_MODES,
                    default=character.BUILD_MODE_PRESERVE,
                    help="preserve source geometry (default) or opt into "
                         "experimental vertex clustering")
    ap.add_argument("--lod-rings", type=int, default=1,
                    help="LOD block rings around the selected cells (default 1)")
    ap.add_argument("--lod-max-blocks", type=int, default=24,
                    help="at most this many LOD blocks (default 24)")
    ap.add_argument("--lod-max-texture", type=int, default=128,
                    help="largest LOD diffuse texture side (default 128)")
    ap.add_argument("--lod-z-offset", type=float, default=16.0,
                    help="push LOD this far below high-res terrain (default 16)")
    ap.add_argument("--no-textures", action="store_true")
    ap.add_argument("--no-flip-v", action="store_true",
                    help="keep NIF texture V coordinates (debugging; V is "
                         "flipped by default)")
    ap.add_argument("--flip-v", action="store_true",
                    help="deprecated no-op; V is flipped by default")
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
    if args.interior:
        return convert_interior(args, esm, game)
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
             if esm.refs(c) or (not args.no_land and esm.land(c))
             or (not args.no_water and c.water_height is not None)]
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

    here = os.path.dirname(os.path.abspath(
        __file__.replace("\\", "/")))
    convert_cell_py = os.path.join(here, "convert_cell.py")
    build = os.path.join(out, "_build")
    os.makedirs(build, exist_ok=True)

    def cell_cmd(cell, out_dir, extra):
        """convert_cell.py invocation shared by the full and mid passes."""
        cmd = [sys.executable, convert_cell_py,
               "--game", game, "--cell", f"0x{cell.form_id:08X}",
               "--out", out_dir,
               f"--center={cx:.3f},{cy:.3f}",
               "--radius", f"{args.radius:.3f}",
               "--max-texture", str(args.max_texture),
               "--max-normal", str(args.max_normal)]
        if args.esm:
            cmd += ["--esm", host_path(args.esm)]
        if args.max_refs:
            cmd += ["--max-refs", str(args.max_refs)]
        for value in args.include_ref:
            cmd += ["--include-ref", value]
        if args.signatures:
            cmd += ["--signatures", args.signatures]
        if args.skip_unlit:
            cmd.append("--skip-unlit")
        if args.no_normal_maps:
            cmd.append("--no-normal-maps")
        if args.no_textures:
            cmd.append("--no-textures")
        if getattr(args, "dynamic_visuals", False) and not args.no_dynamic:
            cmd += ["--dynamic-visuals", "--prop-dir", out]
        # Intermediate per-cell F3M: raw NIF V; the merged area flips once.
        cmd.append("--no-flip-v")
        return cmd + extra

    def full_extra():
        extra = []
        if args.skip_transparent:
            extra.append("--skip-transparent")
        if not args.no_land:
            extra += ["--include-land", "--land-uv", str(args.land_uv),
                      "--terrain-bake-size", str(args.terrain_bake_size),
                      "--terrain-tiling", str(args.terrain_tiling),
                      "--terrain-texture-size", str(args.terrain_texture_size)]
            extra.append("--bake-terrain" if args.bake_terrain
                         else "--no-bake-terrain")
        if not args.no_water:
            extra += ["--include-water", "--water-uv", str(args.water_uv)]
            if args.water_alpha is not None:
                extra += ["--water-alpha", str(args.water_alpha)]
        if args.mesh_bin > 0.0:
            extra += ["--mesh-bin", str(args.mesh_bin)]
        return extra

    def mid_extra():
        # The mid tier is objects only: the terrain carpet and the full cells
        # draw the ground, and a second copy of it would cost memory for
        # nothing.  Alpha-blended materials are dropped because the authored
        # _lod.nif meshes are the ones that hung the GPU in the transparent
        # pass (docs/HANDOFF.md, M5j).
        return ["--use-lod", "--lod-drop-size", f"{args.mid_drop_size:.1f}",
                "--skip-transparent"]

    def read_cell_scene(cell_dir):
        scene = f3m.read_f3m(os.path.join(cell_dir, "cell.f3m"))
        src_tex = os.path.join(cell_dir, "textures")
        if os.path.isdir(src_tex):
            shutil.copytree(src_tex, os.path.join(out, "textures"),
                            dirs_exist_ok=True)
        return scene

    converted = []
    errors = []
    for index, cell in enumerate(cells):
        cell_dir = os.path.join(build, safe_name(f"{cell.form_id:08X}"))
        print(f"[{index + 1}/{len(cells)}] {cell.edid or hex(cell.form_id)}")
        proc = subprocess.run(cell_cmd(cell, cell_dir, full_extra()))
        if proc.returncode != 0:
            errors.append(f"0x{cell.form_id:08X}: convert_cell.py exited "
                          f"{proc.returncode}")
            continue

        report_path = os.path.join(cell_dir, "cell.json")
        try:
            scene = read_cell_scene(cell_dir)
            with open(report_path, encoding="utf-8") as f:
                report = json.load(f)
        except Exception as exc:
            errors.append(f"0x{cell.form_id:08X}: {type(exc).__name__}: {exc}")
            continue
        converted.append({
            "cell": cell,
            "scene": scene,
            "report": report,
            "report_path": report_path,
            "mid_scene": None,
        })

    if args.mid_lod and converted:
        print(f"mid: converting {len(converted)} simplified cells")
        for index, item in enumerate(converted):
            cell = item["cell"]
            mid_dir = os.path.join(build,
                                   safe_name(f"{cell.form_id:08X}") + "_mid")
            print(f"  mid [{index + 1}/{len(converted)}] "
                  f"{cell.edid or hex(cell.form_id)}")
            proc = subprocess.run(cell_cmd(cell, mid_dir, mid_extra()))
            if proc.returncode != 0:
                errors.append(f"0x{cell.form_id:08X}: mid convert_cell.py "
                              f"exited {proc.returncode}")
                continue
            try:
                item["mid_scene"] = read_cell_scene(mid_dir)
            except Exception as exc:
                errors.append(f"0x{cell.form_id:08X}: mid "
                              f"{type(exc).__name__}: {exc}")

    if not converted:
        print("error: no cells converted", file=sys.stderr)
        return 1

    meshes = [mesh for item in converted for mesh in item["scene"]["meshes"]]
    blend_terrain_edges(converted)
    # The camera should frame the playable cells, not the distant LOD ring.
    bounds_min, bounds_max = f3m.compute_bounds(meshes)

    lod_meshes: list = []
    lod_report = {"enabled": False}
    game_files = None
    if args.game_data and not args.no_collision:
        print("collision: indexing game files")
        game_files = GameFiles(game, quiet=True)
        for warning in game_files.warnings:
            print(f"warning: {warning}", file=sys.stderr)
    if not args.no_lod:
        if game_files is None:
            print("lod: indexing game files and reading terrain LOD blocks")
            game_files = GameFiles(game, quiet=True)
            for warning in game_files.warnings:
                print(f"warning: {warning}", file=sys.stderr)
        lod_meshes, lod_report = build_lod(
            esm, game_files, world_id, cells, out,
            rings=args.lod_rings, max_blocks=args.lod_max_blocks,
            max_texture=args.lod_max_texture, z_offset=args.lod_z_offset,
            convert_texture=not args.no_textures,
            covered_cells=[item["cell"] for item in converted
                           if item["report"].get("land")])
        meshes.extend(lod_meshes)
        if lod_report["enabled"]:
            print(f"lod: {lod_report['world']}: "
                  f"{len(lod_report['blocks'])} blocks, "
                  f"{lod_report['meshes']} meshes, "
                  f"{lod_report['vertices']} vertices, "
                  f"{lod_report['triangles']} triangles, "
                  f"{len(lod_report['textures'])} textures")
        for error in lod_report.get("errors", []):
            print(f"warning: lod: {error}", file=sys.stderr)

    # Merge batches by material across cell boundaries: terrain cells share a
    # texture, props repeat, so this cuts draw calls without changing geometry.
    meshes = convert_cell.group_meshes(meshes)

    try:
        if args.camera == "auto":
            eye, yaw, pitch = area_camera(bounds_min, bounds_max, args.radius)
        else:
            eye, yaw, pitch = convert_cell.parse_camera(
                args.camera, bounds_min, bounds_max)
    except ValueError as exc:
        ap.error(str(exc))

    area_path = os.path.join(out, "area.f3m")
    game_path = os.path.join(out, "area.game")
    spawn_pos, spawn_yaw = find_spawn(esm, converted, args.spawn,
                                      args.spawn_door)
    stream_cells: list[dict] = []
    if args.stream:
        # One F3M2 entry per exterior cell plus an optional simplified copy;
        # the runtime keeps a full bubble and a mid ring around the camera and
        # loads the 'lod' entry once.
        mid_report = {"cells": 0, "triangles": 0, "full_triangles": 0}
        for item in converted:
            cell = item["cell"]
            cell_meshes = [mesh for mesh in item["scene"]["meshes"]
                           if mesh.vertices and mesh.indices]
            if not cell_meshes:
                continue
            lo, hi = f3m.compute_bounds(cell_meshes)
            stream_cells.append({
                "name": f"cell_{cell.grid_x}_{cell.grid_y}",
                "bounds_min": lo,
                "bounds_max": hi,
                "camera": {"eye": eye, "yaw": yaw, "pitch": pitch},
                "meshes": cell_meshes,
            })
            mid_scene = item.get("mid_scene")
            if not mid_scene:
                continue
            mid_meshes = [mesh for mesh in mid_scene["meshes"]
                          if mesh.vertices and mesh.indices]
            if not mid_meshes:
                continue
            mid_lo, mid_hi = f3m.compute_bounds(mid_meshes)
            stream_cells.append({
                "name": f"cell_{cell.grid_x}_{cell.grid_y}.mid",
                "bounds_min": mid_lo,
                "bounds_max": mid_hi,
                "camera": {"eye": eye, "yaw": yaw, "pitch": pitch},
                "meshes": mid_meshes,
            })
            mid_report["cells"] += 1
            mid_report["triangles"] += sum(len(m.indices) // 3
                                           for m in mid_meshes)
            mid_report["full_triangles"] += sum(len(m.indices) // 3
                                                for m in cell_meshes)
        if mid_report["cells"]:
            ratio = (mid_report["triangles"] /
                     max(1, mid_report["full_triangles"]))
            print(f"mid: {mid_report['cells']} cells, "
                  f"{mid_report['triangles']} triangles "
                  f"({ratio * 100:.0f}% of the full cells)")
        if lod_meshes:
            lo, hi = f3m.compute_bounds(lod_meshes)
            stream_cells.append({
                "name": "lod",
                "bounds_min": lo,
                "bounds_max": hi,
                "camera": {"eye": eye, "yaw": yaw, "pitch": pitch},
                "meshes": lod_meshes,
            })
        if len(stream_cells) > MAX_STREAM_ENTRIES:
            print(f"error: {len(stream_cells)} F3M2 entries; the runtime "
                  f"table holds {MAX_STREAM_ENTRIES}.  Rebuild with "
                  f"--no-mid-lod or a smaller --radius.", file=sys.stderr)
            return 1
        over = [(entry["name"], len(entry["meshes"]))
                for entry in stream_cells
                if len(entry["meshes"]) > MAX_CELL_MESHES]
        if over:
            name, count = max(over, key=lambda item: item[1])
            print(f"error: {name} has {count} meshes; the runtime cell holds "
                  f"{MAX_CELL_MESHES}.  Rebuild with a larger --mesh-bin "
                  f"(fewer, bigger batches) or raise F3M_MAX_MESHES.",
                  file=sys.stderr)
            return 1
        f3m.write_f3m2(area_path, stream_cells, flip_v=not args.no_flip_v,
                       transparent_last=True)
    else:
        # Merge batches by material across cell boundaries: terrain cells
        # share a texture, props repeat, so this cuts draw calls without
        # changing geometry.
        meshes = convert_cell.group_meshes(meshes)
        f3m.write_f3m(area_path, meshes, flip_v=not args.no_flip_v,
                      transparent_last=True)
    with open(os.path.join(out, "camera.txt"), "w", encoding="utf-8") as f:
        f.write(convert_cell.camera_text(eye, yaw, pitch))

    game_report = {"enabled": False}
    if args.game_data:
        dynamic_stats: dict = {}
        scene = build_game_scene(esm, converted, world_id, spawn_pos,
                                 spawn_yaw, lod_meshes,
                                 no_doors=args.no_doors,
                                 game=game_files,
                                 no_collision=args.no_collision,
                                 center=(cx, cy), radius=args.radius,
                                 no_dynamic=args.no_dynamic,
                                 no_npcs=args.no_npcs,
                                 no_items=args.no_items,
                                 dynamic_stats=dynamic_stats)
        game_data.write_g5m(game_path, [scene])
        game_report = {
            "enabled": True,
            "file": "area.game",
            "bytes": os.path.getsize(game_path),
            "cells": len(scene.cells),
            "doors": sum(len(cell.doors) for cell in scene.cells),
            "shapes": sum(len(cell.shapes) for cell in scene.cells),
            "triangles": sum(len(shape.indices) // 3
                             for cell in scene.cells
                             for shape in cell.shapes),
            "dynamic": sum(len(cell.dynamics) for cell in scene.cells),
            "spawn": [round(v, 3) for v in scene.spawn],
            "spawn_yaw": round(scene.spawn_yaw, 6),
        }
        print(f"wrote {game_path}: {game_report['bytes']} bytes, "
              f"{game_report['cells']} cells, {game_report['doors']} doors, "
              f"{game_report['shapes']} shapes, "
              f"{game_report['triangles']} collision triangles, "
              f"{game_report['dynamic']} dynamic, "
              f"spawn {game_report['spawn']} yaw {game_report['spawn_yaw']:.3f}")
        if not args.no_characters:
            char_stats: dict = {}
            character.build_all(
                esm, game_files, out,
                character.collect_actor_ids(esm, scene.cells),
                max_texture=args.character_max_texture,
                triangle_budget=args.character_triangles,
                mode=args.character_mode,
                stats=char_stats)
            game_report["characters"] = {
                "assets": char_stats.get("assets", 0),
                "actors": char_stats.get("actors", 0),
                "triangles": char_stats.get("triangles", 0),
                "vertices": char_stats.get("vertices", 0),
                "mode": char_stats.get("mode"),
                "validated": char_stats.get("validated", 0),
                "deformation_preserving_simplification": False,
                "capabilities": char_stats.get("capabilities", {}),
                "errors": char_stats.get("errors", []),
                "warnings": char_stats.get("warnings", []),
                "review": char_stats.get("review", []),
            }
    else:
        print("game data: skipped (use --game-data for stage 5)")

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
    for key, info in lod_report.get("textures", {}).items():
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
        "f3m_limit": MAX_AREA_F3M_BYTES,
        "texture_bytes": texture_bytes,
        "texture_limit": convert_cell.MAX_TEXTURE_BYTES,
        "texture_gpu_bytes": texture_gpu,
        "estimated_gpu_bytes": estimate,
        "total_limit": MAX_AREA_TOTAL_BYTES,
        "ok": (f3m_size <= MAX_AREA_F3M_BYTES and
               texture_bytes <= convert_cell.MAX_TEXTURE_BYTES and
               estimate <= MAX_AREA_TOTAL_BYTES),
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
                "water": item["report"].get("water"),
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
        "lod": lod_report,
        "stream": bool(args.stream),
        "bounds_min": bounds_min,
        "bounds_max": bounds_max,
        "camera": {"eye": eye, "yaw": yaw, "pitch": pitch},
        "spawn": {"pos": list(spawn_pos), "yaw": spawn_yaw},
        "game": game_report,
        "budget": budget,
        "errors": errors,
        "files": {"scene": "area.f3m", "camera": "camera.txt",
                  **({"game": "area.game"} if args.game_data else {})},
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
