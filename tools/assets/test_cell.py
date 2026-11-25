#!/usr/bin/env python3
"""Unit tests for the cell converter (no game files required).

Run with:
    python tools/assets/test_cell.py
"""

from __future__ import annotations

import math
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import convert_area
import convert_cell
import esm as esm_mod
import f3m
import game_data
import nif


def make_mesh(name="m", texture="textures/a.dds", vertices=3,
              material_alpha=1.0, alpha_blend=False, alpha_test=False,
              unlit=False, normal_texture=None, alpha_threshold=128,
              two_sided=False, material_emissive=(0.0, 0.0, 0.0),
              alpha_func=4, blend_src=6, blend_dst=7):
    mesh = nif.Mesh()
    mesh.name = name
    mesh.texture = texture
    mesh.material_emissive = material_emissive
    mesh.material_alpha = material_alpha
    mesh.alpha_blend = alpha_blend
    mesh.alpha_test = alpha_test
    mesh.alpha_threshold = alpha_threshold
    mesh.alpha_func = alpha_func
    mesh.blend_src = blend_src
    mesh.blend_dst = blend_dst
    mesh.unlit = unlit
    mesh.normal_texture = normal_texture
    mesh.two_sided = two_sided
    for i in range(vertices):
        mesh.vertices.append((float(i), 0.0, 0.0))
        mesh.normals.append((0.0, 0.0, 1.0))
        mesh.uvs.append((0.0, 0.0))
    mesh.indices = list(range(vertices))
    return mesh


class RefMatrixTests(unittest.TestCase):
    def test_translation(self):
        ref = type("Ref", (), {"x": 10.0, "y": -2.0, "z": 3.0,
                               "rx": 0.0, "ry": 0.0, "rz": 0.0, "scale": 1.0})
        m = convert_cell.ref_matrix(ref)
        self.assertEqual(nif.transform_point(m, (1.0, 1.0, 1.0)),
                         (11.0, -1.0, 4.0))

    def test_rotation_z(self):
        ref = type("Ref", (), {"x": 0.0, "y": 0.0, "z": 0.0,
                               "rx": 0.0, "ry": 0.0,
                               "rz": math.pi / 2, "scale": 1.0})
        m = convert_cell.ref_matrix(ref)
        x, y, z = nif.transform_point(m, (1.0, 0.0, 0.0))
        # Engine convention: clockwise about z, (1,0) -> (0,-1).
        self.assertAlmostEqual(x, 0.0, places=6)
        self.assertAlmostEqual(y, -1.0, places=6)
        self.assertAlmostEqual(z, 0.0, places=6)

    def test_rotation_x_and_scale(self):
        ref = type("Ref", (), {"x": 0.0, "y": 0.0, "z": 0.0,
                               "rx": math.pi / 2, "ry": 0.0, "rz": 0.0,
                               "scale": 2.0})
        m = convert_cell.ref_matrix(ref)
        x, y, z = nif.transform_point(m, (1.0, 1.0, 0.0))
        self.assertAlmostEqual(x, 2.0, places=6)
        self.assertAlmostEqual(y, 0.0, places=6)
        self.assertAlmostEqual(z, -2.0, places=6)

    def test_rotation_order_is_not_commutative_zyx(self):
        # x=90, y=90, z=0: Rx(-90) Ry(-90) (1,0,0) = (0,1,0).  The old
        # Rz*Ry*Rx product gave (0,0,-1), so this separates the two.
        ref = type("Ref", (), {"x": 0.0, "y": 0.0, "z": 0.0,
                               "rx": math.pi / 2, "ry": math.pi / 2,
                               "rz": 0.0, "scale": 1.0})
        m = convert_cell.ref_matrix(ref)
        x, y, z = nif.transform_point(m, (1.0, 0.0, 0.0))
        self.assertAlmostEqual(x, 0.0, places=6)
        self.assertAlmostEqual(y, 1.0, places=6)
        self.assertAlmostEqual(z, 0.0, places=6)

    def test_normal_rotation_is_normalized(self):
        mesh = make_mesh()
        mesh.normals = [(1.0, 0.0, 0.0)] * len(mesh.vertices)
        ref = type("Ref", (), {"x": 0.0, "y": 0.0, "z": 0.0,
                               "rx": 0.0, "ry": 0.0,
                               "rz": math.pi / 2, "scale": 3.0})
        out = convert_cell.transform_mesh(mesh, convert_cell.ref_matrix(ref))
        for nx, ny, nz in out.normals:
            self.assertAlmostEqual(nx, 0.0, places=6)
            self.assertAlmostEqual(ny, -1.0, places=6)
            self.assertAlmostEqual(nz, 0.0, places=6)


