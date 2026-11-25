#!/usr/bin/env python3
"""Convert a whole exterior worldspace into per-cell F3M/G5M files (stage 5 M5).

Unlike ``convert_area.py``, which merges a small area into one F3M2 and runs
``convert_cell.py`` in a separate process per cell, this tool keeps the ESM and
the BSA index open and converts cells one by one:

    <out>/
        world.idx                  # W5M1 index (grid, bounds, spawn, LOD)
        cells/<gx>_<gy>.f3m        # F3M1, one exterior cell
        cells/<gx>_<gy>.game       # G5M1 sidecar (terrain, doors, collision)
        lod/<bx>_<by>.f3m          # one baked level-4 terrain LOD block
        textures/...               # shared, deduplicated t3x files
        world_report.json          # counters, missing assets, budgets

Per-cell output makes the runtime independent of the total world size: it
opens only the files around the player.  Terrain edge blending is computed
from the neighbouring LAND records instead of averaging in memory, so a cell
can be written and released immediately.

Examples::

    py -3 tools/assets/convert_world.py --game "D:/.../Fallout New Vegas enplczru" \\
        --region -4,-3,3,4 --out D:/fnv-world --max-texture 64 --no-lod
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import hashlib
import io
import json
import math
import os
import shutil
import struct
import sys
import traceback
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import character
import collision_policy
import convert_area
import convert_cell
import convert_textures
import esm as esm_mod
import f3m
import dynamic_objects
import game_data
import item_index
import item_objects
import npc_objects
import nif as nif_mod
import ref_state
import scene_manifest
import terrain_bake
import world_index
from gamefs import GameFiles

CELL_SIZE = esm_mod.CELL_SIZE
GRID = game_data.TERRAIN_GRID
SPAN = GRID - 1
CACHE_NAME = "_world_cache.json"
TEXTURE_CACHE_NAME = "_textures.json"
# Weather-independent WastelandNV sky planes.  The upper one is the blue sky
# with wispy clouds that the original projects over the hemisphere; the
# horizon band is kept for a later cloud layer.
SKY_TEXTURES = (
    "textures/sky/nv_wastelanduppersky.dds",
    "textures/sky/nv_wastelandhorizonclouds.dds",
)


def host_path(value: str | None) -> str | None:
    if value is None:
        return None
    # MSYS/cygwin paths such as /d/games/... map to D:/games/...
    if len(value) >= 3 and value[0] == "/" and value[2] == "/":
        value = value[1].upper() + ":" + value[2:]
    return os.path.expanduser(value)


def parse_region(value: str | None):
    if not value:
        return None
    parts = [p for p in value.replace(",", " ").split() if p]
    if len(parts) != 4:
        raise ValueError("--region must be x0,y0,x1,y1 (cell grid)")
    x0, y0, x1, y1 = (int(p) for p in parts)
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def read_f3m_bounds(path: str):
    """Read only the F3M1 header bounds (no geometry)."""
    with open(path, "rb") as f:
        head = f.read(f3m.SCENE_HEADER.size)
    magic, _version, _count, *rest = f3m.SCENE_HEADER.unpack_from(head, 0)
    if magic != f3m.MAGIC:
        raise f3m.F3MError(f"{path}: not an F3M1 file")
    return rest[:3], rest[3:]


def cell_key(gx: int, gy: int) -> str:
    return f"{gx}_{gy}"


def cell_paths(out: str, gx: int, gy: int):
    base = os.path.join(out, "cells", cell_key(gx, gy))
    return base + ".f3m", base + ".game", base + ".json"


def lod_cell_path(out: str, gx: int, gy: int) -> str:
    return os.path.join(out, "cells", cell_key(gx, gy) + ".lod.f3m")


def far_cell_path(out: str, gx: int, gy: int) -> str:
    return os.path.join(out, "cells", cell_key(gx, gy) + ".far.f3m")


def lod_path(out: str, bx: int, by: int) -> str:
    return os.path.join(out, "lod", f"{bx}_{by}.f3m")


def interior_paths(out: str, form_id: int):
    base = os.path.join(out, "interiors", f"{form_id:08X}")
    return base + ".f3m", base + ".game"


# ---- terrain edges ----------------------------------------------------------

class TerrainEdges:
    """Average shared terrain vertices using the neighbouring LAND records.

    ``convert_area.blend_terrain_edges`` keeps every converted terrain mesh in
    memory.  A world conversion cannot do that, so this helper samples the
    same 33x33 grids on demand.  The result is identical: each shared vertex
    gets the mean of every incident cell that has LAND.
    """

    def __init__(self, esm: esm_mod.EsmFile, world_id: int | None):
        self.esm = esm
        self.cells = {}
        for cell in esm.exterior_cells(world_id):
            if cell.has_grid:
                self.cells[(cell.grid_x, cell.grid_y)] = cell
        self._heights: dict[tuple[int, int], list[float] | None] = {}

    def heights(self, gx: int, gy: int):
        key = (gx, gy)
        if key not in self._heights:
            cell = self.cells.get(key)
            land = self.esm.land(cell) if cell is not None else None
            self._heights[key] = list(land.heights) if land and land.has_heights \
                else None
        return self._heights[key]

    def sample(self, gx: int, gy: int, ix: int, iy: int):
        heights = self.heights(gx, gy)
        if heights is None or not (0 <= ix < GRID and 0 <= iy < GRID):
            return None
        return heights[iy * GRID + ix]

    def blend(self, mesh, cell) -> int:
        gx, gy = cell.grid_x, cell.grid_y
        changed = 0
        for iy in range(GRID):
            edge_y = iy == 0 or iy == SPAN
            for ix in range(GRID):
                if ix not in (0, SPAN) and not edge_y:
                    continue
                key_x = gx * SPAN + ix
                key_y = gy * SPAN + iy
                xs = [gx] if 0 < ix < SPAN else (
                    [gx, gx - 1] if ix == 0 else [gx, gx + 1])
                ys = [gy] if 0 < iy < SPAN else (
                    [gy, gy - 1] if iy == 0 else [gy, gy - 1 + 2])
                values = []
                for cx in xs:
                    lx = key_x - cx * SPAN
                    if not 0 <= lx < GRID:
                        continue
                    for cy in ys:
                        ly = key_y - cy * SPAN
                        if not 0 <= ly < GRID:
                            continue
                        z = self.sample(cx, cy, lx, ly)
                        if z is not None:
                            values.append(z)
                if len(values) < 2:
                    continue
                z = sum(values) / len(values)
                old = mesh.vertices[iy * GRID + ix]
                if abs(z - old[2]) <= 0.01:
                    continue
                mesh.vertices[iy * GRID + ix] = (old[0], old[1], z)
                changed += 1
        if changed:
            convert_area._terrain_normals(mesh)
        return changed


# ---- per-cell options -------------------------------------------------------

def base_options(args) -> SimpleNamespace:
    return SimpleNamespace(
        max_texture=args.max_texture,
        max_normal=args.max_normal,
        max_detail=args.max_detail,
        max_refs=args.max_refs,
        max_model_triangles=args.max_model_triangles,
        max_cell_triangles=args.max_cell_triangles,
        mesh_bin=args.mesh_bin,
        decimate=args.decimate,
        use_lod=False,
        lod_drop_size=getattr(args, "lod_drop_size", 96.0),
        include_ref=[],
        signatures=args.signatures,
        radius=0.0,
        center=None,
        camera="auto",
        skip_transparent=False,
        skip_unlit=False,
        no_normal_maps=args.no_normal_maps,
        no_textures=args.no_textures,
        no_flip_v=False,
        dry_run=False,
        write_scene=True,
        scene_path=None,
        camera_path=None,
        report_path=None,
        model_cache={},
        texture_cache={},
        cutout_textures_seen=set(),
        mesh_filter=None,
        bake_terrain=args.bake_terrain,
        terrain_bake_size=args.terrain_bake_size,
        terrain_tiling=args.terrain_tiling,
        terrain_texture_size=args.terrain_texture_size,
        rebuild_terrain=args.rebuild,
        keep_terrain_tga=args.keep_terrain_tga,
        dynamic_visuals=getattr(args, "dynamic_visuals", False),
        prop_dir=None,
        # World conversion publishes through .tmp + rename; a crash can never
        # leave a half-written cell that the runtime would load.
        atomic_writes=True,
    )


def cell_options(args, base, out: str, gx: int, gy: int, edges: TerrainEdges):
    opts = SimpleNamespace(**vars(base))
    scene_path, game_path, report_path = cell_paths(out, gx, gy)
    opts.scene_path = scene_path
    opts.camera_path = None
    opts.report_path = report_path if args.cell_reports else None
    opts.prop_dir = out
    opts.include_land = not args.no_land
    opts.include_water = not args.no_water
    opts.land_uv = args.land_uv
    opts.water_uv = args.water_uv
    opts.water_alpha = args.water_alpha
    opts.flip_v = True
    # A fresh dict per cell: convert_cell registers the already-written
    # terrain .t3x here so the normal texture pass leaves it alone.
    opts.baked_textures = {}
    opts.terrain_tiles = getattr(args, "_terrain_tiles", None)

    def mesh_filter(meshes):
        for mesh in meshes:
            if getattr(mesh, "terrain", False):
                edges.blend(mesh, SimpleNamespace(grid_x=gx, grid_y=gy))

    opts.mesh_filter = mesh_filter
    return opts


def write_cell_lod(esm, game, cell, out: str, esm_path: str, args, base,
                   opts, scene_path: str, lod_path: str) -> None:
    """Write the ring-cell variant using the game's authored ``_lod.nif``.

    The ring cells only need a distant silhouette; near geometry stays full.
    Terrain and water from the full cell are appended unchanged (their edges
    are already stitched), so only props are swapped for their LOD models.
    """
    lod_opts = SimpleNamespace(**vars(opts))
    lod_opts.use_lod = True
    lod_opts.include_land = False
    lod_opts.include_water = False
    lod_opts.bake_terrain = False
    lod_opts.max_cell_triangles = 0
    lod_opts.max_model_triangles = 0
    # Authored *_lod.nif is preferred.  For models that ship no distant variant
    # (the maize crop is the known outlier: 47,736 triangles in one transparent
    # ring mesh) simplify the merged batch.  The full-detail cell is untouched.
    lod_opts.decimate = float(getattr(args, "lod_decimate", 0.35) or 0.0)
    lod_opts.max_batch_triangles = int(
        getattr(args, "lod_max_batch_triangles", 8192) or 0)
    lod_opts.scene_path = lod_path
    lod_opts.camera_path = None
    lod_opts.report_path = None
    lod_opts.mesh_filter = None
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            convert_cell.convert_cell_core(esm, game, cell, out, esm_path,
                                           lod_opts)
    except Exception as exc:
        # No authored LOD / conversion failed: the full scene is still a
        # correct (if heavier) fallback for the ring.
        errors = buffer.getvalue()
        print(f"    lod skipped: {type(exc).__name__}: {exc}")
        if errors.strip():
            print("      " + errors.strip().replace("\n", "\n      "))
        shutil.copyfile(scene_path, lod_path)
        return
    try:
        full = f3m.read_f3m(scene_path)["meshes"]
        low = f3m.read_f3m(lod_path)["meshes"]
        ground = [m for m in full if m.terrain or m.water]
        f3m.write_f3m(lod_path, ground + low, flip_v=False,
                      transparent_last=False)
    except Exception as exc:
        print(f"    lod merge failed: {type(exc).__name__}: {exc}")
        shutil.copyfile(scene_path, lod_path)


def write_cell_far(esm, game, cell, out: str, esm_path: str, args, base,
                   opts, far_path: str) -> bool:
    """Write the horizon variant: props only, decimated, no terrain.

    The ring cells (``.lod.f3m``) keep the full terrain and the authored
    ``_lod.nif`` props, which is right for the four neighbours but far too
    heavy for a 5x5 horizon ring: a cell is ~1 MB on disk and ~1.5 MB in
    linear memory.  The horizon variant drops terrain and water (the coarse
    LOD carpet already paints the ground out there) and decimates the props,
    so a whole ring fits in the heap.  Returns False when nothing survived.
    """
    far_opts = SimpleNamespace(**vars(opts))
    far_opts.use_lod = True
    far_opts.include_land = False
    far_opts.include_water = False
    far_opts.bake_terrain = False
    # No reference budget: it counts the *undecimated* model triangles, so a
    # town's architecture alone would eat it and drop every tree.  Cost is
    # bounded by far_drop_size and far_decimate instead.
    far_opts.max_cell_triangles = 0
    far_opts.max_model_triangles = 0
    far_opts.decimate = args.far_decimate
    far_opts.lod_drop_size = args.far_drop_size
    far_opts.scene_path = far_path
    far_opts.camera_path = None
    far_opts.report_path = None
    far_opts.mesh_filter = None
    buffer = io.StringIO()
    try:
        with contextlib.redirect_stdout(buffer):
            convert_cell.convert_cell_core(esm, game, cell, out, esm_path,
                                           far_opts)
    except Exception as exc:
        print(f"    far skipped: {type(exc).__name__}: {exc}")
        return False
    return os.path.isfile(far_path)


# ---- per-cell game data -----------------------------------------------------
def build_cell_game(esm: esm_mod.EsmFile, converted, cell, spawn, spawn_yaw,
                    refs, collision_cache, game: GameFiles,
                    no_collision: bool, no_doors: bool,
                    shape_stats: dict,
                    no_dynamic: bool = False,
                    no_npcs: bool = False,
                    no_items: bool = False,
                    skip_vegetation_collision: bool = True,
                    visible_models: set[str] | None = None) -> game_data.GameScene:
    gx = cell.grid_x
    gy = cell.grid_y
    game_cell = game_data.GameCell(form_id=cell.form_id, gx=gx, gy=gy)
    for mesh in converted.batches:
        terrain = game_data.terrain_from_mesh(mesh)
        if terrain is not None:
            game_cell.terrain = terrain
            game_cell.flags |= game_data.CELL_HAS_TERRAIN
            break

    if not no_collision:
        for ref in refs:
            # XPRM primitives never take collision from their base model.
            # Only the CollisionMarker base contributes an invisible collider.
            if getattr(ref, "primitive", None) is not None:
                added = convert_area.append_primitive_collision(game_cell, ref)
                shape_stats["shapes"] += added
                if added:
                    shape_stats["triangles"] += sum(
                        len(shape.indices) // 3
                        for shape in game_cell.shapes[-added:])
                continue
            form = esm.form(ref.base_id)
            model_path = (getattr(form, "render_model", None) or
                          getattr(form, "model", None)) if form else None
            if form is None or not model_path or form.is_actor:
                continue
            if skip_vegetation_collision and \
                    collision_policy.is_vegetation_model(model_path):
                continue
            if form.signature == "DOOR":
                continue
            model_key = model_path.replace("\\", "/").lower()
            if visible_models is not None and model_key not in visible_models:
                # The visual converter skipped this model (no renderable mesh,
                # model budget, ...).  Its collider would be an invisible wall.
                continue
            shapes = collision_cache.get(model_key)
            if shapes is None:
                try:
                    data, _archive, _resolved = game.read_model(model_path)
                    shapes = nif_mod.NifFile(data).collision_shapes(strip_root=True)
                except Exception:
                    shapes = []
                collision_cache[model_key] = shapes
            if not shapes:
                continue
            # A dynamic body owns its collision.  Keeping a static copy here
            # would block the shot before the body and leave an invisible wall
            # after the prop moves.
            if not no_dynamic and dynamic_objects.is_dynamic_form(form, shapes):
                continue
            before = len(game_cell.shapes)
            convert_area.append_collision_shapes(game_cell, ref, shapes)
            added = len(game_cell.shapes) - before
            shape_stats["shapes"] += added
            shape_stats["triangles"] += sum(
                len(shape.indices) // 3
                for shape in game_cell.shapes[before:])

    if not no_dynamic:
        for ref in refs:
            if getattr(ref, "primitive", None) is not None:
                continue
            form = esm.form(ref.base_id)
            model_path = (getattr(form, "render_model", None) or
                          getattr(form, "model", None)) if form else None
            if form is None or not model_path or form.is_actor:
                continue
            vegetation = (skip_vegetation_collision and
                          collision_policy.is_vegetation_model(model_path))
            if form.signature not in dynamic_objects.MOVABLE_SIGNATURES:
                continue
            model_key = model_path.replace("\\", "/").lower()
            shapes = collision_cache.get(model_key)
            if shapes is None:
                try:
                    data, _archive, _resolved = game.read_model(model_path)
                    shapes = nif_mod.NifFile(data).collision_shapes(strip_root=True)
                except Exception:
                    shapes = []
                collision_cache[model_key] = shapes
            if not shapes:
                continue
            dynamic_objects.append_dynamic(
                game_cell, ref, form, shapes, convert_cell.ref_matrix(ref),
                persistent=bool(ref.flags & 0x400), stats=shape_stats)
            if vegetation and game_cell.dynamics:
                # Keep pickable plants as bodies, but let the player move
                # through them (BUGS B-07).
                game_cell.dynamics[-1].flags |= \
                    game_data.FLAG_NO_PLAYER_COLLIDE

    if not no_doors:
        for ref in refs:
            if ref.teleport is None:
                continue
            form = esm.form(ref.base_id)
            if form is None or form.signature != "DOOR":
                continue
            dest_scene, dest_cell_id = game_data.door_destination(
                esm, ref, {cell.form_id})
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
            dynamic_objects.append_door_bodies(game_cell, shape_stats)

    if not no_npcs:
        npc_objects.append_npcs(game_cell, esm, cell, shape_stats, refs=refs)

    if not no_items:
        # Loose items and container contents.  References that already became
        # dynamic bodies are skipped: those carry G5M_FLAG_PICKUP already.
        # ``refs`` is the position-based list, so an item filed in the ESM's
        # persistent pseudo-cell still reaches the cell it stands in.
        skip = {body.form_id for body in game_cell.dynamics}
        item_objects.append_items(game_cell, esm, cell, shape_stats, skip,
                                  refs=refs)

    flags = game_data.SCENE_EXTERIOR
    if cell.water_height is not None:
        flags |= game_data.SCENE_HAS_WATER
    scene = game_data.GameScene(form_id=cell.form_id, grid_x=gx, grid_y=gy,
                                flags=flags)
    scene.water_height = cell.water_height if cell.water_height is not None \
        else 0.0
    scene.spawn = tuple(spawn)
    scene.spawn_yaw = float(spawn_yaw)
    scene.cells = [game_cell]
    return scene


GAME = None


# ---- reference index --------------------------------------------------------

def build_cell_refs(esm: esm_mod.EsmFile, cells) -> tuple[dict[int, list], dict]:
    """Assign every reference to exactly one converted cell.

    Exterior references are matched to the grid cell that contains their
    position, which is the cell the engine draws them with.  This is required,
    not cosmetic: Fallout: New Vegas files every persistent exterior door,
    quest actor and several markers in the worldspace's persistent pseudo-cell
    (``0x000846EA`` in the base game), whose group label is not a grid cell.
    Looking a cell up by ``esm.refs(cell)`` alone therefore loses all 18
    Goodsprings doors while the unowned pseudo-cell gets converted as grid
    ``0,0``.

    Each reference is appended exactly once, so a door can never be both baked
    into two cells.  A reference whose *owning* cell is in the region but whose
    position is outside it stays with its owner instead of being dropped.

    Returns ``(refs_by_cell, stats)``.
    """
    by_cell: dict[int, list] = {cell.form_id: [] for cell in cells}
    by_grid: dict[tuple[int, int, int], object] = {}
    for cell in cells:
        if cell.grid_x is not None and cell.grid_y is not None:
            by_grid[(cell.world_id or 0, cell.grid_x, cell.grid_y)] = cell
    stats = {"total": 0, "assigned": 0, "reassigned": 0, "kept_owner": 0,
             "outside_region": 0, "unknown_owner": 0}
    for ref in esm.refs_by_id.values():
        stats["total"] += 1
        owner = esm.cell_of_ref(ref)
        if owner is None:
            stats["unknown_owner"] += 1
            continue
        if owner.is_interior:
            if owner.form_id in by_cell:
                by_cell[owner.form_id].append(ref)
                stats["assigned"] += 1
            continue
        grid = (owner.world_id or 0,
                int(ref.x // CELL_SIZE), int(ref.y // CELL_SIZE))
        target = by_grid.get(grid)
        if target is not None:
            by_cell[target.form_id].append(ref)
            stats["assigned"] += 1
            if target.form_id != owner.form_id:
                stats["reassigned"] += 1
            continue
        if owner.form_id in by_cell:
            by_cell[owner.form_id].append(ref)
            stats["assigned"] += 1
            stats["kept_owner"] += 1
        else:
            stats["outside_region"] += 1
    return by_cell, stats


# ---- interiors --------------------------------------------------------------
SCENE_KIND = {
    game_data.DOOR_UNKNOWN: "unknown",
    game_data.DOOR_SAME_CELL: "same_cell",
    game_data.DOOR_EXTERIOR: "exterior",
    game_data.DOOR_INTERIOR: "interior",
}


def _hex(value) -> str | None:
    if value is None or value == game_data.DOOR_UNKNOWN:
        return None
    return f"0x{int(value):08X}"


def door_edge(esm: esm_mod.EsmFile, ref, cell, scene_ids) -> dict:
    """One directed door edge, serialisable for ``doors-report.json``."""
    teleport = ref.teleport
    dest_scene, dest_cell = game_data.door_destination(esm, ref, scene_ids)
    dest = esm.cell_by_formid(dest_cell) \
        if dest_cell not in (None, game_data.DOOR_UNKNOWN) else None
    return {
        "ref_id": _hex(ref.form_id),
        "base_id": _hex(ref.base_id),
        "source_cell": _hex(cell.form_id),
        "source_edid": getattr(cell, "edid", "") or "",
        "source_kind": "interior" if cell.is_interior else "exterior",
        "position": [round(ref.x, 2), round(ref.y, 2),
                     round(getattr(ref, "z", 0.0), 2)],
        "yaw": round(getattr(ref, "rz", 0.0), 5),
        "dest_kind": SCENE_KIND.get(dest_scene, "unknown"),
        "dest_cell": _hex(dest_cell),
        "dest_edid": (getattr(dest, "edid", "") or "")
                      if dest is not None else "",
        "landing": ([round(teleport.x, 2), round(teleport.y, 2),
                     round(teleport.z, 2)] if teleport is not None else None),
        "landing_yaw": (round(teleport.rz, 5)
                        if teleport is not None else None),
        "initially_disabled": bool(getattr(ref, "flags", 0) & 0x800),
        # LOCK/ownership conditions live in the base record and are not parsed;
        # report the gap instead of claiming a door is always openable.
        "locked": None,
        "dest_form_id": (int(dest_cell)
                         if dest_cell not in (None, game_data.DOOR_UNKNOWN)
                         else None),
    }


def collect_interiors(esm: esm_mod.EsmFile, cells,
                      refs_by_cell: dict[int, list] | None = None,
                      graph: dict | None = None) -> dict[int, dict]:
    """Follow teleport doors transitively and return reachable interiors.

    The walk starts at the *selected* exterior cells (using the position-based
    reference index, so persistent doors are included) and then expands every
    interiorв†’interior edge to closure.  A stable visited set keeps cycles and
    shared destinations from recursing forever.

    ``graph``, when given, is filled with the directed edge list, the boundary
    edges (exterior destinations outside the region, other worldspaces) and the
    unresolved/missing targets.  The graph is what ``doors-report.json`` and
    the validation pass consume; the returned mapping is the single reachable
    manifest used by conversion, characters, items, colliders and textures.
    """
    if refs_by_cell is None:
        refs_by_cell = {cell.form_id: esm.refs(cell) for cell in cells}
    region_ids = {cell.form_id for cell in cells}
    found: dict[int, dict] = {}
    seen: set[int] = set()
    queue: collections.deque[int] = collections.deque()
    if graph is not None:
        graph.setdefault("edges", [])
        graph.setdefault("boundary", [])
        graph.setdefault("unresolved", [])
        graph.setdefault("missing", [])
        graph.setdefault("direct", 0)

    def visit(refs, cell):
        # ``scene_cell_ids`` is the scene currently being written: one exterior
        # cell or one interior.  It decides SAME_CELL.  The *region* set is a
        # different thing: an exterior destination outside it is a boundary,
        # not a broken link and not a reason to convert the whole Mojave.
        scene = {cell.form_id}
        for ref in refs:
            if ref.teleport is None:
                continue
            form = esm.form(ref.base_id)
            if form is None or form.signature != "DOOR":
                continue
            edge = door_edge(esm, ref, cell, scene)
            if graph is not None:
                graph["edges"].append(edge)
            dest_scene = game_data.door_destination(esm, ref, scene)[0]
            if dest_scene == game_data.DOOR_UNKNOWN:
                if graph is not None:
                    graph["unresolved"].append(edge)
                continue
            dest_cell = edge["dest_form_id"]
            if dest_scene == game_data.DOOR_INTERIOR:
                entry = found.setdefault(dest_cell, {
                    "pos": (ref.teleport.x, ref.teleport.y, ref.teleport.z),
                    "yaw": ref.teleport.rz,
                    "doors": 0,
                    "via": [],
                })
                entry["doors"] += 1
                entry["via"].append(_hex(cell.form_id))
                if dest_cell not in seen:
                    seen.add(dest_cell)
                    queue.append(dest_cell)
            elif (dest_scene == game_data.DOOR_EXTERIOR
                  and dest_cell not in region_ids):
                if graph is not None:
                    graph["boundary"].append(edge)

    direct = 0
    for cell in cells:
        before = len(found)
        visit(refs_by_cell.get(cell.form_id, ()), cell)
        direct += len(found) - before
    if graph is not None:
        graph["direct"] = direct

    while queue:
        cid = queue.popleft()
        interior = esm.cell_by_formid(cid)
        if interior is None:
            if graph is not None:
                graph["missing"].append(_hex(cid))
            found.pop(cid, None)
            continue
        visit(esm.refs(interior), interior)
    return found


def resolve_interior_refs(esm: esm_mod.EsmFile, reachable) -> tuple[dict, dict, dict]:
    """Apply the same initial-state policy to every reachable interior.

    Exterior cells are filtered once by ``main``; interiors used to go straight
    from ``esm.refs()`` to both the visual and the game-data builder.  That made
    an initially-disabled interior object visible and collide even though its
    exterior twin was already excluded.
    """
    all_refs: dict[int, list] = {}
    active: dict[int, list] = {}
    reports: dict[int, ref_state.StateReport] = {}
    for form_id in sorted(reachable):
        cell = esm.cell_by_formid(form_id)
        if cell is None:
            continue
        # Actors are stored in ``cell.actors``, not in ``_refs_by_cell``:
        # ``EsmFile._handle_ref`` returns early for ACHR/ACRE.  Reading only
        # ``esm.refs(cell)`` here silently dropped every interior NPC when the
        # state-filtered override was introduced.
        refs = list(esm.refs(cell))
        seen = {ref.form_id for ref in refs}
        for ref in getattr(cell, "actors", ()):
            if ref.form_id not in seen:
                refs.append(ref)
                seen.add(ref.form_id)
        all_refs[form_id] = refs
        active[form_id], reports[form_id] = ref_state.filter_refs(
            esm, refs, cell.form_id)
    return all_refs, active, reports


def interior_options(args, base, out: str, scene_path: str):
    opts = SimpleNamespace(**vars(base))
    opts.max_texture = args.interior_max_texture
    opts.max_normal = args.interior_max_normal
    opts.max_refs = 0
    opts.max_model_triangles = 0
    opts.max_cell_triangles = 0
    opts.mesh_bin = 0.0
    opts.decimate = 0.0
    opts.use_lod = False
    opts.include_land = False
    opts.include_water = False
    opts.bake_terrain = False
    opts.radius = 0.0
    opts.center = None
    opts.flip_v = True
    opts.scene_path = scene_path
    opts.camera_path = None
    # A per-interior report is what the coverage/validation pass reads back to
    # prove every interior reference was represented or explicitly skipped.
    opts.report_path = os.path.splitext(scene_path)[0] + ".json"
    opts.write_scene = True
    opts.baked_textures = {}
    opts.terrain_tiles = None
    opts.mesh_filter = None
    opts.out_dir = out
    opts.prop_dir = out
    return opts


def convert_interior_cell(esm: esm_mod.EsmFile, game: GameFiles, cell, out: str,
                          esm_path: str, args, base, entry: dict,
                          cache: dict, signature: str,
                          item_cells: list | None = None,
                          journal: "Journal | None" = None,
                          unit: str | None = None,
                          active_refs: list | None = None,
                          state_report=None) -> dict:
    """Convert one interior cell to ``interiors/<formid>.f3m`` + ``.game``."""
    scene_path, game_path = interior_paths(out, cell.form_id)
    key = f"0x{cell.form_id:08X}"
    entry_cache = cache.setdefault("interiors", {})
    cached = entry_cache.get(key)
    verified = (journal.is_valid(unit, [scene_path, game_path])
                if journal is not None and unit is not None
                else (os.path.isfile(scene_path) and os.path.isfile(game_path)))
    if (not args.rebuild and cached is not None and
            cached.get("signature") == signature and verified):
        # The item catalog is rebuilt from the cells, so a cached interior has
        # to contribute its item sections too.  Skipping this silently drops
        # every item that only appears indoors.
        if item_cells is not None and not args.no_items:
            try:
                for cached_scene in game_data.read_g5m(game_path):
                    item_cells.extend(cached_scene.cells)
            except Exception as exc:
                print(f"  {key}: cached game data: {exc}")
        return {"cell": cell.edid, "form_id": key, "cached": True,
                "scene": scene_path, "game": game_path}

    opts = interior_options(args, base, out, scene_path)
    # The interior visual batch and its G5M sidecar must see the same active
    # list, otherwise a disabled object is hidden but still collides (or the
    # reverse) depending on which builder ran last.
    if active_refs is not None:
        opts.refs_override = active_refs
    buffer = io.StringIO()
    with contextlib.redirect_stdout(buffer):
        result = convert_cell.convert_cell_core(
            esm, game, cell, out, esm_path, opts)
    report = result.report
    item = {"cell": cell, "scene": {"meshes": result.batches},
            "report": report}
    spawn = entry.get("pos", (0.0, 0.0, 0.0))
    spawn_yaw = float(entry.get("yaw", 0.0))
    gscene = convert_area.build_game_scene(
        esm, [item], None, spawn, spawn_yaw, [],
        no_doors=args.no_doors, game=game,
        no_collision=args.no_collision, no_dynamic=args.no_dynamic,
        no_npcs=args.no_npcs, no_items=args.no_items,
        active_refs=active_refs)
    game_data.write_g5m(game_path, [gscene], atomic=True)
    if item_cells is not None:
        item_cells.extend(gscene.cells)
    entry_cache[key] = {
        "signature": signature,
        "edid": cell.edid,
        "bounds_min": report.get("bounds_min"),
        "bounds_max": report.get("bounds_max"),
        "vertices": report.get("scene", {}).get("vertices", 0),
        "triangles": report.get("scene", {}).get("triangles", 0),
        "doors": sum(len(c.doors) for c in gscene.cells),
        "shapes": sum(len(c.shapes) for c in gscene.cells),
    }
    return {"cell": cell.edid, "form_id": key, "cached": False,
            "scene": scene_path, "game": game_path,
            "doors": entry_cache[key]["doors"],
            "shapes": entry_cache[key]["shapes"],
            "triangles": entry_cache[key]["triangles"]}


# ---- spawn ------------------------------------------------------------------ ------------------------------------------------------------------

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


def find_spawn(esm: esm_mod.EsmFile, cells, override: str | None,
               door_cell: str | None = None):
    if override:
        return convert_area.parse_spawn(override)
    if door_cell:
        found = door_spawn(esm, door_cell)
        if found is not None:
            return found
        print(f"warning: --spawn-door {door_cell}: no door with XTEL found")
    for cell in cells:
        for ref in esm.refs(cell):
            form = esm.form(ref.base_id)
            edid = (form.edid or "").lower() if form else ""
            if "playerstart" in edid:
                return [ref.x, ref.y, ref.z + 32.0], ref.rz
    for cell in cells:
        land = esm.land(cell)
        if land is not None and land.has_heights:
            x = (cell.grid_x + 0.5) * CELL_SIZE
            y = (cell.grid_y + 0.5) * CELL_SIZE
            return [x, y, land.heights[16 * GRID + 16] + 32.0], 0.0
    if cells:
        cell = cells[0]
        return [(cell.grid_x + 0.5) * CELL_SIZE,
                (cell.grid_y + 0.5) * CELL_SIZE, 0.0], 0.0
    return [0.0, 0.0, 0.0], 0.0


# ---- caching ----------------------------------------------------------------

def load_json(path: str):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def save_json(path: str, data) -> None:
    """Write JSON through a sibling ``.tmp`` and an atomic replace.

    A crash in the middle of a journal/cache write must not leave a truncated
    file behind: the runtime never publishes ``.tmp`` and the next run either
    sees the previous complete version or the new one.
    """
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def file_fingerprint(path: str) -> dict:
    """Size + SHA-256 of a published output; used by the resume checks."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return {"size": os.path.getsize(path), "sha256": digest.hexdigest()}


