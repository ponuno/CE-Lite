"""Tests for the assets/nif -> niflod production adapter."""

from __future__ import annotations

import os
import sys
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
_ASSETS = os.path.join(_TOOLS, "assets")
for _path in (_TOOLS, _ASSETS):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import nif as nif_mod  # noqa: E402

from niflod.metrics import mesh_metrics  # noqa: E402
from niflod.nif_adapter import (mesh_data_from_nif,  # noqa: E402
                                nif_mesh_from_mesh_data,
                                simplify_nif_meshes)


def _grid_mesh(n: int = 12):
    mesh = nif_mod.Mesh()
    mesh.name = "grid"
    mesh.texture = "textures/test/grid.dds"
    mesh.normal_texture = "textures/test/grid_n.dds"
    mesh.material_color = (0.5, 0.6, 0.7)
    mesh.alpha_test = True
    mesh.alpha_threshold = 64
    mesh.uvs = []
    for y in range(n):
        for x in range(n):
            mesh.vertices.append((float(x), float(y), 0.0))
            mesh.normals.append((0.0, 0.0, 1.0))
            mesh.uvs.append((x / float(n), y / float(n)))
    for y in range(n - 1):
        for x in range(n - 1):
            i = y * n + x
            mesh.indices.extend([i, i + 1, i + n,
                                 i + 1, i + n + 1, i + n])
    return mesh


def _split_grid_mesh(n: int = 12, mid: int = 6):
    """Grid whose two halves share positions but not UVs (a real UV seam)."""
    mesh = nif_mod.Mesh()
    mesh.name = "seamed"
    mesh.texture = "textures/test/seam.dds"
    index = {}
    for side, cols in ((0, range(0, mid + 1)), (1, range(mid, n))):
        for y in range(n):
            for x in cols:
                index[(side, x, y)] = len(mesh.vertices)
                mesh.vertices.append((float(x), float(y), 0.0))
                mesh.normals.append((0.0, 0.0, 1.0))
                if side == 0:
                    u = x / float(mid) * 0.5
                else:
                    u = 0.6 + (x - mid) / float(
                        max(1, n - 1 - mid)) * 0.4
                mesh.uvs.append((u, y / float(n)))
    for side, cols in ((0, range(0, mid)), (1, range(mid, n - 1))):
        for y in range(n - 1):
            for x in cols:
                a = index[(side, x, y)]
                b = index[(side, x + 1, y)]
                c = index[(side, x, y + 1)]
                d = index[(side, x + 1, y + 1)]
                mesh.indices.extend([a, b, c, b, d, c])
    return mesh


class NifAdapterTests(unittest.TestCase):
    def test_mesh_data_roundtrip_keeps_attributes(self):
        mesh = _grid_mesh(8)
        data = mesh_data_from_nif(mesh)
        self.assertEqual(data.vertex_count, len(mesh.vertices))
        self.assertEqual(data.triangle_count, len(mesh.indices) // 3)
        self.assertEqual(data.uvs.shape, (len(mesh.vertices), 2))
        self.assertEqual(data.normals.shape, (len(mesh.vertices), 3))
        back = nif_mesh_from_mesh_data(mesh, data)
        self.assertEqual(back.texture, mesh.texture)
        self.assertEqual(back.normal_texture, mesh.normal_texture)
        self.assertEqual(back.material_color, mesh.material_color)
        self.assertTrue(back.alpha_test)
        self.assertEqual(back.alpha_threshold, 64)
        self.assertEqual(len(back.uvs), len(back.vertices))
        self.assertEqual(back.vertices, mesh.vertices)

    def test_simplify_uses_niflod_and_reduces_triangles(self):
        mesh = _grid_mesh(12)
        out, stats = simplify_nif_meshes([mesh], 0.5)
        self.assertEqual(len(out), 1)
        self.assertEqual(stats["decimator"], "niflod-attribute-aware-qem")
        self.assertEqual(stats["decimated"], 1)
        self.assertEqual(stats["errors"], [])
        self.assertLess(len(out[0].indices), len(mesh.indices))
        self.assertEqual(len(out[0].vertices), len(out[0].uvs))
        self.assertEqual(len(out[0].vertices), len(out[0].normals))
        self.assertLessEqual(max(out[0].indices), len(out[0].vertices) - 1)

    def test_uv_seams_are_not_removed(self):
        mesh = _split_grid_mesh(12, 6)
        before = mesh_metrics(mesh_data_from_nif(mesh))
        out, stats = simplify_nif_meshes([mesh], 0.5)
        self.assertEqual(stats["decimator"], "niflod-attribute-aware-qem")
        after = mesh_metrics(mesh_data_from_nif(out[0]))
        self.assertGreater(before["uv_seam_edges"], 0)
        # A seam may collapse with the geometry, but simplification must never
        # create a new crack in the UV mapping.
        self.assertLessEqual(after["uv_seam_edges"],
                             before["uv_seam_edges"])


if __name__ == "__main__":
    unittest.main()
