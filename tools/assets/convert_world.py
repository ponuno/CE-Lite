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
import contextlib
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

import convert_area
import convert_cell
import convert_textures
import esm as esm_mod
import f3m
import dynamic_objects
import game_data
import npc_objects
import nif as nif_mod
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
    )


def cell_options(args, base, out: str, gx: int, gy: int, edges: TerrainEdges):
    opts = SimpleNamespace(**vars(base))
    scene_path, game_path, report_path = cell_paths(out, gx, gy)
    opts.scene_path = scene_path
    opts.camera_path = None
    opts.report_path = report_path if args.cell_reports else None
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
    lod_opts.decimate = 0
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


# ---- per-cell game data -----------------------------------------------------

def build_cell_game(esm: esm_mod.EsmFile, converted, cell, spawn, spawn_yaw,
                    refs, collision_cache, game: GameFiles,
                    no_collision: bool, no_doors: bool,
                    shape_stats: dict,
                    no_dynamic: bool = False,
                    no_npcs: bool = False) -> game_data.GameScene:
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
            form = esm.form(ref.base_id)
            if form is None or not form.model or form.is_actor:
                continue
            if form.signature == "DOOR":
                continue
            model_key = form.model.replace("\\", "/").lower()
            shapes = collision_cache.get(model_key)
            if shapes is None:
                try:
                    data, _archive, _resolved = game.read_model(form.model)
                    shapes = nif_mod.NifFile(data).collision_shapes()
                except Exception:
                    shapes = []
                collision_cache[model_key] = shapes
            if not shapes:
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
            form = esm.form(ref.base_id)
            if form is None or not form.model or form.is_actor:
                continue
            if form.signature not in dynamic_objects.MOVABLE_SIGNATURES:
                continue
            model_key = form.model.replace("\\", "/").lower()
            shapes = collision_cache.get(model_key)
            if shapes is None:
                try:
                    data, _archive, _resolved = game.read_model(form.model)
                    shapes = nif_mod.NifFile(data).collision_shapes()
                except Exception:
                    shapes = []
                collision_cache[model_key] = shapes
            if not shapes:
                continue
            dynamic_objects.append_dynamic(
                game_cell, ref, form, shapes, convert_cell.ref_matrix(ref),
                persistent=bool(ref.flags & 0x400), stats=shape_stats)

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
        npc_objects.append_npcs(game_cell, esm, cell, shape_stats)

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


# ---- interiors --------------------------------------------------------------

def collect_interiors(esm: esm_mod.EsmFile, cells) -> dict[int, dict]:
    """Find interior cells reachable through doors of the converted region.

    The result maps the interior cell form ID to the first exterior door
    destination (feet position/yaw) so the interior scene has a sensible
    fallback spawn even though the runtime always uses the door's ``XTEL``.
    """
    wanted = {(cell.grid_x, cell.grid_y) for cell in cells}
    found: dict[int, dict] = {}
    for ref in esm.refs_by_id.values():
        if ref.teleport is None:
            continue
        gx = math.floor(ref.x / CELL_SIZE)
        gy = math.floor(ref.y / CELL_SIZE)
        if (gx, gy) not in wanted:
            continue
        form = esm.form(ref.base_id)
        if form is None or form.signature != "DOOR":
            continue
        dest_scene, dest_cell = game_data.door_destination(esm, ref)
        if dest_scene != game_data.DOOR_INTERIOR:
            continue
        entry = found.setdefault(dest_cell, {
            "pos": (ref.teleport.x, ref.teleport.y, ref.teleport.z),
            "yaw": ref.teleport.rz,
            "doors": 0,
        })
        entry["doors"] += 1
    return found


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
    opts.report_path = None
    opts.write_scene = True
    opts.baked_textures = {}
    opts.terrain_tiles = None
    opts.mesh_filter = None
    opts.out_dir = out
    return opts


def convert_interior_cell(esm: esm_mod.EsmFile, game: GameFiles, cell, out: str,
                          esm_path: str, args, base, entry: dict,
                          cache: dict, signature: str) -> dict:
    """Convert one interior cell to ``interiors/<formid>.f3m`` + ``.game``."""
    scene_path, game_path = interior_paths(out, cell.form_id)
    key = f"0x{cell.form_id:08X}"
    entry_cache = cache.setdefault("interiors", {})
    cached = entry_cache.get(key)
    if (not args.rebuild and cached is not None and
            cached.get("signature") == signature and
            os.path.isfile(scene_path) and os.path.isfile(game_path)):
        return {"cell": cell.edid, "form_id": key, "cached": True,
                "scene": scene_path, "game": game_path}

    opts = interior_options(args, base, out, scene_path)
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
        no_collision=args.no_collision, no_dynamic=args.no_dynamic)
    game_data.write_g5m(game_path, [gscene])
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

def find_spawn(esm: esm_mod.EsmFile, cells, override: str | None):
    if override:
        return convert_area.parse_spawn(override)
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
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)


