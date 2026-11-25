#!/usr/bin/env python3
"""Writer/reader for ``G5M1`` game data (stage 5).

``area.f3m``/``cells.f3m`` carry render geometry only.  Stage 5 needs a small
sidecar with the data the renderer does not store:

* terrain heights for the player capsule (the same 33x33 grid that was
  converted into the terrain mesh, including the edge blend);
* the spawn point (feet position + yaw, radians);
* door links (REFR.XTEL) for the interaction code;
* optional static collision primitives (bhk shapes, later milestone).

The format is binary little-endian and versioned.  It is deliberately flat so
the 3DS runtime can read it with ``fread`` and no JSON parser.

Layout (version 4)::

    char magic[4] = "G5M1"
    u32 version = 2
    u32 scene_count
    per scene:
        u32 form_id, i32 grid_x, i32 grid_y
        u32 flags                      # SCENE_* bits
        f32 water_height
        f32 spawn[3], f32 spawn_yaw    # feet position, radians
        u32 cell_count
        per cell:
            u32 form_id, i32 gx, i32 gy
            u32 flags                  # CELL_* bits
            f32 terrain[33*33]         # world-space Z, row-major (y*33+x)
            u32 door_count
            per door:
                u32 form_id
                f32 pos[3], f32 yaw
                f32 aabb[6]
                i32 dest_scene, i32 dest_cell
                f32 dest_pos[3], f32 dest_yaw
                u32 locked
            u32 static_shape_count
            per shape:
                u32 type
                f32 transform[16]      # row-major 4x4
                f32 dims[3]            # box half-extents / radius / height
                f32 bounds[6]          # world AABB (min xyz, max xyz)
                u32 vertex_count
                f32 vertices[vertex_count*3]
                u32 index_count
                u16 indices[index_count]
            u32 dynamic_count          # version 3 only
            per dynamic object:
                u32 form_id, u32 base_form_id
                u32 flags, u32 body_type, u32 shape_type
                f32 position[3], f32 rotation[4]
                f32 shape_data[8]
                f32 mass, f32 friction, f32 restitution
                u32 material, u32 interaction_flags
                u32 breakable_id, u32 linked_reference
            u32 npc_count              # version 4 only
            per npc:
                u32 form_id, u32 base_form_id, u32 flags
                f32 pos[3], f32 yaw
                f32 health, f32 radius, f32 height
                char name[32]          # NUL padded ASCII
        f32 lod_aabb[6]

Door destinations use ``dest_scene`` to tell the runtime what to load:

* ``DOOR_SAME_CELL`` — the destination is another reference in the same scene;
* ``DOOR_EXTERIOR`` — another exterior cell of the world catalog;
* ``DOOR_INTERIOR`` — an interior cell converted to ``interiors/<formid>``;
* ``DOOR_UNKNOWN`` — not resolved (old files, missing REFR).

``dest_cell`` is the destination cell's form ID for the world/interior cases
and the cell index inside the scene for ``DOOR_SAME_CELL``.

Version 2 adds the world AABB (``bounds[6]``) to every static shape so the
runtime broadphase does not have to transform vertices at load time.

Version 3 adds the dynamic-object section: one fixed 108-byte record per
movable prop, door leaf or breakable.  ``shape_data`` is interpreted by
``shape_type``:

* ``SHAPE_BOX``     -- ``[0..2]`` half extents;
* ``SHAPE_SPHERE``  -- ``[0]`` radius;
* ``SHAPE_CAPSULE`` -- ``[0]`` radius, ``[1]`` half height;
* ``SHAPE_CONVEX``  -- ``[0..2]`` hull bounds, ``[3]`` vertex count.

A dynamic object never carries a triangle mesh: the converter rejects that and
falls back to the bounding box.  Version 2 files stay readable; they simply
have no dynamic objects.

Version 4 adds the per-cell NPC section: one fixed 72-byte record per placed
actor (ACHR) whose base object is ``NPC_`` or ``CREA``.  The record carries the
placement, the interaction capsule (radius/height), the starting health and a
fixed 32-byte display name.  Version 2 and 3 files stay readable; they simply
have no NPCs.
"""

from __future__ import annotations

import math
import os
import struct