def fingerprint_matches(entry: dict | None, path: str) -> bool:
    if not entry or not os.path.isfile(path):
        return False
    try:
        current = file_fingerprint(path)
    except OSError:
        return False
    return (entry.get("size") == current["size"] and
            entry.get("sha256") == current["sha256"])


class Journal:
    """Append-only unit journal, rewritten atomically after every unit.

    ``_journal.json`` survives a crash: states are ``planned``, ``running``,
    ``validated`` and ``failed``.  A unit is only ever marked ``validated``
    after its files exist with the recorded size and SHA-256.
    """

    def __init__(self, path: str, signature: str):
        self.path = path
        self.data = load_json(path) or {}
        if (self.data.get("signature") != signature
                or self.data.get("version") != 1):
            self.data = {"version": 1, "signature": signature, "units": {}}
        self.data.setdefault("units", {})

    def unit(self, key: str) -> dict:
        return self.data["units"].setdefault(key, {"state": "planned"})

    def start(self, key: str) -> None:
        self.data["units"][key] = {"state": "running"}
        self.flush()

    def validate(self, key: str, files: list[str], **extra) -> None:
        entry = {"state": "validated", **extra, "files": {}}
        for path in files:
            if os.path.isfile(path):
                entry["files"][os.path.basename(path)] = \
                    file_fingerprint(path)
        self.data["units"][key] = entry
        self.flush()

    def fail(self, key: str, reason: str) -> None:
        self.data["units"][key] = {"state": "failed", "reason": reason}
        self.flush()

    def skip(self, key: str, reason: str) -> None:
        """A unit that legitimately produces no file (e.g. an empty horizon)."""
        self.data["units"][key] = {"state": "skipped", "reason": reason}
        self.flush()

    def state(self, key: str) -> str:
        return self.data["units"].get(key, {}).get("state", "planned")

    def is_valid(self, key: str, files: list[str]) -> bool:
        entry = self.data["units"].get(key)
        if not entry or entry.get("state") != "validated":
            return False
        recorded = entry.get("files", {})
        for path in files:
            if not fingerprint_matches(recorded.get(os.path.basename(path)),
                                       path):
                return False
        return True

    def pending(self) -> list[str]:
        return sorted(key for key, unit in self.data["units"].items()
                      if unit.get("state") not in ("validated", "skipped"))

    def done(self, key: str, files: list[str]) -> bool:
        """True when the unit needs no further work (valid or skipped)."""
        if self.state(key) == "skipped":
            return True
        return self.is_valid(key, files)

    def flush(self) -> None:
        save_json(self.path, self.data)