class GroupTests(unittest.TestCase):
    def test_merges_same_material(self):
        a = make_mesh("a", "textures/a.dds")
        b = make_mesh("b", "textures/a.dds")
        b.vertices = [(x + 10.0, y, z) for x, y, z in b.vertices]
        out = convert_cell.group_meshes([a, b])
        self.assertEqual(len(out), 1)
        self.assertEqual(len(out[0].vertices), 6)
        self.assertEqual(len(out[0].indices), 6)
        self.assertEqual(out[0].indices[3:], [3, 4, 5])

    def test_separates_texture_and_alpha(self):
        meshes = [
            make_mesh("opaque", "textures/a.dds"),
            make_mesh("glass", "textures/a.dds", alpha_blend=True),
            make_mesh("other", "textures/b.dds"),
        ]
        out = convert_cell.group_meshes(meshes)
        self.assertEqual(len(out), 3)
        self.assertEqual(convert_cell.out_alpha(meshes[1]), 0.99)

    def test_splits_at_65535_vertices(self):
        a = make_mesh("a", vertices=40000)
        b = make_mesh("b", vertices=40000)
        out = convert_cell.group_meshes([a, b])
        self.assertEqual(len(out), 2)
        self.assertEqual(len(out[0].vertices), 40000)
        self.assertEqual(len(out[1].vertices), 40000)

    def test_separates_material_modes(self):
        meshes = [
            make_mesh("lit", "textures/a.dds"),
            make_mesh("unlit", "textures/a.dds", unlit=True),
            make_mesh("normal", "textures/a.dds",
                      normal_texture="textures/a_n.dds"),
            make_mesh("test", "textures/a.dds", alpha_test=True,
                      alpha_threshold=64),
            make_mesh("test2", "textures/a.dds", alpha_test=True,
                      alpha_threshold=128),
            make_mesh("test3", "textures/a.dds", alpha_test=True,
                      alpha_threshold=64, alpha_func=6),
        ]
        out = convert_cell.group_meshes(meshes)
        self.assertEqual(len(out), 6)
        self.assertEqual(sum(1 for m in out if m.unlit), 1)
        self.assertEqual(sum(1 for m in out if m.normal_texture), 1)
        self.assertEqual(sum(1 for m in out if m.alpha_test), 3)

    def test_unlit_textureless_glow_detection(self):
        glow = make_mesh("UshomRmWindow01:4", texture=None, unlit=True,
                         material_emissive=(1.0, 1.0, 1.0))
        marker = make_mesh("EditorMarker:0", texture=None, unlit=True,
                           material_emissive=(0.47, 0.47, 0.47))
        dark = make_mesh("Plane:0", texture=None, unlit=True)
        self.assertTrue(convert_cell.unlit_textureless_glow(glow))
        self.assertFalse(convert_cell.unlit_textureless_glow(marker))
        self.assertFalse(convert_cell.unlit_textureless_glow(dark))

    def test_separates_blend_modes(self):
        out = convert_cell.group_meshes([
            make_mesh("glass", alpha_blend=True, blend_src=6, blend_dst=7),
            make_mesh("glow", alpha_blend=True, blend_src=6, blend_dst=0),
        ])
        self.assertEqual(len(out), 2)
        self.assertEqual(sorted((m.blend_src, m.blend_dst) for m in out),
                         [(6, 0), (6, 7)])

    def test_separates_alpha_values(self):
        out = convert_cell.group_meshes([
            make_mesh("glass", alpha_blend=True),
            make_mesh("smoke", alpha_blend=True, material_alpha=0.5),
        ])
        self.assertEqual(len(out), 2)
        self.assertEqual(sorted(round(m.material_alpha, 2) for m in out),
                         [0.5, 0.99])

    def test_test_and_blend_keeps_both_flags(self):
        mesh = make_mesh("glass", alpha_blend=True, alpha_test=True,
                         alpha_threshold=32)
        out = convert_cell.group_meshes([mesh])
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0].alpha_test)
        self.assertEqual(out[0].alpha_threshold, 32)
        self.assertEqual(out[0].material_alpha, 0.99)

    def test_decimate_reduces_triangles_and_keeps_attributes(self):
        if not convert_cell.HAVE_DECIMATOR:
            self.skipTest("numpy/niflod not installed")
        n = 12
        mesh = make_mesh("grid", vertices=1)
        mesh.vertices = [(float(x), float(y), 0.0)
                         for y in range(n) for x in range(n)]
        mesh.normals = [(0.0, 0.0, 1.0)] * len(mesh.vertices)
        mesh.uvs = [(x / n, y / n)
                    for y in range(n) for x in range(n)]
        idx = []
        for y in range(n - 1):
            for x in range(n - 1):
                i = y * n + x
                idx += [i, i + 1, i + n, i + 1, i + n + 1, i + n]
        mesh.indices = idx
        stats: dict = {}
        out = convert_cell.decimate_batches([mesh], 0.5, stats=stats)
        self.assertEqual(len(out), 1)
        self.assertLess(len(out[0].indices), len(idx))
        self.assertEqual(len(out[0].vertices), len(out[0].uvs))
        self.assertEqual(len(out[0].vertices), len(out[0].normals))
        self.assertLessEqual(max(out[0].indices), len(out[0].vertices) - 1)
        self.assertEqual(stats["decimator"], "niflod-attribute-aware-qem")
        self.assertEqual(stats["decimated"], 1)
        self.assertEqual(stats["errors"], [])
        self.assertEqual(out[0].texture, mesh.texture)
        self.assertEqual(out[0].material_color, mesh.material_color)

    def test_decimate_skips_terrain_and_water(self):
        if not convert_cell.HAVE_DECIMATOR:
            self.skipTest("numpy/niflod not installed")
        terrain = make_mesh("land", vertices=1)
        terrain.terrain = True
        terrain.indices = [0, 1, 2] * 100
        terrain.vertices = [(float(i), 0.0, 0.0) for i in range(3)]
        terrain.normals = [(0.0, 0.0, 1.0)] * 3
        terrain.uvs = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)]
        stats: dict = {}
        out = convert_cell.decimate_batches([terrain], 0.5, stats=stats)
        self.assertIs(out[0], terrain)
        self.assertEqual(stats["decimated"], 0)
        self.assertEqual(stats["skipped"], 1)

    def test_stats(self):
        out = convert_cell.group_meshes([make_mesh("a"), make_mesh("b")])
        stats = convert_cell.scene_stats(out)
        self.assertEqual(stats["batches"], 1)
        self.assertEqual(stats["vertices"], 6)
        self.assertEqual(stats["triangles"], 2)
        self.assertEqual(stats["normal_maps"], 0)
        self.assertEqual(stats["unlit"], 0)

    def test_split_batches_by_world_bin(self):
        mesh = make_mesh("props", vertices=1)
        mesh.vertices = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0), (0.0, 10.0, 0.0),
                         (5000.0, 0.0, 0.0), (5010.0, 0.0, 0.0),
                         (5000.0, 10.0, 0.0)]
        mesh.normals = [(0.0, 0.0, 1.0)] * 6
        mesh.uvs = [(0.0, 0.0)] * 6
        mesh.indices = [0, 1, 2] * 18 + [3, 4, 5] * 18
        out = convert_cell.split_batches([mesh], 2048.0)
        self.assertEqual(len(out), 2)
        self.assertEqual(sum(len(m.indices) // 3 for m in out), 36)
        for part in out:
            self.assertEqual(len(part.vertices), 3)
            self.assertEqual(part.texture, mesh.texture)
            self.assertTrue(all(i < len(part.vertices) for i in part.indices))
            self.assertLess(
                max(v[0] for v in part.vertices) -
                min(v[0] for v in part.vertices), 2048.0)

    def test_split_leaves_terrain_and_small_batches(self):
        terrain = make_mesh("land", vertices=1)
        terrain.terrain = True
        terrain.vertices = [(0.0, 0.0, 0.0), (10.0, 0.0, 0.0),
                            (0.0, 10.0, 0.0), (5000.0, 0.0, 0.0),
                            (5010.0, 0.0, 0.0), (5000.0, 10.0, 0.0)]
        terrain.normals = [(0.0, 0.0, 1.0)] * 6
        terrain.uvs = [(0.0, 0.0)] * 6
        terrain.indices = [0, 1, 2] * 18 + [3, 4, 5] * 18
        small = make_mesh("small")
        out = convert_cell.split_batches([terrain, small], 2048.0)
        self.assertEqual(len(out), 2)


class AreaTests(unittest.TestCase):
    def test_area_camera_looks_down_from_above(self):
        eye, yaw, pitch = convert_area.area_camera(
            [-100.0, -100.0, 0.0], [100.0, 100.0, 50.0], 1500.0)
        self.assertGreater(eye[2], 50.0)
        self.assertEqual(yaw, 90.0)
        self.assertLess(pitch, 0.0)

    def test_parse_point(self):
        self.assertEqual(convert_area.parse_point("-1.5, 2"), (-1.5, 2.0))

    def test_blend_terrain_edges_includes_corners(self):
        converted = []
        for gy in range(2):
            for gx in range(2):
                cell = esm_mod.CellInfo(0x100 + gx + gy * 2)
                cell.grid_x, cell.grid_y = gx, gy
                mesh = nif.Mesh()
                mesh.terrain = True
                base = 100.0 * (gx + gy * 2)
                for iy in range(33):
                    for ix in range(33):
                        mesh.vertices.append(
                            (gx * 4096.0 + ix * 128.0,
                             gy * 4096.0 + iy * 128.0, base))
                        mesh.uvs.append((0.0, 0.0))
                        mesh.normals.append((0.0, 0.0, 1.0))
                for iy in range(32):
                    for ix in range(32):
                        i0 = iy * 33 + ix
                        mesh.indices.extend(
                            (i0, i0 + 1, i0 + 33, i0 + 1, i0 + 34, i0 + 33))
                converted.append({"cell": cell,
                                  "scene": {"meshes": [mesh]}})
        convert_area.blend_terrain_edges(converted)
        meshes = [item["scene"]["meshes"][0] for item in converted]
        # Shared edge: east of (0,0) == west of (1,0) == 50.
        self.assertAlmostEqual(meshes[0].vertices[32][2], 50.0)
        self.assertAlmostEqual(meshes[1].vertices[0][2], 50.0)
        # Shared corner of four cells: mean(0, 100, 200, 300) == 150.
        self.assertAlmostEqual(meshes[0].vertices[32 * 33 + 32][2], 150.0)
        self.assertAlmostEqual(meshes[3].vertices[0][2], 150.0)
        # Interior vertices keep their original height.
        self.assertAlmostEqual(meshes[0].vertices[16 * 33 + 16][2], 0.0)

    def test_lod_block_keys(self):
        self.assertEqual(convert_area.lod_block_keys({(-18, 0)}, 0), [(-20, 0)])
        blocks = convert_area.lod_block_keys({(-18, 0)}, 1)
        self.assertEqual(len(blocks), 9)
        self.assertIn((-24, -4), blocks)
        self.assertIn((-16, 4), blocks)

    def test_clip_lod_mesh_drops_covered_triangles(self):
        mesh = nif.Mesh()
        mesh.vertices = [
            (10.0, 10.0, 0.0), (20.0, 10.0, 0.0), (10.0, 20.0, 0.0),
            (100.0, 100.0, 0.0), (110.0, 100.0, 0.0), (100.0, 110.0, 0.0),
        ]
        mesh.indices = [0, 1, 2, 3, 4, 5]
        kept = convert_area.clip_lod_mesh(mesh, [(0.0, 0.0, 50.0, 50.0)])
        self.assertEqual(kept, 1)
        self.assertEqual(mesh.indices, [3, 4, 5])

    def test_normalize_texture_path(self):
        self.assertEqual(
            convert_area.normalize_texture_path(
                "Data\\Textures\\Landscape\\LOD\\x.dds"),
            "Textures/Landscape/LOD/x.dds")


class TreeBillboardTests(unittest.TestCase):
    def test_crossed_quads_from_obnd(self):
        form = esm_mod.FormInfo(b"TREE", 0x00011CA7)
        form.edid = "WastelandShrub01"
        form.model = "\\WastelandShrub01.spt"
        form.bounds = (-87, -25, 0, 87, 47, 175)
        import types
        mesh = convert_cell.tree_billboard_mesh(
            form, types.SimpleNamespace(form_id=0x01000001))
        self.assertIsNotNone(mesh)
        self.assertEqual(len(mesh.vertices), 8)
        self.assertEqual(len(mesh.indices), 12)        # two quads
        self.assertEqual(mesh.texture,
                         "textures/trees/billboards/wastelandshrub01.dds")
        self.assertTrue(mesh.alpha_test)
        self.assertTrue(mesh.two_sided)
        self.assertAlmostEqual(min(v[2] for v in mesh.vertices), 0.0)
        self.assertAlmostEqual(max(v[2] for v in mesh.vertices), 175.0)
        # v=0 is the image top, so the highest vertices carry it.
        for vertex, uv in zip(mesh.vertices, mesh.uvs):
            if vertex[2] == 175.0:
                self.assertEqual(uv[1], 0.0)

    def test_missing_bounds_is_skipped(self):
        form = esm_mod.FormInfo(b"TREE", 1)
        form.edid = "Tree"
        import types
        self.assertIsNone(convert_cell.tree_billboard_mesh(
            form, types.SimpleNamespace(form_id=2)))


class WaterTests(unittest.TestCase):
    def test_water_plane_covers_cell(self):
        cell = esm_mod.CellInfo(0x1234)
        cell.grid_x, cell.grid_y = 2, -3
        cell.water_height = 2600.0
        water = esm_mod.WaterInfo(0x5678)
        water.texture = "Data\\Textures\\Water\\test.dds"
        water.opacity = 50
        water.shallow_color = (52, 75, 66)
        mesh = convert_cell.water_mesh(cell, water, uv_scale=4.0)
        self.assertIsNotNone(mesh)
        self.assertTrue(mesh.water)
        self.assertTrue(mesh.alpha_blend)
        self.assertTrue(mesh.two_sided)
        self.assertAlmostEqual(mesh.material_alpha, 0.5)
        self.assertIsNone(mesh.texture)
        self.assertIsNone(mesh.normal_texture)
        for got, raw in zip(mesh.material_color, (52, 75, 66)):
            self.assertAlmostEqual(got, (raw / 255.0) * 1.35 + 0.04)
        self.assertEqual(len(mesh.vertices), 4)
        self.assertEqual(mesh.indices, [0, 1, 2, 0, 2, 3])
        x0, y0, x1, y1 = cell.bounds()
        self.assertEqual(mesh.vertices[0], (x0, y0, 2600.0))
        self.assertEqual(mesh.vertices[2], (x1, y1, 2600.0))
        self.assertEqual(mesh.uvs[2], (4.0, 4.0))

    def test_water_without_type_uses_default_color(self):
        cell = esm_mod.CellInfo(0x1234)
        cell.grid_x, cell.grid_y = 0, 0
        cell.water_height = 100.0
        mesh = convert_cell.water_mesh(cell, None)
        self.assertIsNone(mesh.texture)
        self.assertIsNone(mesh.normal_texture)
        self.assertEqual(mesh.material_color, (0.32, 0.48, 0.52))
        self.assertAlmostEqual(mesh.material_alpha, 0.55)

    def test_water_alpha_override(self):
        water = esm_mod.WaterInfo(1)
        water.opacity = 20
        self.assertAlmostEqual(convert_cell.water_alpha(water), 0.2)
        self.assertAlmostEqual(convert_cell.water_alpha(water, 0.8), 0.8)
        self.assertAlmostEqual(convert_cell.water_alpha(None), 0.55)

    def test_water_color_falls_back_without_dnam(self):
        self.assertEqual(convert_cell.water_color(None), (0.32, 0.48, 0.52))
        empty = esm_mod.WaterInfo(1)
        self.assertEqual(convert_cell.water_color(empty), (0.32, 0.48, 0.52))


class CameraTests(unittest.TestCase):
    def test_auto_camera_inside_room(self):
        eye, yaw, pitch = convert_cell.auto_camera([-100, -50, 0], [100, 50, 200])
        self.assertGreater(eye[2], 100.0)
        self.assertLessEqual(eye[2], 192.0)
        self.assertEqual(yaw, 0.0)
        self.assertEqual(pitch, 0.0)

    def test_auto_camera_long_y(self):
        _eye, yaw, _pitch = convert_cell.auto_camera([0, 0, 0], [10, 100, 10])
        self.assertEqual(yaw, 90.0)

    def test_parse_and_format(self):
        eye, yaw, pitch = convert_cell.parse_camera(
            "1,2,3,45,-10", [0, 0, 0], [1, 1, 1])
        self.assertEqual(eye, [1.0, 2.0, 3.0])
        self.assertEqual((yaw, pitch), (45.0, -10.0))
        text = convert_cell.camera_text(eye, yaw, pitch)
        self.assertEqual(text.split(), ["1.000", "2.000", "3.000", "45.000", "-10.000"])

    def test_bad_camera(self):
        with self.assertRaises(ValueError):
            convert_cell.parse_camera("1,2,3", [0, 0, 0], [1, 1, 1])


class GameSceneTests(unittest.TestCase):
    def _fake_esm(self):
        cell = esm_mod.CellInfo(0x1000)
        cell.grid_x, cell.grid_y = 0, 0
        dest_cell = esm_mod.CellInfo(0x9998)
        door_ref = esm_mod.RefInfo(
            b"REFR", 0x2000, 0x3000, 0x9999, 0,
            struct.pack("<6f", 100.0, 200.0, 300.0, 0.0, 0.0, 0.0), 1.0)
        door_ref.teleport = esm_mod.TeleportInfo(
            0x4000, 500.0, 600.0, 700.0, 0.0, 0.0, 1.0, 0)
        dest_ref = esm_mod.RefInfo(b"REFR", 0x4000, 0x3000, 0x9998, 0,
                                   b"", 1.0)
        door_form = esm_mod.FormInfo(b"DOOR", 0x3000)
        door_form.edid = "TestDoor"
        esm = type("FakeEsm", (), {})()
        esm.refs_by_id = {0x2000: door_ref, 0x4000: dest_ref}
        esm.form = lambda form_id: door_form if form_id == 0x3000 else None
        esm.ref = lambda form_id: esm.refs_by_id.get(form_id)
        esm.cell_of_ref = lambda ref: (dest_cell
                                       if ref.form_id == 0x4000 else cell)
        esm.refs = lambda c: []
        return esm, cell

    def _converted(self, cell):
        mesh = nif.Mesh()
        mesh.terrain = True
        for i in range(game_data.TERRAIN_POINTS):
            mesh.vertices.append((float(i % 33), float(i // 33), 1000.0))
        return [{"cell": cell, "scene": {"meshes": [mesh]}}]

    def test_game_scene_collects_persistent_door_by_position(self):
        esm, cell = self._fake_esm()
        converted = self._converted(cell)
        scene = convert_area.build_game_scene(
            esm, converted, 0x7777, [1.0, 2.0, 1003.0], 0.5, [])
        self.assertEqual(len(scene.cells), 1)
        game_cell = scene.cells[0]
        self.assertTrue(game_cell.has_terrain)
        self.assertAlmostEqual(game_cell.terrain[0], 1000.0)
        self.assertEqual(len(game_cell.doors), 1)
        door = game_cell.doors[0]
        self.assertEqual(door.form_id, 0x2000)
        self.assertEqual(door.pos, (100.0, 200.0, 300.0))
        # Destination cell is not part of this area: it is another exterior
        # cell, so the runtime can load it from the world catalog.
        self.assertEqual(door.dest_scene, game_data.DOOR_EXTERIOR)
        self.assertEqual(door.dest_cell, 0x9998)
        self.assertEqual(door.dest_pos, (500.0, 600.0, 700.0))
        self.assertEqual(scene.spawn, (1.0, 2.0, 1003.0))
        self.assertAlmostEqual(scene.spawn_yaw, 0.5)

    def test_spawn_override_and_centre_fallback(self):
        esm, cell = self._fake_esm()
        converted = self._converted(cell)
        pos, yaw = convert_area.find_spawn(esm, converted, "1,2,3,90")
        self.assertEqual(pos, [1.0, 2.0, 3.0])
        self.assertAlmostEqual(yaw, math.pi / 2)
        pos, yaw = convert_area.find_spawn(esm, converted, None)
        self.assertEqual(pos, [2048.0, 2048.0, 1032.0])
        self.assertEqual(yaw, 0.0)


class F3mTests(unittest.TestCase):
    def test_roundtrip_and_transparent_last(self):
        opaque = make_mesh("opaque", "textures/a.dds")
        glass = make_mesh("glass", "textures/b.dds", alpha_blend=True)
        glass.vertices = [(x + 10.0, y, z) for x, y, z in glass.vertices]
        expected = convert_cell.group_meshes([glass, opaque])
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "cell.f3m")
            lo, hi = f3m.write_f3m(path, expected, flip_v=True,
                                   transparent_last=True)
            result = f3m.read_f3m(path)
        self.assertEqual(result["bounds_min"], lo)
        self.assertEqual(result["bounds_max"], hi)
        self.assertEqual(len(result["meshes"]), 2)
        self.assertEqual(result["meshes"][0].color[3], 1.0)
        self.assertLess(result["meshes"][1].color[3], 0.999)
        self.assertEqual(result["meshes"][1].texture, "textures/b.dds")
        self.assertEqual(len(result["meshes"][1].uvs), 3)
        self.assertAlmostEqual(result["meshes"][1].uvs[0][1], 1.0)

    def test_no_geometry_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(f3m.F3MError):
                f3m.write_f3m(os.path.join(td, "x.f3m"), [])

    def test_out_of_range_index_rejected(self):
        mesh = make_mesh("bad")
        mesh.indices = [0, 1, 3]
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(f3m.F3MError):
                f3m.write_f3m(os.path.join(td, "x.f3m"), [mesh])

    def test_f3m2_multicell_roundtrip(self):
        a = make_mesh("a", "textures/a.dds")
        b = make_mesh("b", "textures/b.dds", alpha_blend=True)
        cells = [
            {"name": "CellA", "bounds_min": [0, 0, 0],
             "bounds_max": [10, 10, 10],
             "camera": {"eye": [1, 2, 3], "yaw": 90.0, "pitch": -5.0},
             "meshes": [a]},
            {"name": "CellB", "bounds_min": [-5, -5, -5],
             "bounds_max": [5, 5, 5],
             "camera": {"eye": [0, 0, 0], "yaw": 0.0, "pitch": 0.0},
             "meshes": [b]},
        ]
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "cells.f3m")
            f3m.write_f3m2(path, cells)
            data = f3m.read_f3m2(path)
        self.assertEqual(len(data["cells"]), 2)
        self.assertEqual(data["cells"][0]["name"], "CellA")
        self.assertEqual(data["cells"][0]["camera"]["eye"], [1.0, 2.0, 3.0])
        self.assertEqual(data["cells"][0]["camera"]["yaw"], 90.0)
        self.assertEqual(data["cells"][0]["meshes"][0].texture, "textures/a.dds")
        self.assertLess(data["cells"][1]["meshes"][0].color[3], 0.999)
        self.assertEqual(data["cells"][1]["camera"]["pitch"], 0.0)

    def test_regroup_meshes_read_from_file(self):
        # convert_area merges per-cell F3M1 meshes again; F3MMesh must expose
        # the same material attributes as nif.Mesh (including water).
        mesh = make_mesh("water", "textures/w.dds", alpha_blend=True)
        mesh.water = True
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "cell.f3m")
            f3m.write_f3m(path, [mesh])
            loaded = f3m.read_f3m(path)["meshes"]
            merged = convert_cell.group_meshes(loaded)
        self.assertEqual(len(merged), 1)
        self.assertTrue(merged[0].water)
        self.assertAlmostEqual(merged[0].material_alpha, 0.99)


if __name__ == "__main__":
    unittest.main()