def conversion_signature(esm_path: str, args) -> str:
    st = os.stat(esm_path)
    return json.dumps({
        "format": 19,         # v5 F3M + authored cell LOD
        "esm": [os.path.abspath(esm_path), st.st_size, int(st.st_mtime)],
        "bake_terrain": args.bake_terrain,
        "terrain_bake_size": args.terrain_bake_size,
        "terrain_tiling": args.terrain_tiling,
        "terrain_texture_size": args.terrain_texture_size,
        "max_texture": args.max_texture,
        "max_normal": args.max_normal,
        "max_detail": args.max_detail,
        "max_model_triangles": args.max_model_triangles,
        "max_cell_triangles": args.max_cell_triangles,
        "mesh_bin": getattr(args, "mesh_bin", 0.0),
        "decimate": getattr(args, "decimate", 0.0),
        "cell_lod": not getattr(args, "no_cell_lod", False),
        "lod_drop_size": getattr(args, "lod_drop_size", 96.0),
        "signatures": args.signatures,
        "no_land": args.no_land,
        "no_water": args.no_water,
        "no_normal_maps": args.no_normal_maps,
        "no_textures": args.no_textures,
        "interiors": not getattr(args, "no_interiors", False),
        "interior_max_texture": getattr(args, "interior_max_texture", 128),
        "interior_max_normal": getattr(args, "interior_max_normal", 64),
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
    ap.add_argument("--terrain-bake-size", type=int, default=512,
                    help="baked terrain texture side in pixels (default 512; "
                         "256 halves the GPU footprint)")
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
    ap.add_argument("--no-npcs", action="store_true",
                    help="do not write G5M v4 NPC records")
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
    ap.add_argument("--lod-z-offset", type=float, default=64.0,
                    help="lower LOD by this much so resident high-res terrain "
                         "always wins the depth test (default 64)")
    ap.add_argument("--lod-clip-near", action="store_true",
                    help="clip LOD under converted cells (old behaviour). "
                         "Do not use with streaming: cells that are not "
                         "resident yet would become holes in the terrain.")
    ap.add_argument("--cell-reports", action="store_true",
                    help="write cells/<gx>_<gy>.json as well")
    ap.add_argument("--model-cache", type=int, default=512,
                    help="keep at most this many parsed NIF scenes in RAM "
                         "(default 512)")
    ap.add_argument("--rebuild", action="store_true",
                    help="reconvert cells even if the cache matches")
    ap.add_argument("--no-reuse-textures", action="store_true",
                    help="reconvert t3x textures even if _textures.json matches")
    ap.add_argument("--dry-run", action="store_true",
                    help="list cells and exit without writing")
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
    simple_refs = []
    for cell in cells:
        simple_refs.append((cell, esm.refs(cell)))
    useful = [(cell, refs) for cell, refs in simple_refs
              if refs or esm.land(cell) is not None or
              cell.water_height is not None]
    skipped_empty = len(cells) - len(useful)
    print(f"cells with content: {len(useful)} (empty skipped: {skipped_empty})")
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

    print("indexing references by cell")
    refs_by_grid: dict[tuple[int, int], list] = {}
    for ref in esm.refs_by_id.values():
        gx = math.floor(ref.x / CELL_SIZE)
        gy = math.floor(ref.y / CELL_SIZE)
        refs_by_grid.setdefault((gx, gy), []).append(ref)

    spawn_pos, spawn_yaw = find_spawn(esm, [c for c, _r in useful],
                                      args.spawn)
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
    shape_stats = {"shapes": 0, "triangles": 0, "dynamic": 0, "doors": 0}
    converted_cells = []
    errors: list[str] = []
    missing_textures: set[str] = set()
    missing_normals: set[str] = set()
    cache_hits = 0
    total_vertices = 0
    total_triangles = 0

    for number, (cell, refs) in enumerate(useful, 1):
        gx, gy = cell.grid_x, cell.grid_y
        scene_path, game_path, report_path = cell_paths(out, gx, gy)
        lod_cell = lod_cell_path(out, gx, gy)
        key = cell_key(gx, gy)
        cell_sig = f"{sig}|0x{cell.form_id:08X}"
        want_lod = not args.no_cell_lod
        entry = cell_cache.get(key)
        reuse = (not args.rebuild and entry is not None and
                 entry.get("signature") == cell_sig and
                 os.path.isfile(scene_path) and os.path.isfile(game_path) and
                 (not want_lod or (os.path.isfile(lod_cell) and
                                   entry.get("lod_signature") == cell_sig)))
        print(f"[{number}/{len(useful)}] {gx:5d},{gy:5d} "
              f"0x{cell.form_id:08X} {cell.edid or ''}"
              f"{' (cached)' if reuse else ''}")

        if reuse:
            try:
                lo, hi = read_f3m_bounds(scene_path)
            except Exception as exc:
                errors.append(f"{key}: cached scene: {exc}")
                continue
            cache_hits += 1
            total_vertices += entry.get("vertices", 0)
            total_triangles += entry.get("triangles", 0)
            converted_cells.append((cell, lo, hi))
        else:
            opts = cell_options(args, base, out, gx, gy, edges)
            opts.out_dir = out
            buffer = io.StringIO()
            try:
                with contextlib.redirect_stdout(buffer):
                    result = convert_cell.convert_cell_core(
                        esm, GAME, cell, out, esm_path, opts)
            except convert_cell.CellConversionError as exc:
                errors.append(f"{key}: {exc}")
                print(f"    skipped: {exc}")
                continue
            except Exception as exc:
                errors.append(f"{key}: {type(exc).__name__}: {exc}")
                print(f"    failed: {type(exc).__name__}: {exc}")
                continue
            report = result.report
            lo = report["bounds_min"]
            hi = report["bounds_max"]
            stats = report.get("scene", {})
            total_vertices += stats.get("vertices", 0)
            total_triangles += stats.get("triangles", 0)
            missing_textures.update(report.get("missing_textures", []))
            missing_normals.update(report.get("missing_normals", []))
            for error in report.get("errors", []):
                errors.append(f"{key}: {error}")

            scene = build_cell_game(
                esm, result, cell, spawn_pos, spawn_yaw,
                refs_by_grid.get((gx, gy), []), collision_cache, GAME,
                args.no_collision, args.no_doors, shape_stats,
                args.no_dynamic, args.no_npcs)
            game_data.write_g5m(game_path, [scene])
            if want_lod:
                write_cell_lod(esm, GAME, cell, out, esm_path, args, base,
                               opts, scene_path, lod_cell)
            converted_cells.append((cell, lo, hi))
            cell_cache[key] = {"signature": cell_sig,
                               "lod_signature": cell_sig if want_lod else None,
                               "bounds_min": lo,
                               "bounds_max": hi,
                               "vertices": stats.get("vertices", 0),
                               "triangles": stats.get("triangles", 0)}
            if args.model_cache > 0:
                models = base.model_cache
                while len(models) > args.model_cache:
                    models.pop(next(iter(models)))

        flags = world_index.CELL_HAS_SCENE | world_index.CELL_HAS_GAME
        if cell.has_grid and esm.land(cell) is not None and not args.no_land:
            flags |= world_index.CELL_HAS_LAND
        if cell.water_height is not None and not args.no_water:
            flags |= world_index.CELL_HAS_WATER
        index.cells.append(world_index.WorldCell(
            gx, gy, lo, hi, flags))

    # ---- interiors ----------------------------------------------------------
    interior_report = []
    if not args.no_interiors and not args.no_doors:
        reachable = collect_interiors(esm, cells)
        if reachable:
            os.makedirs(os.path.join(out, "interiors"), exist_ok=True)
            print(f"interiors: {len(reachable)} reachable cells")
            for number, (form_id, entry) in enumerate(
                    sorted(reachable.items()), 1):
                cell = esm.cell_by_formid(form_id)
                if cell is None:
                    errors.append(f"interior 0x{form_id:08X}: cell not found")
                    continue
                isig = f"{sig}|interior|0x{form_id:08X}"
                try:
                    info = convert_interior_cell(
                        esm, GAME, cell, out, esm_path, args, base, entry,
                        cache, isig)
                except Exception as exc:
                    errors.append(f"interior 0x{form_id:08X}: "
                                  f"{type(exc).__name__}: {exc}")
                    print(f"  [{number}/{len(reachable)}] 0x{form_id:08X} "
                          f"{cell.edid}: failed {type(exc).__name__}: {exc}")
                    continue
                interior_report.append(info)
                print(f"  [{number}/{len(reachable)}] 0x{form_id:08X} "
                      f"{cell.edid}: {'cached' if info['cached'] else 'wrote'}"
                      f"{'' if info['cached'] else ' %d doors, %d shapes' % (info['doors'], info['shapes'])}")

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

    if texture_cache:
        save_texture_cache(os.path.join(out, TEXTURE_CACHE_NAME),
                           texture_cache, settings)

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
        "lod_blocks": lod_count,
        "spawn": list(spawn_pos),
        "spawn_yaw": spawn_yaw,
        "vertices": total_vertices,
        "triangles": total_triangles,
        "collision_shapes": shape_stats["shapes"],
        "collision_triangles": shape_stats["triangles"],
        "dynamic_objects": shape_stats.get("dynamic", 0),
        "dynamic_doors": shape_stats.get("doors", 0),
        "missing_textures": sorted(missing_textures),
        "missing_normals": sorted(missing_normals),
        "sky_textures": sky_report,
        "errors": errors,
        "index_bytes": os.path.getsize(index_path),
    }
    save_json(os.path.join(out, "world_report.json"), report)
    print(f"wrote {index_path}: {len(index.cells)} cells, "
          f"{lod_count} LOD blocks, {report['index_bytes']} bytes")
    if errors:
        print(f"warning: {len(errors)} errors; see world_report.json",
              file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
