#!/usr/bin/env python3
"""Unit tests for the cell converter (no game files required).

Run with:
    python tools/assets/test_cell.py
"""

from __future__ import annotations

import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import convert_area
import convert_cell
import f3m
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
        self.assertAlmostEqual(x, 0.0, places=6)
        self.assertAlmostEqual(y, 1.0, places=6)
        self.assertAlmostEqual(z, 0.0, places=6)

    def test_rotation_x_and_scale(self):
        ref = type("Ref", (), {"x": 0.0, "y": 0.0, "z": 0.0,
                               "rx": math.pi / 2, "ry": 0.0, "rz": 0.0,
                               "scale": 2.0})
        m = convert_cell.ref_matrix(ref)
        x, y, z = nif.transform_point(m, (1.0, 1.0, 0.0))
        self.assertAlmostEqual(x, 2.0, places=6)
        self.assertAlmostEqual(y, 0.0, places=6)
        self.assertAlmostEqual(z, 2.0, places=6)

    def test_normal_rotation_is_normalized(self):
        mesh = make_mesh()
        mesh.normals = [(1.0, 0.0, 0.0)] * len(mesh.vertices)
        ref = type("Ref", (), {"x": 0.0, "y": 0.0, "z": 0.0,
                               "rx": 0.0, "ry": 0.0,
                               "rz": math.pi / 2, "scale": 3.0})
        out = convert_cell.transform_mesh(mesh, convert_cell.ref_matrix(ref))
        for nx, ny, nz in out.normals:
            self.assertAlmostEqual(nx, 0.0, places=6)
            self.assertAlmostEqual(ny, 1.0, places=6)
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

    def test_stats(self):
        out = convert_cell.group_meshes([make_mesh("a"), make_mesh("b")])
        stats = convert_cell.scene_stats(out)
        self.assertEqual(stats["batches"], 1)
        self.assertEqual(stats["vertices"], 6)
        self.assertEqual(stats["triangles"], 2)
        self.assertEqual(stats["normal_maps"], 0)
        self.assertEqual(stats["unlit"], 0)


class AreaTests(unittest.TestCase):
    def test_area_camera_looks_down_from_above(self):
        eye, yaw, pitch = convert_area.area_camera(
            [-100.0, -100.0, 0.0], [100.0, 100.0, 50.0], 1500.0)
        self.assertGreater(eye[2], 50.0)
        self.assertEqual(yaw, 90.0)
        self.assertLess(pitch, 0.0)

    def test_parse_point(self):
        self.assertEqual(convert_area.parse_point("-1.5, 2"), (-1.5, 2.0))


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


if __name__ == "__main__":
    unittest.main()