MAGIC = b"G5M1"
VERSION = 5
READ_VERSIONS = (2, 3, 4, 5)
TERRAIN_GRID = 33
TERRAIN_POINTS = TERRAIN_GRID * TERRAIN_GRID

SCENE_EXTERIOR = 0x1
SCENE_HAS_WATER = 0x2
SCENE_INTERIOR = 0x4

CELL_HAS_TERRAIN = 0x1
CELL_INTERIOR = 0x2

SHAPE_BOX = 1
SHAPE_SPHERE = 2
SHAPE_CAPSULE = 3
SHAPE_CONVEX = 4
SHAPE_TRIANGLE_MESH = 5

# Dynamic body types (mirror platform/fnvload/physics_objects.h).
BODY_STATIC = 0
BODY_DYNAMIC = 1
BODY_KINEMATIC = 2
BODY_TRIGGER = 3
BODY_PROJECTILE = 4

# Dynamic body flags (mirror PHYSICS_FLAG_* in the runtime).
FLAG_PICKUP = 0x0001
FLAG_PUSH = 0x0002
FLAG_THROW = 0x0004
FLAG_ACTIVATE = 0x0008
FLAG_BREAKABLE = 0x0010
FLAG_PERSISTENT = 0x0020
FLAG_NO_PLAYER_COLLIDE = 0x0040
FLAG_APPROXIMATED = 0x0080
FLAG_LOCKED = 0x0100
FLAG_DOOR = 0x0200
FLAG_TRIGGER = 0x0400

# Interaction action bits (mirror PHYSICS_ACTION_* in the runtime).
ACTION_PUSH = 0x01
ACTION_PICKUP = 0x02
ACTION_DROP = 0x04
ACTION_THROW = 0x08
ACTION_ACTIVATE = 0x10
ACTION_OPEN = 0x20
ACTION_TRIGGER = 0x40
ACTION_DAMAGE = 0x80

# NPC flags (mirror NPC_FLAG_* in platform/fnvload/npc.h).
NPC_FLAG_HOSTILE = 0x0001
NPC_FLAG_ESSENTIAL = 0x0002
NPC_FLAG_DEAD = 0x0004
NPC_FLAG_FRIENDLY = 0x0008
NPC_FLAG_TRADER = 0x0010
NPC_FLAG_GUARD = 0x0020
NPC_FLAG_PERSISTENT = 0x0040
# A biped: the runtime lays out the humanoid hitbox rather than the quadruped
# one.  Set for every NPC_ record.
NPC_FLAG_HUMANOID = 0x0080

NPC_NAME_MAX = 32

DOOR_UNKNOWN = -1
DOOR_SAME_CELL = 0
DOOR_EXTERIOR = 1
DOOR_INTERIOR = 2

DOOR_RECORD = struct.Struct("<I3f f 6f i i 3f f I")
SCENE_HEADER = struct.Struct("<IiiI f 3f f I")
CELL_HEADER = struct.Struct("<IiiI")
SHAPE_HEADER = struct.Struct("<I 16f 3f 6f I")
DYNAMIC_RECORD = struct.Struct("<IIIII 3f 4f 8f f f f IIII")
NPC_RECORD = struct.Struct(f"<III 3f f f f f {NPC_NAME_MAX}s")
# v5: loose placed items, container contents and actor inventories.
ITEM_RECORD = struct.Struct("<III 3f 3f i i f")
CONTAINER_HEADER = struct.Struct("<III")
NPC_ITEMS_HEADER = struct.Struct("<II")
ITEM_ENTRY = struct.Struct("<Ii")


class G5mError(Exception):
    pass


class GameDoor:
    __slots__ = ("form_id", "pos", "yaw", "aabb", "dest_scene", "dest_cell",
                 "dest_pos", "dest_yaw", "locked")

    def __init__(self, form_id: int = 0, pos=(0.0, 0.0, 0.0), yaw: float = 0.0,
                 aabb=None, dest_scene: int = -1, dest_cell: int = -1,
                 dest_pos=(0.0, 0.0, 0.0), dest_yaw: float = 0.0,
                 locked: bool = False):
        self.form_id = form_id
        self.pos = tuple(float(v) for v in pos)
        self.yaw = float(yaw)
        self.aabb = tuple(float(v) for v in (aabb or (0.0,) * 6))
        self.dest_scene = int(dest_scene)
        self.dest_cell = int(dest_cell)
        self.dest_pos = tuple(float(v) for v in dest_pos)
        self.dest_yaw = float(dest_yaw)
        self.locked = bool(locked)

    def __repr__(self) -> str:
        return (f"GameDoor(0x{self.form_id:08X} at {self.pos!r} -> "
                f"scene {self.dest_scene}, cell {self.dest_cell})")


