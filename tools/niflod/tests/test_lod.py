"""LOD, hidden geometry, HLOD, impostor and character policy tests."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

import numpy as np  # noqa: E402

import helpers  # noqa: E402
from niflod.character_lod import plan_character_lods  # noqa: E402
from niflod.hlod import build_hlod  # noqa: E402
from niflod.importer import import_nif  # noqa: E402
from niflod.impostor import export_impostor  # noqa: E402
from niflod.lod import make_policy  # noqa: E402
from niflod.material_rules import adjust_settings, classify_material  # noqa: E402
from niflod.model import Material, MeshData, Model  # noqa: E402
from niflod.optimizer import SimplifySettings  # noqa: E402
from niflod.visibility import remove_hidden_geometry  # noqa: E402


class ScreenLodTests(unittest.TestCase):
    def test_policy_has_distance_and_hysteresis(self):
        model = helpers.make_model()
        policy = make_policy(model, ratios=(1.0, 0.5, 0.2, 0.08))
        self.assertEqual(len(policy["lods"]), 4)
        lod1 = policy["lods"][1]
        self.assertLess(lod1["enter_px"], lod1["exit_px"])
        self.assertGreater(lod1["min_distance"], 0)
        self.assertEqual(policy["thresholds_px"], [200.0, 100.0, 40.0])

    def test_projected_size_shrinks_with_distance(self):
        from niflod.lod import projected_pixels
        near = projected_pixels(10.0, 100.0)
        far = projected_pixels(10.0, 1000.0)
        self.assertGreater(near, far)


class HiddenGeometryTests(unittest.TestCase):
    def test_internal_triangle_removed(self):
        verts = np.array([
            [0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
            [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1],
            [0.3, 0.3, 0.5], [0.7, 0.3, 0.5], [0.5, 0.7, 0.5],
        ], dtype=float)
        tris = np.array([
            [0, 1, 2], [0, 2, 3], [4, 6, 5], [4, 7, 6],
            [0, 4, 5], [0, 5, 1], [1, 5, 6], [1, 6, 2],
            [2, 6, 7], [2, 7, 3], [3, 7, 4], [3, 4, 0],
            [8, 9, 10],
        ], dtype=np.int32)
        mesh = MeshData("cube", verts, tris,
                        normals=np.tile((0, 0, 1), (len(verts), 1)),
                        uvs=np.zeros((len(verts), 2)), data_index=2)
        model = Model("cube.nif", meshes=[mesh],
                      materials=[Material(0, "x")])
        out, stats = remove_hidden_geometry(model, samples=32,
                                            resolution=64)
        self.assertEqual(stats["removed"], 1)
        self.assertEqual(out.meshes[0].triangle_count, 12)


class MaterialRuleTests(unittest.TestCase):
    def test_classification_and_adjustment(self):
        settings = SimplifySettings(target_ratio=0.5)
        metal = Material(0, "m", texture="textures/metal_plate.dds")
        glass = Material(0, "g", texture="textures/glass_pane.dds")
        dirt = Material(0, "d", texture="textures/dirt_grunge.dds")
        self.assertEqual(classify_material(metal), "metal")
        self.assertEqual(classify_material(glass), "glass")
        self.assertEqual(classify_material(dirt), "dirt")
        metal_settings, _ = adjust_settings(settings, metal, "Weapon")
        glass_settings, _ = adjust_settings(settings, glass, "Glass")
        dirt_settings, _ = adjust_settings(settings, dirt, "Dirt")
        self.assertIn("hard_edges", metal_settings.protect_regions)
        self.assertIn("weapon_edge", metal_settings.protect_regions)
        self.assertIn("uv_seams", glass_settings.protect_regions)
        self.assertLess(dirt_settings.silhouette_weight,
                        settings.silhouette_weight)


class HlodImpostorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.paths = []
        for i in range(2):
            mesh = helpers.make_grid(6)
            if i:
                mesh.positions[:, 0] += 20.0
            path = os.path.join(self.temp.name, f"m{i}.nif")
            helpers.write_nif(path, mesh, texture="textures/test/shared.dds")
            self.paths.append(path)

    def test_hlod_merges_same_material(self):
        report = build_hlod(self.paths, os.path.join(self.temp.name, "hlod"),
                            ratio=0.5)
        self.assertEqual(report["draw_calls_before"], 2)
        self.assertEqual(report["draw_calls_after"], 1)
        self.assertTrue(os.path.isfile(report["output"]["output"]))
        reloaded = import_nif(report["output"]["output"])
        self.assertLess(reloaded.triangle_count,
                        report["triangles_before"])

    def test_impostor_nif(self):
        report = export_impostor(self.paths[0],
                                 os.path.join(self.temp.name, "imp"),
                                 mode="cross")
        self.assertEqual(report["triangles_after"], 4)
        reloaded = import_nif(report["output"]["output"])
        self.assertEqual(reloaded.triangle_count, 4)
        self.assertEqual(reloaded.materials[0].texture,
                         "textures/test/shared.dds")


class CharacterPolicyTests(unittest.TestCase):
    def test_budgets_decrease(self):
        policy = plan_character_lods(bones=60, partitions=6)
        levels = policy["lod_levels"]
        self.assertEqual(len(levels), 4)
        self.assertGreater(levels[0]["max_bones"], levels[-1]["max_bones"])
        self.assertFalse(levels[-1]["facial_animation"])


if __name__ == "__main__":
    unittest.main()
