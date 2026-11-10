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

    def test_signature_changes_with_budget(self):
        class Args:
            pass
        args = Args()
        args.max_texture = 64
        args.max_normal = 32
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


if __name__ == "__main__":
    unittest.main()