def door_destination(esm, ref, scene_cell_ids=()):
    """Resolve an ``XTEL`` door into ``(dest_scene, dest_cell)``.

    ``scene_cell_ids`` are the cells already present in the scene being
    written; a destination among them is ``DOOR_SAME_CELL``.  Everything else
    is classified by the destination cell itself, so the runtime can pick the
    world catalog or ``interiors/<formid>`` without parsing ESM at run time.

    The destination cell is resolved from the *position* of the target
    reference, not from its owning group: exterior doors, quest actors and a
    few markers live in the worldspace's persistent pseudo-cell, so their
    owning cell is not a grid cell at all.  Using the owner there produced a
    ``DOOR_EXTERIOR`` edge to ``0x000846EA``, which the runtime can never find
    in the world index even though the landing position was correct.
    """
    if ref is None or getattr(ref, "teleport", None) is None:
        return DOOR_UNKNOWN, DOOR_UNKNOWN
    dest_ref = esm.ref(ref.teleport.dest_id)
    dest_cell = esm.cell_of_ref(dest_ref) if dest_ref is not None else None
    if dest_cell is None:
        return DOOR_UNKNOWN, DOOR_UNKNOWN
    grid_cell = getattr(esm, "grid_cell_of_ref", None)
    if grid_cell is not None and not dest_cell.is_interior:
        resolved = grid_cell(dest_ref)
        if resolved is not None:
            dest_cell = resolved
    if dest_cell.form_id in scene_cell_ids:
        return DOOR_SAME_CELL, dest_cell.form_id
    if dest_cell.is_interior:
        return DOOR_INTERIOR, dest_cell.form_id
    return DOOR_EXTERIOR, dest_cell.form_id


class GameShape:
    __slots__ = ("type", "transform", "dims", "bounds", "vertices", "indices")

    def __init__(self, type_: int = SHAPE_BOX, transform=None, dims=(0.0,) * 3,
                 bounds=None, vertices=None, indices=None):
        self.type = int(type_)
        self.transform = tuple(float(v) for v in (transform or identity()))
        self.dims = tuple(float(v) for v in dims)
        self.bounds = tuple(float(v) for v in (bounds or (0.0,) * 6))
        self.vertices = list(vertices or ())
        self.indices = list(indices or ())

    def __repr__(self) -> str:
        return (f"GameShape(type {self.type}, {len(self.vertices)} verts, "
                f"{len(self.indices)} indices)")


class GameDynamic:
    """One movable object, door leaf or breakable prop (G5M1 v3)."""

    __slots__ = ("form_id", "base_form_id", "flags", "body_type",
                 "shape_type", "position", "rotation", "shape_data", "mass",
                 "friction", "restitution", "material", "interaction_flags",
                 "breakable_id", "linked_reference")

    def __init__(self, form_id: int = 0, base_form_id: int = 0,
                 flags: int = 0, body_type: int = BODY_DYNAMIC,
                 shape_type: int = SHAPE_BOX, position=(0.0, 0.0, 0.0),
                 rotation=(0.0, 0.0, 0.0, 1.0), shape_data=None,
                 mass: float = 1.0, friction: float = 0.6,
                 restitution: float = 0.1, material: int = 0,
                 interaction_flags: int = 0, breakable_id: int = 0,
                 linked_reference: int = 0):
        self.form_id = int(form_id)
        self.base_form_id = int(base_form_id)
        self.flags = int(flags)
        self.body_type = int(body_type)
        self.shape_type = int(shape_type)
        self.position = tuple(float(v) for v in position)
        self.rotation = tuple(float(v) for v in rotation)
        data = list(shape_data or (0.0,) * 8)
        if len(data) != 8:
            raise G5mError(f"shape_data needs 8 floats, got {len(data)}")
        self.shape_data = tuple(float(v) for v in data)
        self.mass = float(mass)
        self.friction = float(friction)
        self.restitution = float(restitution)
        self.material = int(material)
        self.interaction_flags = int(interaction_flags)
        self.breakable_id = int(breakable_id)
        self.linked_reference = int(linked_reference)

    @property
    def half_extents(self):
        return self.shape_data[0:3]

    def __repr__(self) -> str:
        return (f"GameDynamic(0x{self.form_id:08X}, body {self.body_type}, "
                f"shape {self.shape_type} at {self.position!r})")