def conversion_signature(esm_path: str, args) -> str:
    """Cache identity: every input and flag that changes the bytes.

    A previous revision only covered the geometry knobs, so toggling
    ``--dynamic-visuals``/``--no-doors``/``--no-items`` or switching region
    reused stale cells.  The tool format version is part of the signature too.
    """
    st = os.stat(esm_path)
    return json.dumps({
        # 25: verified reference rotation, root replacement, XPRM/deleted,
        # XESP precedence and ARMO/WEAP world models.  Geometry from 24 is
        # not compatible: the same source produces different vertices.
        "format": 25,
        "tool": "convert_world/2026-11-14-parity",
        "transform_resolver": "ref-transform/2",
        "root_policy": "replace_root",
        "state_policy": "ref-state/2",
        "world_model_policy": "armo-mod2+weap-mod4",
        "primitive_policy": "xprm-no-model+collisionmarker",
        "esm": [os.path.abspath(esm_path), st.st_size, int(st.st_mtime)],
        "world": getattr(args, "world", None),
        "region": getattr(args, "region", None),
        "spawn": getattr(args, "spawn", None),
        "spawn_door": getattr(args, "spawn_door", None),
        "bake_terrain": args.bake_terrain,
        "terrain_bake_size": args.terrain_bake_size,
        "terrain_tiling": args.terrain_tiling,
        "terrain_texture_size": args.terrain_texture_size,
        "max_texture": args.max_texture,
        "max_normal": args.max_normal,
        "max_detail": args.max_detail,
        "max_refs": getattr(args, "max_refs", 0),
        "max_cells": getattr(args, "max_cells", 0),
        "max_model_triangles": args.max_model_triangles,
        "max_cell_triangles": args.max_cell_triangles,
        "mesh_bin": getattr(args, "mesh_bin", 0.0),
        "decimate": getattr(args, "decimate", 0.0),
        "cell_lod": not getattr(args, "no_cell_lod", False),
        "lod_drop_size": getattr(args, "lod_drop_size", 96.0),
        "lod_decimate": getattr(args, "lod_decimate", 0.35),
        "lod_max_batch_triangles": getattr(
            args, "lod_max_batch_triangles", 8192),
        "cell_far": not getattr(args, "no_cell_far", False),
        "far_decimate": getattr(args, "far_decimate", 0.12),
        "far_drop_size": getattr(args, "far_drop_size", 320.0),
        "far_max_triangles": getattr(args, "far_max_triangles", 9000),
        "lod_rings": getattr(args, "lod_rings", 1),
        "lod_max_blocks": getattr(args, "lod_max_blocks", 0),
        "lod_max_texture": getattr(args, "lod_max_texture", 64),
        "lod_z_offset": getattr(args, "lod_z_offset", 64.0),
        "lod_clip_near": getattr(args, "lod_clip_near", False),
        "signatures": args.signatures,
        "no_land": args.no_land,
        "no_water": args.no_water,
        "no_normal_maps": args.no_normal_maps,
        "no_textures": args.no_textures,
        "no_sky_textures": getattr(args, "no_sky_textures", False),
        "no_collision": getattr(args, "no_collision", False),
        "no_doors": getattr(args, "no_doors", False),
        "no_dynamic": getattr(args, "no_dynamic", False),
        "dynamic_visuals": getattr(args, "dynamic_visuals", False),
        "no_npcs": getattr(args, "no_npcs", False),
        "interiors": not getattr(args, "no_interiors", False),
        "interior_max_texture": getattr(args, "interior_max_texture", 128),
        "interior_max_normal": getattr(args, "interior_max_normal", 64),
        "items": not getattr(args, "no_items", False),
        "characters": not getattr(args, "no_characters", False),
        "character_max_texture": getattr(args, "character_max_texture", 128),
        "character_triangles": getattr(args, "character_triangles", 900),
        "character_mode": getattr(args, "character_mode", "preserve"),
    }, sort_keys=True)


