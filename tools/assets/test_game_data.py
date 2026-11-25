#!/usr/bin/env python3
"""Unit tests for the G5M1 game-data sidecar (no game files required).

Run with:
    python tools/assets/test_game_data.py
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import game_data


def make_scene():
    cell = game_data.GameCell(form_id=0x000DAEBB, gx=-18, gy=0,
                              flags=game_data.CELL_HAS_TERRAIN)
    # Flat terrain at 1000 plus a ramp along x: 1000 + ix.
    cell.terrain = [1000.0 + (i % game_data.TERRAIN_GRID)
                    for i in range(game_data.TERRAIN_POINTS)]
    cell.doors.append(game_data.GameDoor(
        form_id=0x00108546, pos=(1.0, 2.0, 3.0), yaw=1.5,
        aabb=(-63.0, -62.0, 3.0, 65.0, 66.0, 131.0),
        dest_scene=0, dest_cell=0, dest_pos=(4.0, 5.0, 6.0),
        dest_yaw=-1.5, locked=True))
    cell.shapes.append(game_data.GameShape(
        type_=game_data.SHAPE_BOX,
        dims=(32.0, 32.0, 64.0),
        bounds=(-32.0, -32.0, -64.0, 32.0, 32.0, 64.0),
        vertices=[0.0, 0.0, 0.0],
        indices=[0, 0, 0]))
    cell.dynamics.append(game_data.GameDynamic(
        form_id=0x0010C1D2, base_form_id=0x0001F96A,
        flags=game_data.FLAG_PICKUP | game_data.FLAG_PUSH,
        body_type=game_data.BODY_DYNAMIC,
        shape_type=game_data.SHAPE_BOX,
        position=(100.0, 200.0, 1000.0),
        rotation=(0.0, 0.0, 0.3826834, 0.9238795),
        shape_data=(8.0, 8.0, 4.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        mass=12.5, friction=0.55, restitution=0.2, material=3,
        interaction_flags=game_data.ACTION_PICKUP | game_data.ACTION_THROW,
        breakable_id=0, linked_reference=0x0010C1D2))
    cell.dynamics.append(game_data.GameDynamic(
        form_id=0x0010C1D3, base_form_id=0x0001F96B,
        flags=game_data.FLAG_DOOR | game_data.FLAG_LOCKED,
        body_type=game_data.BODY_KINEMATIC,
        shape_type=game_data.SHAPE_SPHERE,
        position=(-5.0, 7.5, 1002.0),
        shape_data=(6.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0),
        mass=0.0, friction=0.9, restitution=0.0, material=1,
        interaction_flags=game_data.ACTION_ACTIVATE,
        breakable_id=7, linked_reference=0x00108546))
    cell.npcs.append(game_data.GameNpc(
        form_id=0x0010D2A1, base_form_id=0x000E77E1,
        flags=game_data.NPC_FLAG_FRIENDLY,
        pos=(120.0, 240.0, 1000.0), yaw=0.75, health=50.0,
        radius=16.0, height=72.0, name="Ringo"))
    cell.npcs.append(game_data.GameNpc(
        form_id=0x0010D2A2, base_form_id=0x000E77E2,
        flags=game_data.NPC_FLAG_HOSTILE | game_data.NPC_FLAG_PERSISTENT,
        pos=(-60.0, 80.0, 1002.0), yaw=-2.0, health=35.0,
        radius=24.0, height=48.0, name="Coyote"))
    scene = game_data.GameScene(form_id=0x000DA726, grid_x=-18, grid_y=0,
                                flags=game_data.SCENE_EXTERIOR |
                                game_data.SCENE_HAS_WATER)
    scene.water_height = 3000.0
    scene.spawn = (10.0, 20.0, 1030.0)
    scene.spawn_yaw = math.pi / 2
    scene.cells = [cell]
    scene.lod_aabb = (-1.0, -2.0, -3.0, 4.0, 5.0, 6.0)
    return scene


class _FakeCell:
    def __init__(self, form_id, interior=False):
        self.form_id = form_id
        self.is_interior = interior


class _FakeRef:
    def __init__(self, form_id, dest_id=None, cell=None):
        self.form_id = form_id
        self.teleport = None
        if dest_id is not None:
            self.teleport = type("T", (), {"dest_id": dest_id})()
        self.cell = cell


class _FakeEsm:
    def __init__(self):
        self.refs = {}
        self.cells = {}

    def add(self, ref, cell):
        self.refs[ref.form_id] = ref
        self.cells[ref.form_id] = cell

    def ref(self, form_id):
        return self.refs.get(form_id)

    def cell_of_ref(self, ref):
        return self.cells.get(ref.form_id) if ref else None


class DoorDestinationTests(unittest.TestCase):
    def test_same_cell(self):
        esm = _FakeEsm()
        dest = _FakeRef(2, cell=_FakeCell(0x10))
        esm.add(dest, _FakeCell(0x10))
        door = _FakeRef(1, dest_id=2)
        self.assertEqual(game_data.door_destination(esm, door, {0x10}),
                         (game_data.DOOR_SAME_CELL, 0x10))

    def test_exterior_and_interior(self):
        esm = _FakeEsm()
        ext = _FakeRef(2, cell=_FakeCell(0x20))
        esm.add(ext, _FakeCell(0x20))
        door = _FakeRef(1, dest_id=2)
        self.assertEqual(game_data.door_destination(esm, door),
                         (game_data.DOOR_EXTERIOR, 0x20))
        inside = _FakeRef(3, cell=_FakeCell(0x30, interior=True))
        esm.add(inside, _FakeCell(0x30, interior=True))
        door2 = _FakeRef(4, dest_id=3)
        self.assertEqual(game_data.door_destination(esm, door2),
                         (game_data.DOOR_INTERIOR, 0x30))

    def test_unresolved(self):
        esm = _FakeEsm()
        door = _FakeRef(1, dest_id=99)
        self.assertEqual(game_data.door_destination(esm, door),
                         (game_data.DOOR_UNKNOWN, game_data.DOOR_UNKNOWN))
        self.assertEqual(game_data.door_destination(esm, None),
                         (game_data.DOOR_UNKNOWN, game_data.DOOR_UNKNOWN))


class G5mTests(unittest.TestCase):
    def test_roundtrip(self):
        scene = make_scene()
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "area.game")
            game_data.write_g5m(path, [scene])
            loaded = game_data.read_g5m(path)
        self.assertEqual(len(loaded), 1)
        out = loaded[0]
        self.assertEqual(out.form_id, scene.form_id)
        self.assertEqual((out.grid_x, out.grid_y), (-18, 0))
        self.assertTrue(out.is_exterior)
        self.assertAlmostEqual(out.water_height, 3000.0)
        self.assertEqual(out.spawn, (10.0, 20.0, 1030.0))
        self.assertAlmostEqual(out.spawn_yaw, math.pi / 2, places=6)
        self.assertEqual(out.lod_aabb, scene.lod_aabb)
        self.assertEqual(len(out.cells), 1)
        cell = out.cells[0]
        self.assertEqual(cell.form_id, 0x000DAEBB)
        self.assertTrue(cell.has_terrain)
        self.assertEqual(len(cell.terrain), game_data.TERRAIN_POINTS)
        self.assertEqual(cell.terrain[5], 1005.0)
        self.assertEqual(len(cell.doors), 1)
        door = cell.doors[0]
        self.assertEqual(door.form_id, 0x00108546)
        self.assertEqual(door.pos, (1.0, 2.0, 3.0))
        self.assertAlmostEqual(door.yaw, 1.5)
        self.assertEqual(door.dest_scene, 0)
        self.assertEqual(door.dest_cell, 0)
        self.assertEqual(door.dest_pos, (4.0, 5.0, 6.0))
        self.assertTrue(door.locked)
        self.assertEqual(len(cell.shapes), 1)
        shape = cell.shapes[0]
        self.assertEqual(shape.type, game_data.SHAPE_BOX)
        self.assertEqual(shape.dims, (32.0, 32.0, 64.0))
        self.assertEqual(shape.bounds, (-32.0, -32.0, -64.0,
                                         32.0, 32.0, 64.0))
        self.assertEqual(shape.vertices, [0.0, 0.0, 0.0])
        self.assertEqual(shape.indices, [0, 0, 0])
        self.assertEqual(len(cell.dynamics), 2)
        dyn = cell.dynamics[0]
        self.assertEqual(dyn.form_id, 0x0010C1D2)
        self.assertEqual(dyn.base_form_id, 0x0001F96A)
        self.assertEqual(dyn.body_type, game_data.BODY_DYNAMIC)
        self.assertEqual(dyn.shape_type, game_data.SHAPE_BOX)
        self.assertEqual(dyn.position, (100.0, 200.0, 1000.0))
        for got, want in zip(dyn.rotation, (0.0, 0.0, 0.3826834, 0.9238795)):
            self.assertAlmostEqual(got, want, places=6)
        self.assertEqual(dyn.half_extents, (8.0, 8.0, 4.0))
        self.assertAlmostEqual(dyn.mass, 12.5)
        self.assertAlmostEqual(dyn.friction, 0.55)
        self.assertAlmostEqual(dyn.restitution, 0.2)
        self.assertEqual(dyn.material, 3)
        self.assertEqual(dyn.interaction_flags,
                         game_data.ACTION_PICKUP | game_data.ACTION_THROW)
        self.assertEqual(dyn.linked_reference, 0x0010C1D2)
        door_body = cell.dynamics[1]
        self.assertEqual(door_body.body_type, game_data.BODY_KINEMATIC)
        self.assertEqual(door_body.shape_type, game_data.SHAPE_SPHERE)
        self.assertEqual(door_body.breakable_id, 7)
        self.assertEqual(door_body.linked_reference, 0x00108546)
        self.assertEqual(len(cell.npcs), 2)
        npc = cell.npcs[0]
        self.assertEqual(npc.form_id, 0x0010D2A1)
        self.assertEqual(npc.base_form_id, 0x000E77E1)
        self.assertEqual(npc.flags, game_data.NPC_FLAG_FRIENDLY)
        self.assertEqual(npc.pos, (120.0, 240.0, 1000.0))
        self.assertAlmostEqual(npc.yaw, 0.75)
        self.assertAlmostEqual(npc.health, 50.0)
        self.assertAlmostEqual(npc.radius, 16.0)
        self.assertAlmostEqual(npc.height, 72.0)
        self.assertEqual(npc.name, "Ringo")
        hostile = cell.npcs[1]
        self.assertEqual(hostile.flags,
                         game_data.NPC_FLAG_HOSTILE |
                         game_data.NPC_FLAG_PERSISTENT)
        self.assertEqual(hostile.name, "Coyote")

    def test_version_two_still_reads(self):
        """A v2 file has no dynamic or NPC section; the reader accepts it."""
        scene = make_scene()
        for cell in scene.cells:
            cell.dynamics = []
            cell.npcs = []
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "v4.game")
            game_data.write_g5m(path, [scene])
            with open(path, "rb") as f:
                blob = bytearray(f.read())
        # Strip the dynamic, NPC, item, container and holder counts that sit
        # before the trailing 6-float lod_aabb, then relabel as version 2.
        blob = blob[:-44] + blob[-24:]
        blob[4:8] = (2).to_bytes(4, "little")
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "v2.game")
            with open(path, "wb") as f:
                f.write(blob)
            loaded = game_data.read_g5m(path)
        self.assertEqual(len(loaded), 1)
        cell = loaded[0].cells[0]
        self.assertEqual(cell.dynamics, [])
        self.assertEqual(cell.npcs, [])
        self.assertEqual(len(cell.shapes), 1)
        self.assertEqual(loaded[0].lod_aabb, (-1.0, -2.0, -3.0, 4.0, 5.0, 6.0))

    def test_version_three_still_reads(self):
        """A v3 file has no NPC section; the reader must accept it."""
        scene = make_scene()
        for cell in scene.cells:
            cell.npcs = []
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "v4.game")
            game_data.write_g5m(path, [scene])
            with open(path, "rb") as f:
                blob = bytearray(f.read())
        # Strip the NPC, item, container and holder counts that sit before the
        # trailing lod_aabb.
        blob = blob[:-40] + blob[-24:]
        blob[4:8] = (3).to_bytes(4, "little")
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "v3.game")
            with open(path, "wb") as f:
                f.write(blob)
            loaded = game_data.read_g5m(path)
        self.assertEqual(len(loaded), 1)
        cell = loaded[0].cells[0]
        self.assertEqual(cell.npcs, [])
        self.assertEqual(len(cell.dynamics), 2)
        self.assertEqual(len(cell.shapes), 1)

    def test_bad_npc_count(self):
        scene = make_scene()
        for cell in scene.cells:
            cell.npcs = []
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "bad.game")
            game_data.write_g5m(path, [scene])
            with open(path, "rb") as f:
                blob = bytearray(f.read())
        # The NPC count is the u32 just before the trailing lod_aabb.
        offset = len(blob) - 28
        blob[offset:offset + 4] = (0xFFFFFFFF).to_bytes(4, "little")
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "bad.game")
            with open(path, "wb") as f:
                f.write(blob)
            with self.assertRaises(game_data.G5mError):
                game_data.read_g5m(path)

    def test_npc_name_is_bounded(self):
        scene = make_scene()
        scene.cells[0].npcs = [game_data.GameNpc(
            form_id=0x0010D2A3, name="LONG" * 20)]
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "name.game")
            game_data.write_g5m(path, [scene])
            loaded = game_data.read_g5m(path)
        name = loaded[0].cells[0].npcs[0].name
        self.assertLessEqual(len(name), game_data.NPC_NAME_MAX - 1)
        self.assertTrue(name.startswith("LONGLONG"))

    def test_bad_dynamic_count(self):
        scene = make_scene()
        for cell in scene.cells:
            cell.dynamics = []
            cell.npcs = []
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "bad.game")
            game_data.write_g5m(path, [scene])
            with open(path, "rb") as f:
                blob = bytearray(f.read())
        # The dynamic count is the u32 two words before the trailing
        # lod_aabb (the NPC count follows it).
        offset = len(blob) - 32
        blob[offset:offset + 4] = (0xFFFFFFFF).to_bytes(4, "little")
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "bad.game")
            with open(path, "wb") as f:
                f.write(blob)
            with self.assertRaises(game_data.G5mError):
                game_data.read_g5m(path)

    def test_unsupported_version(self):
        scene = make_scene()
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "v9.game")
            game_data.write_g5m(path, [scene])
            with open(path, "rb") as f:
                blob = bytearray(f.read())
        blob[4:8] = (9).to_bytes(4, "little")
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "v9.game")
            with open(path, "wb") as f:
                f.write(blob)
            with self.assertRaises(game_data.G5mError):
                game_data.read_g5m(path)

    def test_dynamic_shape_data_length(self):
        with self.assertRaises(game_data.G5mError):
            game_data.GameDynamic(shape_data=(1.0, 2.0, 3.0))

    def test_bad_magic(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.game")
            with open(path, "wb") as f:
                f.write(b"NOPE")
            with self.assertRaises(game_data.G5mError):
                game_data.read_g5m(path)

    def test_terrain_height_matches_triangle_split(self):
        scene = make_scene()
        cell = scene.cells[0]
        cell.gx = cell.gy = 0
        # 0,0 has h00=1000, h10=1001, h01=1000; centre of triangle A.
        self.assertAlmostEqual(game_data.terrain_height(cell, 0.0, 0.0), 1000.0)
        self.assertAlmostEqual(game_data.terrain_height(cell, 64.0, 0.0), 1000.5)
        self.assertAlmostEqual(game_data.terrain_height(cell, 0.0, 64.0), 1000.0)
        # On the shared diagonal both triangles agree: 1000.5.
        h = game_data.terrain_height(cell, 64.0, 64.0)
        self.assertAlmostEqual(h, 1000.5)
        # Inside triangle B, away from the diagonal.
        h = game_data.terrain_height(cell, 96.0, 96.0)
        self.assertAlmostEqual(h, 1001.0 * 0.75 + 1000.0 * 0.75 +
                               1001.0 * (1.0 - 0.75 - 0.75))

    def test_terrain_from_mesh(self):
        class Mesh:
            terrain = True
            vertices = [(float(i), 0.0, float(i) + 0.5)
                        for i in range(game_data.TERRAIN_POINTS)]

        grid = game_data.terrain_from_mesh(Mesh())
        self.assertEqual(len(grid), game_data.TERRAIN_POINTS)
        self.assertAlmostEqual(grid[10], 10.5)
        Mesh.terrain = False
        self.assertIsNone(game_data.terrain_from_mesh(Mesh()))

    def test_door_aabb(self):
        lo_x, lo_y, lo_z, hi_x, hi_y, hi_z = game_data.door_aabb(
            (10.0, 20.0, 30.0), 0.0)
        self.assertEqual((lo_x, lo_y, lo_z), (-54.0, -44.0, 30.0))
        self.assertEqual((hi_x, hi_y, hi_z), (74.0, 84.0, 158.0))

    def test_box_bounds(self):
        transform = list(game_data.identity())
        transform[3], transform[7], transform[11] = 10.0, 20.0, 30.0
        lo_x, lo_y, lo_z, hi_x, hi_y, hi_z = game_data.box_bounds(
            transform, (2.0, 3.0, 4.0))
        self.assertEqual((lo_x, lo_y, lo_z), (8.0, 17.0, 26.0))
        self.assertEqual((hi_x, hi_y, hi_z), (12.0, 23.0, 34.0))

    def test_points_bounds(self):
        self.assertEqual(game_data.points_bounds(
            [(1.0, 2.0, 3.0), (-1.0, 5.0, 0.0)]),
            (-1.0, 2.0, 0.0, 1.0, 5.0, 3.0))


if __name__ == "__main__":
    unittest.main()