class GameNpc:
    """One placed actor (ACHR) with an NPC_/CREA base object (G5M1 v4)."""

    __slots__ = ("form_id", "base_form_id", "flags", "pos", "yaw", "health",
                 "radius", "height", "name", "items")

    def __init__(self, form_id: int = 0, base_form_id: int = 0,
                 flags: int = 0, pos=(0.0, 0.0, 0.0), yaw: float = 0.0,
                 health: float = 50.0, radius: float = 16.0,
                 height: float = 128.0, name: str = ""):
        self.form_id = int(form_id)
        self.base_form_id = int(base_form_id)
        self.flags = int(flags)
        self.pos = tuple(float(v) for v in pos)
        self.yaw = float(yaw)
        self.health = float(health)
        self.radius = float(radius)
        self.height = float(height)
        self.name = str(name)
        # CNTO of the NPC_/CREA base object: [(base_form_id, count), ...].
        self.items: list[tuple[int, int]] = []

    def __repr__(self) -> str:
        return (f"GameNpc(0x{self.form_id:08X} {self.name!r} at "
                f"{self.pos!r}, flags 0x{self.flags:02X})")


class GameItem:
    """One loose placed item the player can pick up (G5M1 v5)."""

    __slots__ = ("form_id", "base_form_id", "flags", "pos", "rot", "count",
                 "value", "weight")

    def __init__(self, form_id: int = 0, base_form_id: int = 0, flags: int = 0,
                 pos=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0), count: int = 1,
                 value: int = 0, weight: float = 0.0):
        self.form_id = int(form_id)
        self.base_form_id = int(base_form_id)
        self.flags = int(flags)
        self.pos = tuple(float(v) for v in pos)
        self.rot = tuple(float(v) for v in rot)
        self.count = int(count)
        self.value = int(value)
        self.weight = float(weight)

    def __repr__(self) -> str:
        return (f"GameItem(0x{self.form_id:08X} base 0x{self.base_form_id:08X}"
                f" x{self.count} at {self.pos!r})")


class GameContainer:
    """Contents of one CONT reference, straight from its CNTO subrecords."""

    __slots__ = ("form_id", "base_form_id", "items")

    def __init__(self, form_id: int = 0, base_form_id: int = 0,
                 items=None):
        self.form_id = int(form_id)
        self.base_form_id = int(base_form_id)
        self.items = [(int(i), int(c)) for i, c in (items or ()) if c > 0]

    def __repr__(self) -> str:
        return (f"GameContainer(0x{self.form_id:08X} base "
                f"0x{self.base_form_id:08X}, {len(self.items)} stacks)")


class GameCell:
    __slots__ = ("form_id", "gx", "gy", "flags", "terrain", "doors", "shapes",
                 "dynamics", "npcs", "items", "containers")

    def __init__(self, form_id: int = 0, gx: int = 0, gy: int = 0,
                 flags: int = 0):
        self.form_id = form_id
        self.gx = gx
        self.gy = gy
        self.flags = flags
        self.terrain = [0.0] * TERRAIN_POINTS
        self.doors: list[GameDoor] = []
        self.shapes: list[GameShape] = []
        self.dynamics: list[GameDynamic] = []
        self.npcs: list[GameNpc] = []
        self.items: list[GameItem] = []
        self.containers: list[GameContainer] = []

    @property
    def has_terrain(self) -> bool:
        return bool(self.flags & CELL_HAS_TERRAIN)

    def __repr__(self) -> str:
        return (f"GameCell(0x{self.form_id:08X}, grid {self.gx},{self.gy}, "
                f"{len(self.doors)} doors, {len(self.shapes)} shapes, "
                f"{len(self.dynamics)} dynamic, {len(self.npcs)} npcs)")


