#!/usr/bin/env python3
"""Tests for the M5 world converter helpers."""

import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import convert_cell
import convert_world
import esm
import f3m


class FakeEsm:
    def __init__(self, cells, lands):
        self._cells = cells
        self._lands = lands

    def exterior_cells(self, world_id=None):
        return list(self._cells)

    def land(self, cell):
        return self._lands.get(cell.form_id)


class WorldConvertTests(unittest.TestCase):
    def test_parse_region(self):
        self.assertIsNone(convert_world.parse_region(None))
        self.assertEqual(convert_world.parse_region("1,2,3,4"), (1, 2, 3, 4))
        self.assertEqual(convert_world.parse_region("4,3,1,2"), (1, 2, 4, 3))
        with self.assertRaises(ValueError):
            convert_world.parse_region("1,2,3")

    def test_cell_paths_and_lod_path(self):
        scene, game, report = convert_world.cell_paths("D:/world", -18, 0)
        self.assertTrue(scene.replace("\\", "/").endswith("cells/-18_0.f3m"))
        self.assertTrue(game.replace("\\", "/").endswith("cells/-18_0.game"))
        self.assertTrue(report.replace("\\", "/").endswith("cells/-18_0.json"))
        self.assertTrue(convert_world.lod_path("D:/world", -20, 4)
                        .replace("\\", "/").endswith("lod/-20_4.f3m"))

    def test_interior_paths_are_derived_from_form_id(self):
        scene, game = convert_world.interior_paths("D:/world", 0x106185)
        self.assertTrue(scene.replace("\\", "/")
                        .endswith("interiors/00106185.f3m"))
        self.assertTrue(game.replace("\\", "/")
                        .endswith("interiors/00106185.game"))

    def test_read_f3m_bounds_reads_header_only(self):
        mesh = convert_cell.nif_mod.Mesh()
        mesh.vertices = [(1.0, 2.0, 3.0), (4.0, 5.0, 6.0), (7.0, 8.0, 9.0)]
        mesh.indices = [0, 1, 2]
        mesh.uvs = [(0.0, 0.0)] * 3
        mesh.normals = [(0.0, 0.0, 1.0)] * 3
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [mesh])
            lo, hi = convert_world.read_f3m_bounds(path)
        self.assertEqual(lo, [1.0, 2.0, 3.0])
        self.assertEqual(hi, [7.0, 8.0, 9.0])

    def _cell(self, form_id, gx, gy):
        cell = esm.CellInfo(form_id)
        cell.grid_x = gx
        cell.grid_y = gy
        return cell

    def test_terrain_edges_average_neighbour_values(self):
        left = self._cell(1, 0, 0)
        right = self._cell(2, 1, 0)
        land_left = esm.LandInfo(1)
        land_left.heights = [100.0] * (esm.LAND_GRID * esm.LAND_GRID)
        land_right = esm.LandInfo(2)
        land_right.heights = [200.0] * (esm.LAND_GRID * esm.LAND_GRID)
        edges = convert_world.TerrainEdges(
            FakeEsm([left, right], {1: land_left, 2: land_right}), 0)
        mesh_left = convert_cell.land_mesh(land_left, left)
        mesh_right = convert_cell.land_mesh(land_right, right)
        edges.blend(mesh_left, left)
        edges.blend(mesh_right, right)
        # The shared edge is the mean of both cells; interior vertices keep
        # their own height.
        self.assertAlmostEqual(mesh_left.vertices[32][2], 150.0)
        self.assertAlmostEqual(mesh_right.vertices[0][2], 150.0)
        self.assertAlmostEqual(mesh_left.vertices[16][2], 100.0)
        self.assertAlmostEqual(mesh_right.vertices[16][2], 200.0)

    def test_collect_interiors_follows_region_doors(self):
        class Cell:
            def __init__(self, form_id, gx, gy, interior=False):
                self.form_id = form_id
                self.grid_x = gx
                self.grid_y = gy
                self.is_interior = interior

        class Ref:
            def __init__(self, form_id, base_id, x, y, dest=None):
                self.form_id = form_id
                self.base_id = base_id
                self.x = x
                self.y = y
                self.teleport = None
                if dest is not None:
                    self.teleport = type("T", (), {
                        "dest_id": dest, "x": 10.0, "y": 20.0, "z": 30.0,
                        "rz": 0.5})()

        class Form:
            signature = "DOOR"

        class Fake:
            def __init__(self):
                self.refs_by_id = {}
                self.by_id = {}
                self.cells = {}

            def form(self, form_id):
                return Form() if form_id == 0xAA else None

            def ref(self, form_id):
                return self.by_id.get(form_id)

            def refs(self, cell):
                return []

            def cell_by_formid(self, form_id):
                return self.cells.get(form_id)

            def cell_of_ref(self, ref):
                return getattr(ref, "cell", None)

        esm = Fake()
        door = Ref(1, 0xAA, 100.0, 200.0, dest=2)
        dest = Ref(2, 0xBB, 0.0, 0.0)
        dest_cell = Cell(0x106185, 0, 0, interior=True)
        dest.cell = dest_cell
        esm.refs_by_id = {1: door, 2: dest}
        esm.by_id = {1: door, 2: dest}
        esm.cells = {0x106185: dest_cell}
        cell = Cell(0xDAEB9, 0, 0)
        found = convert_world.collect_interiors(
            esm, [cell], refs_by_cell={cell.form_id: [door]})
        self.assertIn(0x106185, found)
        self.assertEqual(found[0x106185]["pos"], (10.0, 20.0, 30.0))
        self.assertEqual(found[0x106185]["doors"], 1)

    def test_signature_changes_with_budget(self):
        class Args:
            pass
        args = Args()
        args.max_texture = 64
        args.max_normal = 32
        args.max_detail = 256
        args.max_model_triangles = 20000
        args.max_cell_triangles = 20000
        args.signatures = None
        args.no_land = False
        args.no_water = False
        args.no_normal_maps = False
        args.no_textures = False
        args.bake_terrain = True
        args.terrain_bake_size = 512
        args.terrain_tiling = 2.0
        args.terrain_texture_size = 128
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"test")
            path = f.name
        try:
            first = convert_world.conversion_signature(path, args)
            args.max_cell_triangles = 15000
            second = convert_world.conversion_signature(path, args)
            args.bake_terrain = False
            third = convert_world.conversion_signature(path, args)
        finally:
            os.unlink(path)
        self.assertNotEqual(first, second)
        self.assertNotEqual(first, third)