def _texture_cache_key(attr: str, raw: str, opaque: bool,
                       fill_padding: bool = False) -> str:
    return (f"{attr}|{'o' if opaque else 'a'}"
            f"{'p' if fill_padding else '-'}|{raw}")


def load_texture_cache(path: str, settings: dict, out: str) -> dict:
    data = load_json(path)
    if not data or data.get("settings") != settings:
        return {}
    cache = {}
    for key, info in data.get("textures", {}).items():
        parts = key.split("|", 2)
        if len(parts) != 3:
            continue
        attr, mode, raw = parts
        rel = info.get("output")
        if rel and os.path.isfile(os.path.join(out, *rel.split("/"))):
            cache[(attr, raw, mode.startswith("o"), mode.endswith("p"))] = info
    return cache


def save_texture_cache(path: str, cache: dict, settings: dict) -> None:
    textures = {}
    for (attr, raw, opaque, fill_padding), info in cache.items():
        textures[_texture_cache_key(attr, raw, bool(opaque),
                                    bool(fill_padding))] = info
    save_json(path, {"settings": settings, "textures": textures})


def convert_sky_textures(game: GameFiles, out: str, max_side: int) -> list[dict]:
    """Convert the fixed WastelandNV sky planes once per catalog."""
    tex3ds = convert_textures.find_tex3ds()
    results = []
    for rel in SKY_TEXTURES:
        target = os.path.join(out, *rel.replace(".dds", ".t3x").split("/"))
        if os.path.isfile(target):
            results.append({"source": rel, "output": rel.replace(".dds", ".t3x"),
                            "cached": True})
            continue
        source = game.read_texture_source(rel)
        if source is None:
            results.append({"source": rel, "error": "not found"})
            continue
        try:
            info = convert_textures.convert_one(
                source, out, max_side, "auto-etc1", True, False, tex3ds, [])
            info["cached"] = False
            results.append(info)
            print(f"sky texture {rel}: {info['width']}x{info['height']} -> "
                  f"{info['output']} ({info['output_size']} bytes)")
        except Exception as exc:
            results.append({"source": rel,
                            "error": f"{type(exc).__name__}: {exc}"})
    return results


# ---- reports -----------------------------------------------------------------

REF_KINDS = ("static", "door", "actor", "marker", "container", "item",
             "primitive", "no-model", "missing-form")


def classify_ref(esm: esm_mod.EsmFile, ref) -> str:
    """Coarse inventory class for coverage reporting.

    These are the categories the converter treats differently, not a full
    record taxonomy: a ``static`` must end up as geometry, a ``door`` as an
    edge, an ``actor`` as an NPC/character, and ``no-model``/``marker`` are
    legitimately invisible.
    """
    if getattr(ref, "primitive", None) is not None:
        return "primitive"
    form = esm.form(ref.base_id)
    if form is None:
        return "missing-form"
    if form.is_actor:
        return "actor"
    edid = (form.edid or "").lower()
    if edid.startswith("marker") or "audiomarker" in edid:
        return "marker"
    if form.signature == "DOOR":
        return "door"
    if not (getattr(form, "render_model", None) or
            getattr(form, "world_model", None) or form.model):
        return "no-model"
    if form.signature == "CONT":
        return "container"
    if form.signature in ("MISC", "WEAP", "ARMO", "AMMO", "ALCH", "BOOK",
                          "KEYM", "NOTE", "INGR", "SLPD", "IMOD"):
        return "item"
    return "static"


def read_cell_report(path: str) -> dict | None:
    data = load_json(path)
    if not isinstance(data, dict):
        return None
    return {
        "refs_total": data.get("refs_total"),
        "refs_used": data.get("refs_used"),
        "skipped_refs": data.get("skipped_refs"),
        "skipped_meshes": data.get("skipped_meshes"),
        "triangles": (data.get("scene") or {}).get("triangles"),
        "missing_textures": data.get("missing_textures"),
        "missing_normals": data.get("missing_normals"),
        "unsupported_properties": data.get("unsupported_properties"),
        "budget_ok": (data.get("budget") or {}).get("ok"),
        "decimation": data.get("decimation"),
    }