class GameScene:
    __slots__ = ("form_id", "grid_x", "grid_y", "flags", "water_height",
                 "spawn", "spawn_yaw", "cells", "lod_aabb")

    def __init__(self, form_id: int = 0, grid_x: int = 0, grid_y: int = 0,
                 flags: int = 0):
        self.form_id = form_id
        self.grid_x = grid_x
        self.grid_y = grid_y
        self.flags = flags
        self.water_height = 0.0
        self.spawn = (0.0, 0.0, 0.0)
        self.spawn_yaw = 0.0
        self.cells: list[GameCell] = []
        self.lod_aabb = (0.0,) * 6

    @property
    def is_exterior(self) -> bool:
        return bool(self.flags & SCENE_EXTERIOR)

    def cell(self, gx: int, gy: int) -> GameCell | None:
        for cell in self.cells:
            if cell.gx == gx and cell.gy == gy:
                return cell
        return None

    def __repr__(self) -> str:
        return (f"GameScene(0x{self.form_id:08X}, grid {self.grid_x},"
                f"{self.grid_y}, {len(self.cells)} cells)")


# ---- helpers ----------------------------------------------------------------

def identity():
    return [1.0, 0.0, 0.0, 0.0,
            0.0, 1.0, 0.0, 0.0,
            0.0, 0.0, 1.0, 0.0,
            0.0, 0.0, 0.0, 1.0]


def door_aabb(pos, yaw: float, half_width: float = 64.0,
              height: float = 128.0):
    """Conservative axis-aligned box around a door leaf.

    The interaction ray only needs a coarse target; the exact bhk shape is
    not available for every door in the first slice.
    """
    x, y, z = pos
    r = half_width
    return (x - r, y - r, z, x + r, y + r, z + height)


def terrain_height(cell: GameCell, x: float, y: float) -> float:
    """Sample the 33x33 terrain grid with the same triangle split as the mesh."""
    if not cell.has_terrain:
        return 0.0
    cell_size = 4096.0
    step = cell_size / (TERRAIN_GRID - 1)
    fx = (x - cell.gx * cell_size) / step
    fy = (y - cell.gy * cell_size) / step
    fx = max(0.0, min(float(TERRAIN_GRID - 1), fx))
    fy = max(0.0, min(float(TERRAIN_GRID - 1), fy))
    ix = min(TERRAIN_GRID - 2, int(math.floor(fx)))
    iy = min(TERRAIN_GRID - 2, int(math.floor(fy)))
    u = fx - ix
    v = fy - iy
    grid = cell.terrain
    h00 = grid[iy * TERRAIN_GRID + ix]
    h10 = grid[iy * TERRAIN_GRID + ix + 1]
    h01 = grid[(iy + 1) * TERRAIN_GRID + ix]
    h11 = grid[(iy + 1) * TERRAIN_GRID + ix + 1]
    if u + v <= 1.0:
        return h00 + (h10 - h00) * u + (h01 - h00) * v
    return h10 * u + h01 * v + h11 * (1.0 - u - v)


def terrain_from_mesh(mesh) -> list[float] | None:
    """Extract the 33x33 Z grid from a converted terrain mesh.

    ``convert_cell.land_mesh`` writes vertices row-major (y*33+x), and
    ``convert_area.blend_terrain_edges`` only changes Z, so the order is still
    the VHGT order.  Returns None if the mesh is not a terrain mesh.
    """
    if not getattr(mesh, "terrain", False):
        return None
    if len(mesh.vertices) != TERRAIN_POINTS:
        return None
    return [float(v[2]) for v in mesh.vertices]


def transform_point(matrix, point):
    x, y, z = point
    return (matrix[0] * x + matrix[1] * y + matrix[2] * z + matrix[3],
            matrix[4] * x + matrix[5] * y + matrix[6] * z + matrix[7],
            matrix[8] * x + matrix[9] * y + matrix[10] * z + matrix[11])