class FakeTeleport:
    def __init__(self, x, y, z, rz):
        self.x, self.y, self.z, self.rz = x, y, z, rz


class FakeRef:
    def __init__(self, teleport=None):
        self.teleport = teleport


class FakeDoorEsm:
    """Minimal ESM stub for the --spawn-door resolver."""

    def __init__(self, cells):
        self._cells = cells

    def cell_by_edid(self, edid):
        return self._cells.get(edid.lower())

    def refs(self, cell):
        return cell


class SpawnDoorTests(unittest.TestCase):
    def test_uses_the_xtel_landing_position(self):
        # A door reference sits inside its frame; XTEL is the ground in front
        # of it.  Spawning on the reference buries the player in the wall.
        cell = [FakeRef(), FakeRef(FakeTeleport(-73162.9, 1312.4, 8686.4, 1.27))]
        esm_stub = FakeDoorEsm({"gsdocmitchellhouse": cell})
        pos, yaw = convert_world.door_spawn(esm_stub, "GSDocMitchellHouse")
        self.assertEqual(pos, [-73162.9, 1312.4, 8686.4])
        self.assertAlmostEqual(yaw, 1.27)

    def test_unknown_cell_returns_none(self):
        esm_stub = FakeDoorEsm({})
        self.assertIsNone(convert_world.door_spawn(esm_stub, "NoSuchCell"))

    def test_cell_without_doors_returns_none(self):
        esm_stub = FakeDoorEsm({"empty": [FakeRef()]})
        self.assertIsNone(convert_world.door_spawn(esm_stub, "Empty"))

    def test_find_spawn_prefers_the_door_over_the_cell_centre(self):
        cell = [FakeRef(FakeTeleport(10.0, 20.0, 30.0, 0.5))]
        esm_stub = FakeDoorEsm({"start": cell})
        pos, yaw = convert_world.find_spawn(esm_stub, [], None, "Start")
        self.assertEqual(pos, [10.0, 20.0, 30.0])
        self.assertAlmostEqual(yaw, 0.5)

    def test_find_spawn_falls_back_when_the_door_is_missing(self):
        esm_stub = FakeDoorEsm({})
        pos, _yaw = convert_world.find_spawn(esm_stub, [], None, "NoSuchCell")
        self.assertEqual(pos, [0.0, 0.0, 0.0])


if __name__ == "__main__":
    unittest.main()