def build_coverage_report(esm, useful, refs_by_cell, ref_stats, index,
                          reachable, door_graph, journal, args, out: str,
                          ref_outcomes: dict) -> dict:
    """Reference inventory vs. what the output actually represents."""
    budget_knobs = {
        "max_refs": getattr(args, "max_refs", 0),
        "max_model_triangles": getattr(args, "max_model_triangles", 0),
        "max_cell_triangles": getattr(args, "max_cell_triangles", 0),
        "signatures": getattr(args, "signatures", None),
    }
    cells = []
    totals = collections.Counter()
    unexpected: list[dict] = []
    unindexed: collections.Counter = collections.Counter()
    for cell, refs in useful:
        kinds = collections.Counter()
        disabled = 0
        for ref in refs:
            kind = classify_ref(esm, ref)
            kinds[kind] += 1
            if kind == "missing-form":
                unindexed[ref.base_id] += 1
            if getattr(ref, "flags", 0) & 0x800:
                disabled += 1
        for name, count in kinds.items():
            totals[name] += count
        totals["refs"] += len(refs)
        totals["actors"] += len(cell.actors)
        totals["disabled"] += disabled
        key = cell_key(cell.grid_x, cell.grid_y)
        outputs = read_cell_report(
            os.path.join(out, "cells", key + ".json"))
        if outputs:
            skipped_total = 0
            for name, count in (outputs.get("skipped_refs") or {}).items():
                count = int(count or 0)
                skipped_total += count
                totals["skipped:" + name] += count
                if name in ("limit", "model budget", "cell budget",
                            "signature", "outside radius") and count:
                    unexpected.append({"cell": key, "reason": name,
                                       "count": count})
            reported = int(outputs.get("refs_total") or 0)
            used = int(outputs.get("refs_used") or 0)
            totals["reported_refs"] += reported
            totals["represented_refs"] += used
            # Arithmetic residual of the published report: model present, but
            # no mesh survived conversion.  Newer reports count this as
            # ``no renderable mesh`` inside skipped_refs, which makes the
            # residual zero instead of double counting.
            residual = max(0, reported - used - skipped_total)
            totals["skipped:no renderable mesh"] += residual
        cells.append({
            "gx": cell.grid_x,
            "gy": cell.grid_y,
            "form_id": _hex(cell.form_id),
            "edid": cell.edid or "",
            "refs": len(refs),
            "kinds": dict(kinds),
            "actors": len(cell.actors),
            "disabled": disabled,
            "land": cell.has_grid and esm.land(cell) is not None,
            "water": cell.water_height is not None,
            "in_index": any(c.gx == cell.grid_x and c.gy == cell.grid_y
                            for c in index.cells),
            "report": outputs,
            "journal": journal.state(f"cell:{key}"),
        })
    full_detail = (not budget_knobs["max_refs"] and
                   not budget_knobs["max_model_triangles"] and
                   not budget_knobs["max_cell_triangles"] and
                   not budget_knobs["signatures"])
    interiors = []
    for form_id in sorted(reachable):
        cell = esm.cell_by_formid(form_id)
        if cell is None:
            continue
        entries = collections.Counter()
        for ref in esm.refs(cell):
            entries[classify_ref(esm, ref)] += 1
        outputs = read_cell_report(
            os.path.join(out, "interiors", f"{form_id:08X}.json"))
        if outputs:
            skipped_total = 0
            for name, count in (outputs.get("skipped_refs") or {}).items():
                count = int(count or 0)
                skipped_total += count
                totals["interior_skipped:" + name] += count
                if name in ("limit", "model budget", "cell budget",
                            "signature", "outside radius") and count:
                    unexpected.append({"interior": f"0x{form_id:08X}",
                                       "reason": name, "count": count})
            reported = int(outputs.get("refs_total") or 0)
            used = int(outputs.get("refs_used") or 0)
            totals["interior_reported_refs"] += reported
            totals["interior_represented_refs"] += used
            totals["interior_skipped:no renderable mesh"] += max(
                0, reported - used - skipped_total)
        interiors.append({
            "form_id": _hex(form_id),
            "edid": cell.edid or "",
            "refs": len(esm.refs(cell)),
            "kinds": dict(entries),
            "actors": len(cell.actors),
            "report": outputs,
        })
    return {
        "world": getattr(args, "world", None),
        "region": getattr(args, "region", None),
        "budget_knobs": budget_knobs,
        "full_detail": full_detail,
        "ref_assignment": ref_stats,
        "cells_in_index": len(index.cells),
        "cells": cells,
        "totals": dict(totals),
        "converter_skips": ref_outcomes,
        "unexpected_skips": unexpected,
        "unindexed_base_ids": [
            {"base_id": _hex(base), "refs": count}
            for base, count in unindexed.most_common()],
        "interiors": interiors,
        "door_edges": len(door_graph["edges"]),
        "boundary_edges": len(door_graph["boundary"]),
        "unresolved_edges": len(door_graph["unresolved"]),
    }


def interiors_report(esm, reachable, door_graph, interior_report) -> list:
    built = {info.get("form_id"): info for info in interior_report}
    edges = door_graph["edges"]
    result = []
    for form_id, entry in sorted(reachable.items()):
        cell = esm.cell_by_formid(form_id)
        fid = _hex(form_id)
        built_info = built.get(fid, {})
        incoming = [e for e in edges if e["dest_form_id"] == form_id]
        outgoing = [e for e in edges if e["source_cell"] == fid]
        boundary = [e for e in door_graph["boundary"]
                    if e["source_cell"] == fid]
        result.append({
            "form_id": fid,
            "edid": cell.edid if cell else "",
            "refs": len(esm.refs(cell)) if cell else 0,
            "actors": len(cell.actors) if cell else 0,
            "entered_via": entry.get("via", []),
            "spawn": list(entry.get("pos", ())),
            "spawn_yaw": entry.get("yaw"),
            "incoming_doors": len(incoming),
            "outgoing_doors": len(outgoing),
            "outgoing_edges": outgoing,
            "boundary_exits": boundary,
            "converted": bool(built_info),
            "cached": built_info.get("cached"),
            "scene": built_info.get("scene"),
            "game": built_info.get("game"),
        })
    return result