def box_bounds(transform, dims):
    """World AABB of an oriented box (transform row-major, dims = half extents)."""
    cx, cy, cz = transform[3], transform[7], transform[11]
    ex = (abs(transform[0]) * dims[0] + abs(transform[1]) * dims[1] +
          abs(transform[2]) * dims[2])
    ey = (abs(transform[4]) * dims[0] + abs(transform[5]) * dims[1] +
          abs(transform[6]) * dims[2])
    ez = (abs(transform[8]) * dims[0] + abs(transform[9]) * dims[1] +
          abs(transform[10]) * dims[2])
    return (cx - ex, cy - ey, cz - ez, cx + ex, cy + ey, cz + ez)


def points_bounds(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    zs = [p[2] for p in points]
    return (min(xs), min(ys), min(zs), max(xs), max(ys), max(zs))


# ---- writing ----------------------------------------------------------------

def _write_u32(f, value: int) -> None:
    f.write(struct.pack("<I", int(value) & 0xFFFFFFFF))


def _write_i32(f, value: int) -> None:
    f.write(struct.pack("<i", int(value)))


def _write_f32(f, value: float) -> None:
    f.write(struct.pack("<f", float(value)))


def _write_vec(f, values, count: int) -> None:
    values = list(values)
    if len(values) != count:
        raise G5mError(f"expected {count} values, got {len(values)}")
    f.write(struct.pack(f"<{count}f", *[float(v) for v in values]))


def _npc_name_bytes(name: str) -> bytes:
    """Fixed 32-byte, NUL-padded ASCII name.  Longer names are truncated."""
    raw = str(name or "").encode("ascii", "replace")[:NPC_NAME_MAX - 1]
    return raw.ljust(NPC_NAME_MAX, b"\0")


def write_g5m(path: str, scenes, atomic: bool = False) -> None:
    if not scenes:
        raise G5mError("no scenes")
    target = path + ".tmp" if atomic else path
    with open(target, "wb") as f:
        f.write(MAGIC)
        _write_u32(f, VERSION)
        _write_u32(f, len(scenes))
        for scene in scenes:
            _write_u32(f, scene.form_id)
            _write_i32(f, scene.grid_x)
            _write_i32(f, scene.grid_y)
            _write_u32(f, scene.flags)
            _write_f32(f, scene.water_height)
            _write_vec(f, scene.spawn, 3)
            _write_f32(f, scene.spawn_yaw)
            _write_u32(f, len(scene.cells))
            for cell in scene.cells:
                _write_u32(f, cell.form_id)
                _write_i32(f, cell.gx)
                _write_i32(f, cell.gy)
                _write_u32(f, cell.flags)
                _write_vec(f, cell.terrain, TERRAIN_POINTS)
                _write_u32(f, len(cell.doors))
                for door in cell.doors:
                    f.write(DOOR_RECORD.pack(
                        door.form_id, *door.pos, door.yaw, *door.aabb,
                        door.dest_scene, door.dest_cell,
                        *door.dest_pos, door.dest_yaw,
                        1 if door.locked else 0))
                _write_u32(f, len(cell.shapes))
                for shape in cell.shapes:
                    f.write(SHAPE_HEADER.pack(
                        shape.type, *shape.transform, *shape.dims,
                        *shape.bounds, len(shape.vertices) // 3))
                    if shape.vertices:
                        _write_vec(f, shape.vertices, len(shape.vertices))
                    _write_u32(f, len(shape.indices))
                    if shape.indices:
                        f.write(struct.pack(f"<{len(shape.indices)}H",
                                            *shape.indices))
                _write_u32(f, len(cell.dynamics))
                for dyn in cell.dynamics:
                    f.write(DYNAMIC_RECORD.pack(
                        dyn.form_id, dyn.base_form_id, dyn.flags,
                        dyn.body_type, dyn.shape_type,
                        *dyn.position, *dyn.rotation, *dyn.shape_data,
                        dyn.mass, dyn.friction, dyn.restitution,
                        dyn.material, dyn.interaction_flags,
                        dyn.breakable_id, dyn.linked_reference))
                _write_u32(f, len(cell.npcs))
                for npc in cell.npcs:
                    f.write(NPC_RECORD.pack(
                        npc.form_id, npc.base_form_id, npc.flags,
                        *npc.pos, npc.yaw, npc.health, npc.radius,
                        npc.height, _npc_name_bytes(npc.name)))
                _write_u32(f, len(cell.items))
                for item in cell.items:
                    f.write(ITEM_RECORD.pack(
                        item.form_id, item.base_form_id, item.flags,
                        *item.pos, *item.rot, item.count, item.value,
                        item.weight))
                _write_u32(f, len(cell.containers))
                for container in cell.containers:
                    f.write(CONTAINER_HEADER.pack(
                        container.form_id, container.base_form_id,
                        len(container.items)))
                    for base_id, count in container.items:
                        f.write(ITEM_ENTRY.pack(base_id, count))
                holders = [npc for npc in cell.npcs if npc.items]
                _write_u32(f, len(holders))
                for npc in holders:
                    f.write(NPC_ITEMS_HEADER.pack(npc.form_id, len(npc.items)))
                    for base_id, count in npc.items:
                        f.write(ITEM_ENTRY.pack(base_id, count))
            _write_vec(f, scene.lod_aabb, 6)
    if atomic:
        os.replace(target, path)


# ---- reading ----------------------------------------------------------------

class _Reader:
    __slots__ = ("f", "path")

    def __init__(self, f, path: str):
        self.f = f
        self.path = path

    def raw(self, size: int) -> bytes:
        data = self.f.read(size)
        if len(data) != size:
            raise G5mError(f"{self.path}: truncated at {self.f.tell()}")
        return data

    def u32(self) -> int:
        return struct.unpack("<I", self.raw(4))[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.raw(4))[0]

    def f32(self) -> float:
        return struct.unpack("<f", self.raw(4))[0]

    def vec(self, count: int) -> tuple[float, ...]:
        return struct.unpack(f"<{count}f", self.raw(count * 4))


def read_g5m(path: str) -> list[GameScene]:
    with open(path, "rb") as f:
        r = _Reader(f, path)
        if r.raw(4) != MAGIC:
            raise G5mError(f"{path}: not a G5M1 file")
        version = r.u32()
        if version not in READ_VERSIONS:
            raise G5mError(f"{path}: unsupported G5M version {version}")
        scene_count = r.u32()
        if scene_count > 64:
            raise G5mError(f"{path}: too many scenes ({scene_count})")
        scenes = []
        for _ in range(scene_count):
            scene = GameScene()
            scene.form_id = r.u32()
            scene.grid_x = r.i32()
            scene.grid_y = r.i32()
            scene.flags = r.u32()
            scene.water_height = r.f32()
            scene.spawn = r.vec(3)
            scene.spawn_yaw = r.f32()
            cell_count = r.u32()
            if cell_count > 4096:
                raise G5mError(f"{path}: too many cells ({cell_count})")
            for _ in range(cell_count):
                cell = GameCell()
                cell.form_id = r.u32()
                cell.gx = r.i32()
                cell.gy = r.i32()
                cell.flags = r.u32()
                cell.terrain = list(r.vec(TERRAIN_POINTS))
                door_count = r.u32()
                if door_count > 65536:
                    raise G5mError(f"{path}: too many doors ({door_count})")
                for _ in range(door_count):
                    values = DOOR_RECORD.unpack(r.raw(DOOR_RECORD.size))
                    door = GameDoor()
                    door.form_id = values[0]
                    door.pos = tuple(values[1:4])
                    door.yaw = values[4]
                    door.aabb = tuple(values[5:11])
                    door.dest_scene = values[11]
                    door.dest_cell = values[12]
                    door.dest_pos = tuple(values[13:16])
                    door.dest_yaw = values[16]
                    door.locked = bool(values[17])
                    cell.doors.append(door)
                shape_count = r.u32()
                if shape_count > 65536:
                    raise G5mError(f"{path}: too many shapes ({shape_count})")
                for _ in range(shape_count):
                    values = SHAPE_HEADER.unpack(r.raw(SHAPE_HEADER.size))
                    shape = GameShape()
                    shape.type = values[0]
                    shape.transform = tuple(values[1:17])
                    shape.dims = tuple(values[17:20])
                    shape.bounds = tuple(values[20:26])
                    vertex_count = values[26]
                    if vertex_count > 1 << 20:
                        raise G5mError(f"{path}: shape has {vertex_count} verts")
                    shape.vertices = list(r.vec(vertex_count * 3))
                    index_count = r.u32()
                    if index_count > 1 << 21:
                        raise G5mError(f"{path}: shape has {index_count} indices")
                    if index_count:
                        shape.indices = list(
                            struct.unpack(f"<{index_count}H",
                                          r.raw(index_count * 2)))
                    cell.shapes.append(shape)
                if version >= 3:
                    dynamic_count = r.u32()
                    if dynamic_count > 65536:
                        raise G5mError(
                            f"{path}: too many dynamic objects "
                            f"({dynamic_count})")
                    for _ in range(dynamic_count):
                        values = DYNAMIC_RECORD.unpack(
                            r.raw(DYNAMIC_RECORD.size))
                        dyn = GameDynamic()
                        dyn.form_id = values[0]
                        dyn.base_form_id = values[1]
                        dyn.flags = values[2]
                        dyn.body_type = values[3]
                        dyn.shape_type = values[4]
                        dyn.position = tuple(values[5:8])
                        dyn.rotation = tuple(values[8:12])
                        dyn.shape_data = tuple(values[12:20])
                        dyn.mass = values[20]
                        dyn.friction = values[21]
                        dyn.restitution = values[22]
                        dyn.material = values[23]
                        dyn.interaction_flags = values[24]
                        dyn.breakable_id = values[25]
                        dyn.linked_reference = values[26]
                        cell.dynamics.append(dyn)
                if version >= 4:
                    npc_count = r.u32()
                    if npc_count > 65536:
                        raise G5mError(
                            f"{path}: too many npcs ({npc_count})")
                    for _ in range(npc_count):
                        values = NPC_RECORD.unpack(r.raw(NPC_RECORD.size))
                        npc = GameNpc()
                        npc.form_id = values[0]
                        npc.base_form_id = values[1]
                        npc.flags = values[2]
                        npc.pos = tuple(values[3:6])
                        npc.yaw = values[6]
                        npc.health = values[7]
                        npc.radius = values[8]
                        npc.height = values[9]
                        npc.name = values[10].split(b"\0", 1)[0].decode(
                            "ascii", "replace")
                        cell.npcs.append(npc)
                if version >= 5:
                    item_count = r.u32()
                    if item_count > 65536:
                        raise G5mError(
                            f"{path}: too many items ({item_count})")
                    for _ in range(item_count):
                        values = ITEM_RECORD.unpack(r.raw(ITEM_RECORD.size))
                        item = GameItem()
                        item.form_id = values[0]
                        item.base_form_id = values[1]
                        item.flags = values[2]
                        item.pos = tuple(values[3:6])
                        item.rot = tuple(values[6:9])
                        item.count = values[9]
                        item.value = values[10]
                        item.weight = values[11]
                        cell.items.append(item)
                    container_count = r.u32()
                    if container_count > 65536:
                        raise G5mError(
                            f"{path}: too many containers "
                            f"({container_count})")
                    for _ in range(container_count):
                        form_id, base_id, stacks = CONTAINER_HEADER.unpack(
                            r.raw(CONTAINER_HEADER.size))
                        if stacks > 4096:
                            raise G5mError(
                                f"{path}: container has {stacks} stacks")
                        entries = [ITEM_ENTRY.unpack(r.raw(ITEM_ENTRY.size))
                                   for _ in range(stacks)]
                        cell.containers.append(
                            GameContainer(form_id, base_id, entries))
                    holder_count = r.u32()
                    if holder_count > 65536:
                        raise G5mError(
                            f"{path}: too many npc inventories "
                            f"({holder_count})")
                    by_id = {npc.form_id: npc for npc in cell.npcs}
                    for _ in range(holder_count):
                        npc_id, stacks = NPC_ITEMS_HEADER.unpack(
                            r.raw(NPC_ITEMS_HEADER.size))
                        if stacks > 4096:
                            raise G5mError(
                                f"{path}: npc has {stacks} stacks")
                        entries = [ITEM_ENTRY.unpack(r.raw(ITEM_ENTRY.size))
                                   for _ in range(stacks)]
                        npc = by_id.get(npc_id)
                        if npc is not None:
                            npc.items = [(int(i), int(c)) for i, c in entries]
                scene.cells.append(cell)
            scene.lod_aabb = r.vec(6)
            scenes.append(scene)
        trailing = f.read(1)
        if trailing:
            raise G5mError(f"{path}: trailing data after scenes")
        return scenes
