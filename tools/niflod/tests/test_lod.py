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
from niflod.optimizer import SimplifySettings, simplify_model  # noqa: E402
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


class SmallComponentTests(unittest.TestCase):
    """A collapse must not delete a whole connected piece.

    `preserve_bbox` keeps the bounds, so a vanished fence post leaves the mesh
    looking correct by bounds and by area while the piece is simply gone.
    """

    def _soup_model(self, quads=40):
        # A dense grid plus many small detached quads: the shape of a merged
        # material batch.  A quad has no crease to lock, so a collapse can take
        # it away entirely.
        grid = helpers.make_grid()
        positions = [tuple(p) for p in np.asarray(grid.positions, dtype=float)]
        triangles = [tuple(int(x) for x in t)
                     for t in np.asarray(grid.triangles, dtype=np.int32)]
        for i in range(quads):
            # Offset from the grid so no quad vertex welds into it: the
            # optimizer merges coincident positions before it builds topology.
            x = 100.0 + 10.0 * i
            base = len(positions)
            positions.extend([[x, 0, 0], [x + 1, 0, 0],
                              [x + 1, 1, 0], [x, 1, 0]])
            triangles.extend([[base, base + 1, base + 2],
                              [base, base + 2, base + 3]])
        positions = np.asarray(positions, dtype=float)
        triangles = np.asarray(triangles, dtype=np.int32)
        mesh = MeshData("soup", positions, triangles,
                        normals=np.tile((0, 0, 1), (len(positions), 1)),
                        uvs=np.zeros((len(positions), 2)))
        return Model("soup.nif", meshes=[mesh], materials=[Material(0, "x")])

    def _quads_surviving(self, out, quads=40):
        """How many of the small quads still have a triangle on them."""
        tri = out.meshes[0].triangles
        pts = out.meshes[0].positions
        centroids = pts[tri].mean(axis=1)
        alive = 0
        for i in range(quads):
            centre = np.array([100.0 + 10.0 * i + 0.5, 0.5, 0.0])
            if float(np.linalg.norm(centroids - centre, axis=1).min()) < 1.0:
                alive += 1
        return alive

    def test_small_components_survive_with_the_guard(self):
        model = self._soup_model()
        out, _ = simplify_model(
            model, SimplifySettings(target_ratio=0.2,
                                    remove_hidden_geometry=False))
        self.assertEqual(self._quads_surviving(out), 40)

    def test_guard_locks_the_small_components(self):
        model = self._soup_model()
        _, plain = simplify_model(
            model, SimplifySettings(target_ratio=0.2,
                                    remove_hidden_geometry=False,
                                    protect_small_components=0))
        _, guarded = simplify_model(
            model, SimplifySettings(target_ratio=0.2,
                                    remove_hidden_geometry=False))
        self.assertGreater(guarded["mesh_stats"][0]["locked_vertices"],
                           plain["mesh_stats"][0]["locked_vertices"])

    def test_safe_defaults(self):
        settings = SimplifySettings()
        self.assertEqual(settings.protect_small_components, 4)
        self.assertTrue(settings.verify_components)

    def _component_count(self, mesh):
        n = len(mesh.positions)
        parent = list(range(n))

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x

        for t in mesh.triangles:
            a, b, c = int(t[0]), int(t[1]), int(t[2])
            for u, v in ((a, b), (b, c)):
                ru, rv = find(u), find(v)
                if ru != rv:
                    parent[ru] = rv
        return len({find(int(t[0])) for t in mesh.triangles})

    def test_structural_guard_keeps_every_component_alive(self):
        """Even with the small-component lock off, no component may vanish."""
        model = self._soup_model()
        before = self._component_count(model.meshes[0])
        out, _ = simplify_model(
            model, SimplifySettings(target_ratio=0.05,
                                    remove_hidden_geometry=False,
                                    protect_small_components=0,
                                    verify_components=False))
        self.assertEqual(self._quads_surviving(out), 40)
        self.assertEqual(self._component_count(out.meshes[0]), before)

    def test_quality_gate_falls_back_to_the_source(self):
        """A mesh that loses a component is returned unchanged."""
        model = self._soup_model()
        out, stats = simplify_model(
            model, SimplifySettings(target_ratio=0.05,
                                    remove_hidden_geometry=False,
                                    protect_small_components=0,
                                    verify_components=True,
                                    component_tolerance_ratio=0.0))
        self.assertEqual(out.meshes[0].triangle_count,
                         model.meshes[0].triangle_count)
        self.assertEqual(stats["mesh_stats"][0].get("fallback"),
                         "component coverage")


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