# ---- main -------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    global GAME
    ap = argparse.ArgumentParser(
        description="Convert a whole exterior worldspace into per-cell scenes "
                    "(stage 5 M5).")
    ap.add_argument("--game", required=True,
                    help="game root (contains Data/) or the Data folder")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--esm", default=None,
                    help="master file (default: <game>/Data/FalloutNV.esm)")
    ap.add_argument("--world", default=None,
                    help="worldspace EDID/FormID (default: inferred)")
    ap.add_argument("--region", default=None,
                    help="cell-grid rectangle x0,y0,x1,y1 (inclusive); "
                         "default: the whole worldspace")
    ap.add_argument("--max-cells", type=int, default=0,
                    help="stop after this many cells (0 = all)")
    ap.add_argument("--max-texture", type=int, default=64,
                    help="largest diffuse texture side (default 64)")
    ap.add_argument("--max-normal", type=int, default=32,
                    help="largest normal-map side (default 32)")
    ap.add_argument("--max-refs", type=int, default=0,
                    help="per-cell reference cap (0 = all)")
    ap.add_argument("--max-model-triangles", type=int, default=40000,
                    help="skip single models above this triangle count "
                         "(default 40000)")
    ap.add_argument("--max-cell-triangles", type=int, default=20000,
                    help="stop adding references after this many model "
                         "triangles per cell (default 20000)")
    ap.add_argument("--signatures", default=None,
                    help="comma-separated base-form signatures (default: any "
                         "form with a model)")
    ap.add_argument("--spawn", default=None,
                    help="world spawn x,y,z[,yaw_deg] (feet position)")
    ap.add_argument("--spawn-door", default=None, metavar="CELL_EDID",
                    help="spawn at the XTEL landing position of the first "
                         "door of this interior cell (e.g. GSDocMitchellHouse)")
    ap.add_argument("--no-land", action="store_true",
                    help="do not add terrain meshes or terrain heights")
    ap.add_argument("--land-uv", type=float, default=16.0,
                    help="legacy single-texture terrain repeats (only used "
                         "with --no-bake-terrain)")
    ap.add_argument("--bake-terrain", dest="bake_terrain",
                    action="store_true", default=True,
                    help="composite LAND base/alpha layers into one per-cell "
                         "texture (default)")
    ap.add_argument("--no-bake-terrain", dest="bake_terrain",
                    action="store_false",
                    help="use only the first base texture, tiled")
    ap.add_argument("--terrain-bake-size", type=int, default=128,
                    help="baked terrain texture side in pixels (default 128; "
                         "512 costs 170 KiB per cell and misses the "
                         "slow-texture budget on hardware)")
    ap.add_argument("--terrain-tiling", type=float, default=2.0,
                    help="texture repeats per cell quadrant (default 2.0)")
    ap.add_argument("--terrain-texture-size", type=int, default=128,
                    help="source LAND texture side while baking (default 128)")
    ap.add_argument("--max-detail", type=int, default=256,
                    help="largest terrain detail-map side (default 256)")
    ap.add_argument("--keep-terrain-tga", action="store_true",
                    help="keep baked terrain TGAs for inspection")
    ap.add_argument("--no-water", action="store_true",
                    help="do not add XCLW water planes")
    ap.add_argument("--water-uv", type=float, default=4.0)
    ap.add_argument("--water-alpha", type=float, default=None)
    ap.add_argument("--no-normal-maps", action="store_true")
    ap.add_argument("--no-textures", action="store_true")
    ap.add_argument("--no-sky-textures", action="store_true",
                    help="do not convert textures/sky/nv_wastelanduppersky")
    ap.add_argument("--sky-texture-size", type=int, default=512,
                    help="largest sky plane side (default 512)")
    ap.add_argument("--no-collision", action="store_true",
                    help="do not write bhk collision shapes")
    ap.add_argument("--no-doors", action="store_true",
                    help="do not write REFR.XTEL door links")
    ap.add_argument("--no-dynamic", action="store_true",
                    help="do not write G5M v3 dynamic physics objects")
    ap.add_argument("--dynamic-visuals", action="store_true",
                    help="write props/<base>.f3m for dynamic references and "
                         "remove their static visual/collision copies")
    ap.add_argument("--no-items", action="store_true",
                    help="do not extract loose items, container contents or "
                         "NPC inventories (G5M v5 sections)")
    ap.add_argument("--no-npcs", action="store_true",
                    help="do not write G5M v4 NPC records")
    ap.add_argument("--no-characters", action="store_true",
                    help="do not write C3M character assets for the actors")
    ap.add_argument("--character-max-texture", type=int, default=128,
                    help="largest character texture side (default 128)")
    ap.add_argument("--character-triangles", type=int, default=900,
                    help="triangle budget per character asset in experimental "
                         "mode (default 900)")
    ap.add_argument("--character-mode", choices=character.BUILD_MODES,
                    default=character.BUILD_MODE_PRESERVE,
                    help="preserve source geometry (default) or opt into "
                         "experimental vertex clustering")
    ap.add_argument("--no-interiors", action="store_true",
                    help="do not convert interior cells reachable from the "
                         "region's doors")
    ap.add_argument("--interior-max-texture", type=int, default=128,
                    help="largest interior diffuse texture side (default 128)")
    ap.add_argument("--interior-max-normal", type=int, default=64,
                    help="largest interior normal-map side (default 64)")
    ap.add_argument("--no-lod", action="store_true",
                    help="do not build baked level-4 terrain LOD")
    ap.add_argument("--lod-rings", type=int, default=1,
                    help="LOD block rings around the converted cells (default 1)")
    ap.add_argument("--lod-max-blocks", type=int, default=0,
                    help="at most this many LOD blocks (0 = all)")
    ap.add_argument("--lod-max-texture", type=int, default=64)
    ap.add_argument("--mesh-bin", type=float, default=0.0,
                    help="split merged props into bins of this many world "
                         "units (0 = keep one batch per material)")
    ap.add_argument("--decimate", type=float, default=0.0,
                    help="keep this fraction of each prop's triangles "
                         "(0 = off; 0.45 keeps 45%%)")
    ap.add_argument("--no-cell-lod", action="store_true",
                    help="do not write the authored *_lod.nif ring variant")
    ap.add_argument("--lod-drop-size", type=float, default=96.0,
                    help="ring LOD cells skip props smaller than this "
                         "(world units; 0 keeps everything)")
    ap.add_argument("--no-cell-far", action="store_true",
                    help="do not write the decimated horizon variant "
                         "(cells/<gx>_<gy>.far.f3m)")
    ap.add_argument("--far-decimate", type=float, default=0.12,
                    help="keep this fraction of each horizon prop's triangles "
                         "(default 0.12)")
    ap.add_argument("--far-drop-size", type=float, default=320.0,
                    help="horizon cells skip props smaller than this "
                         "(world units; default 320)")
    ap.add_argument("--far-max-triangles", type=int, default=9000,
                    help="per-cell triangle budget for the horizon variant "
                         "(default 9000)")
    ap.add_argument("--lod-z-offset", type=float, default=64.0,
                    help="lower LOD by this much so resident high-res terrain "
                         "always wins the depth test (default 64)")
    ap.add_argument("--lod-clip-near", action="store_true",
                    help="clip LOD under converted cells (old behaviour). "
                         "Do not use with streaming: cells that are not "
                         "resident yet would become holes in the terrain.")
    ap.add_argument("--cell-reports", action="store_true",
                    help="write cells/<gx>_<gy>.json as well")
    ap.add_argument("--no-resolved-manifest", action="store_true",
                    help="do not write resolved-scene.jsonl")
    ap.add_argument("--manifest-only", action="store_true",
                    help="write resolved-scene.jsonl and exit without "
                         "rebuilding cells")
    ap.add_argument("--lod-decimate", type=float, default=0.35,
                    help="simplify props without an authored _lod.nif in the "
                         "ring LOD variant (1 = keep source; default 0.35)")
    ap.add_argument("--lod-max-batch-triangles", type=int, default=8192,
                    help="per-material ceiling for ring LOD batches (0 = ratio "
                         "only; default 8192)")
    ap.add_argument("--model-cache", type=int, default=512,
                    help="keep at most this many parsed NIF scenes in RAM "
                         "(default 512)")
    ap.add_argument("--rebuild", action="store_true",
                    help="reconvert cells even if the cache matches")
    ap.add_argument("--no-reuse-textures", action="store_true",
                    help="reconvert t3x textures even if _textures.json matches")
    ap.add_argument("--dry-run", action="store_true",
                    help="list cells and exit without writing")
    ap.add_argument("--inventory", default=None, metavar="PATH",
                    help="write the recursive scope inventory (cells, "
                         "references, door graph, interiors) to PATH and exit "
                         "without converting anything")
    args = ap.parse_args(argv)

    game_dir = host_path(args.game)
    out = host_path(args.out)
    esm_path = host_path(args.esm) if args.esm else os.path.join(
        game_dir, "Data", "FalloutNV.esm")
    if not os.path.isfile(esm_path):
        ap.error(f"ESM not found: {esm_path}")
    region = parse_region(args.region)

    print(f"ESM: {esm_path}")
    esm = esm_mod.EsmFile(esm_path)
    world_id = esm.find_world(args.world) if args.world else None
    if args.world and world_id is None:
        ap.error(f"worldspace {args.world!r} not found")
    if world_id is None:
        world_id = esm.world_by_edid("WastelandNV")
    if world_id is None:
        counts: dict[int, int] = {}
        for cell in esm.exterior_cells():
            if cell.world_id is not None:
                counts[cell.world_id] = counts.get(cell.world_id, 0) + 1
        world_id = max(counts, key=counts.get) if counts else None
        if world_id is None:
            ap.error("ESM has no worldspaces")

    all_cells = sorted(esm.exterior_cells(world_id),
                       key=lambda c: (c.grid_y, c.grid_x))
    cells = all_cells
    if region:
        x0, y0, x1, y1 = region
        cells = [c for c in cells
                 if x0 <= c.grid_x <= x1 and y0 <= c.grid_y <= y1]
    if args.max_cells and len(cells) > args.max_cells:
        cells = cells[:args.max_cells]
    if not cells:
        ap.error("no exterior cells in the selected region")
    world_name = esm.worlds.get(world_id, f"0x{world_id:08X}")
    print(f"world: {world_name} (0x{world_id:08X}), cells: {len(cells)}")
    if region:
        print(f"region: {region[0]},{region[1]} .. {region[2]},{region[3]}")

    # Count what will actually produce files (terrain, water or a model).
    # References are assigned by *position* first, so persistent doors and
    # actors filed in the pseudo-cell reach the grid cell they stand in.  The
    # same index feeds geometry, collision, doors, NPCs, items and the interior
    # walk; there is no second, coordinate-only path that could disagree.
    refs_by_cell, ref_stats = build_cell_refs(esm, cells)
    # Keep the unfiltered assignment: the manifest must still describe the
    # logical identity and placement of a reference the game starts disabled.
    assigned_by_cell = {cell_id: list(refs)
                        for cell_id, refs in refs_by_cell.items()}
    print(f"references: {ref_stats['assigned']} assigned to {len(cells)} cells "
          f"({ref_stats['reassigned']} re-homed from a persistent group, "
          f"{ref_stats['outside_region']} outside the region)")
    # Resolve the supported initial enable state once, before any layer is
    # built.  Visuals, collision, doors and pickups all read this same list,
    # so a reference the game starts disabled cannot leave an invisible wall
    # or a door that teleports into a closed room.  Unsupported chains are
    # kept and reported instead of guessed at.
    refs_by_cell, ref_states = ref_state.filter_cells(esm, refs_by_cell)
    if ref_states.disabled or ref_states.unsupported:
        print(f"reference state: {len(ref_states.disabled)} disabled, "
              f"{len(ref_states.unsupported)} unresolved (kept)")
    simple_refs = [(cell, refs_by_cell.get(cell.form_id, ())) for cell in cells]
    useful = [(cell, refs) for cell, refs in simple_refs
              if refs or esm.land(cell) is not None or
              cell.water_height is not None]
    skipped_empty = len(cells) - len(useful)
    print(f"cells with content: {len(useful)} (empty skipped: {skipped_empty})")
    if args.inventory:
        graph: dict = {}
        reachable = collect_interiors(
            esm, cells, refs_by_cell=refs_by_cell, graph=graph)
        kinds = collections.Counter()
        actors = 0
        disabled = 0
        for cell, refs in useful:
            actors += len(cell.actors)
            for ref in refs:
                kinds[classify_ref(esm, ref)] += 1
                if getattr(ref, "flags", 0) & 0x800:
                    disabled += 1
        inventory = {
            "world": world_name,
            "world_id": f"0x{world_id:08X}",
            "esm": os.path.abspath(esm_path),
            "esm_size": os.path.getsize(esm_path),
            "region": region,
            "grid_positions": len(cells),
            "populated_grid_positions": len(useful),
            "cells": [
                {"gx": cell.grid_x, "gy": cell.grid_y,
                 "form_id": f"0x{cell.form_id:08X}",
                 "edid": cell.edid or "", "refs": len(refs),
                 "actors": len(cell.actors),
                 "land": cell.has_grid and esm.land(cell) is not None,
                 "water": cell.water_height is not None}
                for cell, refs in useful],
            "refs": dict(kinds),
            "refs_assigned": ref_stats["assigned"],
            "refs_reassigned_from_persistent": ref_stats["reassigned"],
            "refs_outside_region": ref_stats["outside_region"],
            "actors": actors,
            "initially_disabled": disabled,
            "interiors": [
                {"form_id": _hex(form_id),
                 "edid": (esm.cell_by_formid(form_id).edid or ""),
                 "refs": len(esm.refs(form_id)),
                 "actors": len(esm.cell_by_formid(form_id).actors),
                 "entered_via": entry.get("via", []),
                 "spawn": list(entry.get("pos", ()))}
                for form_id, entry in sorted(reachable.items())],
            "door_graph": graph,
        }
        save_json(args.inventory, inventory)
        print(f"inventory: {len(useful)} cells, {sum(kinds.values())} refs, "
              f"{len(reachable)} interiors, {len(graph.get('edges', []))} "
              f"door edges -> {args.inventory}")
        return 0
    if args.dry_run:
        for cell, refs in useful:
            print(f"  {cell.grid_x:5d},{cell.grid_y:5d}  0x{cell.form_id:08X} "
                  f"{cell.edid or '':32} refs {len(refs)}")
        print("dry run: nothing written")
        return 0

    os.makedirs(os.path.join(out, "cells"), exist_ok=True)
    os.makedirs(os.path.join(out, "lod"), exist_ok=True)
    os.makedirs(os.path.join(out, "textures"), exist_ok=True)

    print("indexing game files")
    GAME = GameFiles(game_dir)
    for warning in GAME.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    sky_report = []
    if not args.no_sky_textures and not args.no_textures:
        sky_report = convert_sky_textures(
            GAME, out, args.sky_texture_size)

    spawn_pos, spawn_yaw = find_spawn(esm, [c for c, _r in useful],
                                      args.spawn, args.spawn_door)
    print(f"spawn: {spawn_pos} yaw {spawn_yaw:.3f}")

    sig = conversion_signature(esm_path, args)
    cache_path = os.path.join(out, CACHE_NAME)
    cache = load_json(cache_path) or {}
    if cache.get("signature") != sig:
        cache = {"signature": sig, "cells": {}}
    cell_cache = cache.setdefault("cells", {})

    settings = {"format": 9,          # opaque: ETC1 + no mips, cut-outs keep mips
                "max_texture": args.max_texture,
                "max_normal": args.max_normal,
                "no_textures": args.no_textures}
    texture_cache = {}
    if not args.no_reuse_textures:
        texture_cache = load_texture_cache(
            os.path.join(out, TEXTURE_CACHE_NAME), settings, out)
        print(f"texture cache: {len(texture_cache)} entries")

    base = base_options(args)
    base.max_texture = args.max_texture
    base.model_cache = {}
    base.texture_cache = texture_cache
    base.texture_cache_settings = settings
    edges = TerrainEdges(esm, world_id)
    if args.bake_terrain and not args.no_land:
        # One decoded-tile cache for the whole world conversion.
        args._terrain_tiles = terrain_bake.TileCache(
            GAME, args.terrain_texture_size)
    else:
        args._terrain_tiles = None

    index = world_index.WorldIndex(world_id)
    index.spawn = tuple(spawn_pos)
    index.spawn_yaw = float(spawn_yaw)
    index.texture_root = "textures/"
    index.cell_dir = "cells/"
    index.lod_dir = "lod/"

    collision_cache: dict[str, list] = {}
    shape_stats = {"shapes": 0, "triangles": 0, "dynamic": 0, "doors": 0,
                   "items": 0, "containers": 0, "npcs": 0}
    converted_cells = []
    item_cells = []
    errors: list[str] = []
    missing_textures: set[str] = set()
    missing_normals: set[str] = set()
    cache_hits = 0
    total_vertices = 0
    total_triangles = 0
    ref_outcomes: dict[str, int] = {}

    journal = Journal(os.path.join(out, "journal.json"), sig)
    door_graph: dict = {"edges": [], "boundary": [], "unresolved": [],
                        "missing": [], "direct": 0}
    # One reachable manifest for conversion, characters, items and validation.
    reachable = collect_interiors(
        esm, cells, refs_by_cell=refs_by_cell, graph=door_graph)
    interior_all_refs, interior_active_refs, interior_state_reports = \
        resolve_interior_refs(esm, reachable)
    for report in interior_state_reports.values():
        ref_states.disabled.extend(report.disabled)
        ref_states.unsupported.extend(report.unsupported)
    for form_id in sorted(reachable):
        journal.unit(f"interior:0x{form_id:08X}")

    # The resolved catalog is written before any mesh is merged.  It keeps
    # inactive logical records and names unsupported chains, so coverage can
    # be checked against the same identities the builders receive.
    manifest_stats = {}
    if not args.no_resolved_manifest:
        manifest_path = os.path.join(out, "resolved-scene.jsonl")
        records, manifest_stats = scene_manifest.build(
            esm, GAME, cells, assigned_by_cell,
            interior_refs=interior_all_refs)
        scene_manifest.write(manifest_path, records)
        print(f"resolved scene: {manifest_stats['records']} refs "
              f"({manifest_stats['active']} active, "
              f"{manifest_stats['inactive']} inactive, "
              f"{manifest_stats['unsupported']} unsupported) -> "
              f"{manifest_path}")
    if args.manifest_only:
        print("manifest only: no cells written")
        return 0

    for number, (cell, refs) in enumerate(useful, 1):
        gx, gy = cell.grid_x, cell.grid_y
        scene_path, game_path, report_path = cell_paths(out, gx, gy)
        lod_cell = lod_cell_path(out, gx, gy)
        far_cell = far_cell_path(out, gx, gy)
        key = cell_key(gx, gy)
        unit = f"cell:{key}"
        cell_sig = f"{sig}|0x{cell.form_id:08X}"
        want_lod = not args.no_cell_lod
        want_far = not args.no_cell_far
        entry = cell_cache.get(key)
        journal.unit(unit)
        # Resume is accepted only when the journal says the unit was validated
        # *and* the published files still hash to the recorded value.  An old
        # file that happens to exist with the same size is not enough.
        reuse = (not args.rebuild and entry is not None and
                 entry.get("signature") == cell_sig and
                 journal.is_valid(unit, [scene_path, game_path]))
        want_lod = want_lod and (not os.path.isfile(lod_cell) or
                                 entry is None or
                                 entry.get("lod_signature") != cell_sig or
                                 not journal.is_valid(unit + ":lod", [lod_cell]))
        want_far = want_far and (not os.path.isfile(far_cell) or
                                 entry is None or
                                 entry.get("far_signature") != cell_sig or
                                 not journal.done(unit + ":far", [far_cell]))
        print(f"[{number}/{len(useful)}] {gx:5d},{gy:5d} "
              f"0x{cell.form_id:08X} {cell.edid or ''}"
              f"{' (cached)' if reuse else ''}")

        if reuse:
            try:
                lo, hi = read_f3m_bounds(scene_path)
            except Exception as exc:
                errors.append(f"{key}: cached scene: {exc}")
                reuse = False
            else:
                cache_hits += 1
                total_vertices += entry.get("vertices", 0)
                total_triangles += entry.get("triangles", 0)
                converted_cells.append((cell, lo, hi))
                # The item catalog is rebuilt from the cells, so a cached cell
                # has to contribute its item sections too.  The same read fills
                # the report counters: a resume must describe the published
                # files, not only the work done in this process.
                try:
                    for cached_scene in game_data.read_g5m(game_path):
                        if not args.no_items:
                            item_cells.extend(cached_scene.cells)
                        for game_cell in cached_scene.cells:
                            shape_stats["shapes"] += len(game_cell.shapes)
                            shape_stats["triangles"] += sum(
                                len(shape.indices) // 3
                                for shape in game_cell.shapes)
                            shape_stats["dynamic"] += len(game_cell.dynamics)
                            shape_stats["doors"] += len(game_cell.doors)
                            shape_stats["items"] = (
                                shape_stats.get("items", 0)
                                + len(game_cell.items))
                            shape_stats["containers"] = (
                                shape_stats.get("containers", 0)
                                + len(game_cell.containers))
                            shape_stats["npcs"] = (
                                shape_stats.get("npcs", 0)
                                + len(game_cell.npcs))
                            shape_stats["npc_items"] = (
                                shape_stats.get("npc_items", 0)
                                + sum(1 for npc in game_cell.npcs
                                      if npc.items))
                except Exception as exc:
                    errors.append(f"{key}: cached game data: {exc}")
        if not reuse:
            journal.start(unit)
            opts = cell_options(args, base, out, gx, gy, edges)
            opts.out_dir = out
            opts.refs_override = refs
            buffer = io.StringIO()
            try:
                with contextlib.redirect_stdout(buffer):
                    result = convert_cell.convert_cell_core(
                        esm, GAME, cell, out, esm_path, opts)
            except convert_cell.CellConversionError as exc:
                errors.append(f"{key}: {exc}")
                print(f"    skipped: {exc}")
                journal.fail(unit, str(exc))
                continue
            except Exception as exc:
                errors.append(f"{key}: {type(exc).__name__}: {exc}")
                print(f"    failed: {type(exc).__name__}: {exc}")
                journal.fail(unit, f"{type(exc).__name__}: {exc}")
                continue
            if os.environ.get("FNV_CONVERT_VERBOSE"):
                print(buffer.getvalue())
            report = result.report
            lo = report["bounds_min"]
            hi = report["bounds_max"]
            stats = report.get("scene", {})
            total_vertices += stats.get("vertices", 0)
            total_triangles += stats.get("triangles", 0)
            missing_textures.update(report.get("missing_textures", []))
            missing_normals.update(report.get("missing_normals", []))
            for name, count in (report.get("skipped_refs") or {}).items():
                ref_outcomes[name] = ref_outcomes.get(name, 0) + int(count or 0)
            ref_outcomes["used_refs"] = (ref_outcomes.get("used_refs", 0)
                                         + int(report.get("refs_used") or 0))
            ref_outcomes["refs_total"] = (ref_outcomes.get("refs_total", 0)
                                          + int(report.get("refs_total") or 0))
            for error in report.get("errors", []):
                errors.append(f"{key}: {error}")

            visible_models = {
                (m.get("model") or "").replace("\\", "/").lower()
                for m in (result.report.get("models") or [])
            }
            scene = build_cell_game(
                esm, result, cell, spawn_pos, spawn_yaw,
                refs, collision_cache, GAME,
                args.no_collision, args.no_doors, shape_stats,
                args.no_dynamic, args.no_npcs, args.no_items,
                visible_models=visible_models)
            game_data.write_g5m(game_path, [scene], atomic=True)
            item_cells.extend(scene.cells)
            converted_cells.append((cell, lo, hi))
            cell_cache[key] = {"signature": cell_sig,
                               "lod_signature": None,
                               "far_signature": None,
                               "bounds_min": lo,
                               "bounds_max": hi,
                               "vertices": stats.get("vertices", 0),
                               "triangles": stats.get("triangles", 0)}
            journal.validate(unit, [scene_path, game_path],
                             refs=len(refs),
                             doors=sum(len(c.doors) for c in scene.cells),
                             npcs=sum(len(c.npcs) for c in scene.cells),
                             triangles=stats.get("triangles", 0))
            # Publish the cell cache after every finished cell: a crash keeps
            # the completed work instead of rolling back to the last run.
            save_json(cache_path, cache)
            if args.model_cache > 0:
                models = base.model_cache
                while len(models) > args.model_cache:
                    models.pop(next(iter(models)))

        if want_lod or want_far:
            vopts = cell_options(args, base, out, gx, gy, edges)
            vopts.out_dir = out
            vopts.refs_override = refs
            if want_lod:
                write_cell_lod(esm, GAME, cell, out, esm_path, args, base,
                               vopts, scene_path, lod_cell)
                cell_cache.setdefault(key, {})["lod_signature"] = cell_sig
                journal.validate(unit + ":lod", [lod_cell])
            if want_far:
                if write_cell_far(esm, GAME, cell, out, esm_path, args, base,
                                  vopts, far_cell):
                    cell_cache.setdefault(key, {})["far_signature"] = cell_sig
                    journal.validate(unit + ":far", [far_cell])
                else:
                    # A horizon cell with no prop large enough to keep is not a
                    # failure: the runtime falls back to the baked LOD carpet.
                    journal.skip(unit + ":far", "no geometry survived")

        flags = world_index.CELL_HAS_SCENE | world_index.CELL_HAS_GAME
        if cell.has_grid and esm.land(cell) is not None and not args.no_land:
            flags |= world_index.CELL_HAS_LAND
        if cell.water_height is not None and not args.no_water:
            flags |= world_index.CELL_HAS_WATER
        index.cells.append(world_index.WorldCell(
            gx, gy, lo, hi, flags))
        save_json(cache_path, cache)

    # ---- interiors ----------------------------------------------------------
    interior_report = []
    if not args.no_interiors and not args.no_doors:
        if reachable:
            os.makedirs(os.path.join(out, "interiors"), exist_ok=True)
            print(f"interiors: {len(reachable)} reachable cells "
                  f"({len(door_graph['edges'])} door edges)")
            for number, (form_id, entry) in enumerate(
                    sorted(reachable.items()), 1):
                cell = esm.cell_by_formid(form_id)
                if cell is None:
                    errors.append(f"interior 0x{form_id:08X}: cell not found")
                    journal.fail(f"interior:0x{form_id:08X}", "cell not found")
                    continue
                isig = f"{sig}|interior|0x{form_id:08X}"
                unit = f"interior:0x{form_id:08X}"
                iscene, igame = interior_paths(out, form_id)
                if not journal.is_valid(unit, [iscene, igame]):
                    journal.start(unit)
                try:
                    info = convert_interior_cell(
                        esm, GAME, cell, out, esm_path, args, base, entry,
                        cache, isig, item_cells, journal=journal, unit=unit,
                        active_refs=interior_active_refs.get(form_id),
                        state_report=interior_state_reports.get(form_id))
                except Exception as exc:
                    errors.append(f"interior 0x{form_id:08X}: "
                                  f"{type(exc).__name__}: {exc}")
                    journal.fail(unit, f"{type(exc).__name__}: {exc}")
                    print(f"  [{number}/{len(reachable)}] 0x{form_id:08X} "
                          f"{cell.edid}: failed {type(exc).__name__}: {exc}")
                    continue
                interior_report.append(info)
                if not info["cached"]:
                    journal.validate(unit, [iscene, igame], edid=cell.edid,
                                     cached=False)
                print(f"  [{number}/{len(reachable)}] 0x{form_id:08X} "
                      f"{cell.edid}: {'cached' if info['cached'] else 'wrote'}"
                      f"{'' if info['cached'] else ' %d doors, %d shapes' % (info['doors'], info['shapes'])}")

    # ---- characters ---------------------------------------------------------
    # Every actor the converted cells place needs a skinned body.  This runs
    # after the interiors so their actors are covered too.
    character_stats: dict = {}
    character_links: list = []
    if not args.no_characters and not args.no_npcs:
        # Only actors the supported initial state actually places are built.
        # A disabled actor keeps its logical record in the manifest, but a
        # character asset for it would be an invisible body at its old spot.
        actor_refs = []
        for _cell, refs in useful:
            actor_refs.extend(refs)
        for form_id in sorted(reachable):
            actor_refs.extend(interior_active_refs.get(form_id, ()))
        actor_cells = [SimpleNamespace(actors=actor_refs)]
        character_links = character.build_all(
            esm, GAME, out, character.collect_actor_ids(esm, actor_cells),
            max_texture=args.character_max_texture,
            triangle_budget=args.character_triangles,
            mode=args.character_mode,
            stats=character_stats)
        for error in character_stats.get("errors", []):
            errors.append(error)

    # Save the cell cache after every run so a crash keeps finished cells.
    save_json(cache_path, cache)

    # ---- LOD ----------------------------------------------------------------
    lod_count = 0
    if not args.no_lod and converted_cells:
        lod_cells = [cell for cell, _lo, _hi in converted_cells]
        # Streaming keeps a moving ring of cells, so LOD cannot be clipped
        # under "converted" cells: a diagonal or not-yet-loaded cell would
        # have neither high-res geometry nor a LOD fallback.  By default the
        # full LOD carpet stays and high-res terrain is drawn on top of it.
        if args.lod_clip_near:
            covered = [cell for cell in lod_cells if esm.land(cell) is not None]
        else:
            covered = []
        print(f"LOD: building around {len(lod_cells)} cells"
              f"{' (clipped under near cells)' if covered else ''}")
        lod_meshes, lod_report = convert_area.build_lod(
            esm, GAME, world_id, lod_cells, out,
            rings=args.lod_rings, max_blocks=args.lod_max_blocks,
            max_texture=args.lod_max_texture, z_offset=args.lod_z_offset,
            convert_texture=not args.no_textures, covered_cells=covered)
        blocks: dict[tuple[int, int], list] = {}
        for mesh in lod_meshes:
            blocks.setdefault(getattr(mesh, "lod_block", (0, 0)), []).append(mesh)
        for (bx, by), meshes in sorted(blocks.items()):
            try:
                lo, hi = f3m.write_f3m(lod_path(out, bx, by), meshes,
                                       flip_v=True, transparent_last=True)
            except Exception as exc:
                errors.append(f"lod {bx},{by}: {type(exc).__name__}: {exc}\n"
                              f"{traceback.format_exc()}")
                continue
            index.lod.append(world_index.WorldLod(
                bx, by, lo, hi, world_index.LOD_HAS_SCENE))
            lod_count += 1
        print(f"LOD: {lod_count} blocks, "
              f"{lod_report.get('triangles', 0)} triangles")
        for error in lod_report.get("errors", []):
            errors.append(f"lod: {error}")

    # ---- index and reports --------------------------------------------------
    if index.cells:
        index.grid_min = (min(c.gx for c in index.cells),
                          min(c.gy for c in index.cells))
        index.grid_max = (max(c.gx for c in index.cells),
                          max(c.gy for c in index.cells))
    index_path = os.path.join(out, "world.idx")
    world_index.write_world_index(index_path, index)

    # ---- item catalog -------------------------------------------------------
    # One row per base object the cells reference, so the runtime can name a
    # stack without carrying the whole ESM.  Written after the interiors so
    # their loot is covered too.
    item_count = 0
    if not args.no_items:
        entries = item_index.collect(esm, item_cells)
        item_index.write(os.path.join(out, "items.idx"), entries)
        item_count = len(entries)
        print(f"items: {item_count} catalog entries")

    if texture_cache:
        save_texture_cache(os.path.join(out, TEXTURE_CACHE_NAME),
                           texture_cache, settings)

    # ---- reference coverage and door reports --------------------------------
    # Independent of the conversion counters: the report lists *every*
    # reference the region owns and what happened to it, so a silently dropped
    # object is visible even when the cell files were written.
    coverage = build_coverage_report(
        esm, useful, refs_by_cell, ref_stats, index, reachable,
        door_graph, journal, args, out, ref_outcomes)
    save_json(os.path.join(out, "coverage-report.json"), coverage)
    save_json(os.path.join(out, "ref-state-report.json"), {
        "world": world_name,
        "world_id": f"0x{world_id:08X}",
        "region": region,
        "policy": "supported initial state; unresolved chains are kept",
        "counts": ref_states.counts,
        "manifest": manifest_stats,
        "interiors": {
            f"0x{form_id:08X}": report.counts
            for form_id, report in sorted(interior_state_reports.items())
            if report.counts
        },
        "disabled": ref_states.disabled,
        "unsupported": ref_states.unsupported,
    })
    # Doors whose REFR has no XTEL are ordinary (gate/fence) doors, not broken
    # teleports: they are listed so a missing link is never confused with a
    # door the game itself does not teleport through.
    non_teleport_doors = []
    for cell, refs in useful:
        for ref in refs:
            if ref.teleport is not None:
                continue
            form = esm.form(ref.base_id)
            if form is None or form.signature != "DOOR":
                continue
            non_teleport_doors.append({
                "ref_id": _hex(ref.form_id),
                "base_id": _hex(ref.base_id),
                "edid": form.edid or "",
                "cell": _hex(cell.form_id),
                "grid": [cell.grid_x, cell.grid_y],
                "position": [round(ref.x, 2), round(ref.y, 2),
                             round(getattr(ref, "z", 0.0), 2)],
                "initially_disabled": bool(getattr(ref, "flags", 0) & 0x800),
            })
    save_json(os.path.join(out, "doors-report.json"), {
        "world": world_name,
        "world_id": f"0x{world_id:08X}",
        "region": region,
        "edge_count": len(door_graph["edges"]),
        "boundary_count": len(door_graph["boundary"]),
        "unresolved_count": len(door_graph["unresolved"]),
        "missing_count": len(door_graph["missing"]),
        "non_teleport_door_count": len(non_teleport_doors),
        "edges": door_graph["edges"],
        "boundary": door_graph["boundary"],
        "unresolved": door_graph["unresolved"],
        "missing": door_graph["missing"],
        "non_teleport_doors": non_teleport_doors,
        "interiors": interiors_report(
            esm, reachable, door_graph, interior_report),
    })
    save_json(os.path.join(out, "interiors-report.json"), {
        "interiors": interiors_report(
            esm, reachable, door_graph, interior_report),
    })
    journal.data["finalized"] = True
    journal.flush()

    report = {
        "world": world_name,
        "world_id": f"0x{world_id:08X}",
        "esm": os.path.abspath(esm_path),
        "region": region,
        "cells": len(index.cells),
        "cache_hits": cache_hits,
        "cells_skipped_empty": skipped_empty,
        "interiors": interior_report,
        "interior_count": len(interior_report),
        "door_edges": len(door_graph["edges"]),
        "boundary_doors": len(door_graph["boundary"]),
        "unresolved_doors": len(door_graph["unresolved"]),
        "refs": ref_stats,
        "item_catalog": item_count,
        "characters": len(character_links),
        "character_assets": character_stats.get("assets", 0),
        "characters_failed": len(character_stats.get("errors", [])),
        "character_triangles": character_stats.get("triangles", 0),
        "character_vertices": character_stats.get("vertices", 0),
        "character_mode": character_stats.get("mode"),
        "characters_validated": character_stats.get("validated", 0),
        "deformation_preserving_simplification": False,
        "character_capabilities": character_stats.get("capabilities", {}),
        "character_review": character_stats.get("review", []),
        "character_warnings": character_stats.get("warnings", []),
        "lod_blocks": lod_count,
        "spawn": list(spawn_pos),
        "spawn_yaw": spawn_yaw,
        "vertices": total_vertices,
        "triangles": total_triangles,
        "collision_shapes": shape_stats["shapes"],
        "collision_triangles": shape_stats["triangles"],
        "dynamic_objects": shape_stats.get("dynamic", 0),
        "dynamic_doors": shape_stats.get("doors", 0),
        "items": shape_stats.get("items", 0),
        "containers": shape_stats.get("containers", 0),
        "npcs": shape_stats.get("npcs", 0),
        "npc_items": shape_stats.get("npc_items", 0),
        "clamped_stacks": shape_stats.get("clamped_stacks", 0),
        "dropped_stacks": shape_stats.get("dropped_stacks", 0),
        "dynamic_visuals": bool(getattr(args, "dynamic_visuals", False)),
        "missing_textures": sorted(missing_textures),
        "missing_normals": sorted(missing_normals),
        "sky_textures": sky_report,
        "errors": errors,
        "pending_units": journal.pending(),
        "index_bytes": os.path.getsize(index_path),
    }
    save_json(os.path.join(out, "world_report.json"), report)
    print(f"wrote {index_path}: {len(index.cells)} cells, "
          f"{lod_count} LOD blocks, {report['index_bytes']} bytes")
    if journal.pending():
        print(f"warning: {len(journal.pending())} units not validated; "
              f"see journal.json", file=sys.stderr)
    if errors:
        print(f"warning: {len(errors)} errors; see world_report.json",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
