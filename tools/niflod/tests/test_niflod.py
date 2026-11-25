"""Tests for the NIF LOD tooling (no game install required)."""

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
from niflod.agent_api import AgentSession  # noqa: E402
from niflod.exporter import export_model  # noqa: E402
from niflod.importer import import_nif  # noqa: E402
from niflod.metrics import metrics_report, render_metrics  # noqa: E402
from niflod.model import Model, sha256_file  # noqa: E402
from niflod.optimizer import (SimplifySettings, optimize_vertex_cache,  # noqa: E402
                              simplify_model)
from niflod.recipes import (RecipeMismatch, apply_recipe, load_profile,  # noqa: E402
                            make_recipe)
from niflod.recipe_schema import validate_recipe  # noqa: E402
from niflod.renderer import difference, render  # noqa: E402
from niflod.validator import ValidationLimits, validate, validate_exported  # noqa: E402
from niflod.viewer import build_viewer  # noqa: E402


class NifRoundTripTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = os.path.join(self.temp.name, "grid.nif")
        helpers.write_nif(self.source)

    def test_import(self):
        model = import_nif(self.source)
        self.assertEqual(model.triangle_count, 128)
        self.assertEqual(model.vertex_count, 81)
        self.assertEqual(len(model.materials), 1)
        mesh = model.meshes[0]
        self.assertIsNotNone(mesh.uvs)
        self.assertIsNotNone(mesh.colors)
        self.assertIsNotNone(mesh.tangents)
        self.assertEqual(model.source_sha256, sha256_file(self.source))

    def test_simplify_and_export_roundtrip(self):
        model = import_nif(self.source)
        with open(self.source, "rb") as f:
            original_bytes = f.read()
        optimized, stats = simplify_model(
            model, SimplifySettings(target_ratio=0.5))
        self.assertLess(optimized.triangle_count, model.triangle_count)
        self.assertLessEqual(optimized.triangle_count, 80)
        out = os.path.join(self.temp.name, "grid_opt.nif")
        export = export_model(optimized, self.source, out)
        self.assertEqual(export["triangles"], optimized.triangle_count)
        with open(self.source, "rb") as f:
            self.assertEqual(f.read(), original_bytes)
        again = import_nif(out)
        self.assertEqual(again.triangle_count, optimized.triangle_count)
        self.assertEqual(again.vertex_count, optimized.vertex_count)
        self.assertIsNotNone(again.meshes[0].uvs)
        self.assertIsNotNone(again.meshes[0].colors)
        self.assertIsNotNone(again.meshes[0].tangents)
        check = validate_exported(out, optimized)
        self.assertEqual(check["status"], "passed", check)

    def test_no_new_uv_seams_or_holes(self):
        model = import_nif(self.source)
        optimized, _ = simplify_model(
            model, SimplifySettings(target_ratio=0.5))
        metrics = metrics_report(model, optimized)
        self.assertEqual(metrics["new_uv_seams"], 0)
        self.assertEqual(metrics["uv_error"], 0.0)
        self.assertLess(metrics["bounding_box_error"], 1e-6)
        self.assertEqual(metrics["hole_edges_delta"], 0)
        self.assertEqual(metrics["material_changes"], 0)

    def test_texture_paths_preserved(self):
        with tempfile.TemporaryDirectory() as td:
            source = os.path.join(td, "tex.nif")
            helpers.write_nif(source, texture="textures/test/wall.dds",
                              normal_texture="textures/test/wall_n.dds")
            model = import_nif(source)
            self.assertEqual(model.materials[0].texture, "textures/test/wall.dds")
            optimized, _ = simplify_model(
                model, SimplifySettings(target_ratio=0.5))
            out = os.path.join(td, "tex_opt.nif")
            export_model(optimized, source, out)
            again = import_nif(out)
            self.assertEqual(again.materials[0].texture,
                             "textures/test/wall.dds")
            self.assertEqual(again.materials[0].normal_texture,
                             "textures/test/wall_n.dds")
            self.assertEqual(validate_exported(out, optimized)["status"],
                             "passed")

    def test_render_and_difference(self):
        model = import_nif(self.source)
        original = render(model, "top", size=64, mode="shaded")
        silhouette = render(model, "top", size=64, mode="silhouette")
        self.assertGreater(original["coverage"].mean(), 0.05)
        self.assertTrue(np.array_equal(original["coverage"],
                                       silhouette["coverage"]))
        diff = difference(original, original)
        self.assertEqual(diff["coverage"].sum(), 0)

    def test_html_viewer(self):
        model = import_nif(self.source)
        optimized, _ = simplify_model(
            model, SimplifySettings(target_ratio=0.5))
        out_nif = os.path.join(self.temp.name, "view_opt.nif")
        export_model(optimized, self.source, out_nif)
        variant, _ = simplify_model(
            model, SimplifySettings(target_ratio=0.25))
        variant_nif = os.path.join(self.temp.name, "view_lod2.nif")
        export_model(variant, self.source, variant_nif)
        result = build_viewer(
            self.source, out_nif, os.path.join(self.temp.name, "viewer"),
            views=("three_quarter",), size=64,
            modes=("shaded", "wireframe", "silhouette"),
            variants=[("LOD2", variant_nif)])
        self.assertTrue(os.path.isfile(result["viewer"]))
        self.assertTrue(os.path.isfile(result["comparison"]))
        self.assertEqual(len(result["variants"]), 2)
        with open(result["viewer"], encoding="utf-8") as f:
            html_text = f.read()
        self.assertIn("NIF model gallery", html_text)
        self.assertIn("LOD2", html_text)
        self.assertIn("model", html_text.lower())


class OptimizerTests(unittest.TestCase):
    def test_vertex_cache_keeps_geometry(self):
        model = helpers.make_model()
        cached, stats = optimize_vertex_cache(model, 16)
        self.assertEqual(cached.triangle_count, model.triangle_count)
        self.assertLessEqual(cached.vertex_count, model.vertex_count)
        self.assertGreaterEqual(stats["vertices_after"], 3)

    def test_protect_boxes_reach_the_optimizer(self):
        grid = helpers.make_grid(8, size=10.0)
        extra = np.asarray([[100, 0, 0], [101, 0, 0], [101, 1, 0],
                            [100, 1, 0]], dtype=np.float64)
        positions = np.vstack([grid.positions, extra])
        triangles = np.vstack([grid.triangles, np.asarray(
            [[81, 82, 83], [81, 83, 84]], dtype=np.int32)])
        from niflod.model import Material, MeshData
        mesh = MeshData(
            name="Locked", positions=positions, triangles=triangles,
            normals=np.tile((0.0, 0.0, 1.0), (positions.shape[0], 1)),
            uvs=np.zeros((positions.shape[0], 2), dtype=np.float64),
            data_index=2)
        model = Model(source_path="locked.nif", meshes=[mesh],
                      materials=[Material(0, "locked")])
        settings = SimplifySettings(
            target_triangles=8,
            protect_boxes=((99.0, -1.0, 102.0, 2.0),))
        self.assertEqual(
            SimplifySettings.from_dict(settings.to_dict()).protect_boxes,
            settings.protect_boxes)
        optimized, _ = simplify_model(model, settings)
        kept = 0
        for triangle in optimized.meshes[0].triangles:
            pts = optimized.meshes[0].positions[triangle]
            if bool(np.all(pts[:, 0] > 99.0)):
                kept += 1
        self.assertGreaterEqual(kept, 2)


        # Two quads meeting at 90 degrees with duplicated hard-edge vertices.
        positions = np.array([
            [0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0],
            [0, 0, 0], [0, 1, 0], [0, 1, 1], [0, 0, 1],
        ], dtype=float)
        normals = np.array([[0, 0, 1]] * 4 + [[1, 0, 0]] * 4, dtype=float)
        uvs = np.array([[0, 0], [1, 0], [1, 1], [0, 1]] * 2, dtype=float)
        tris = np.array([[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]],
                        dtype=np.int32)
        from niflod.model import Material, MeshData
        mesh = MeshData(name="Hard", positions=positions, triangles=tris,
                        normals=normals, uvs=uvs, data_index=2)
        model = Model(source_path="hard.nif", meshes=[mesh],
                      materials=[Material(0, "hard")])
        optimized, _ = simplify_model(
            model, SimplifySettings(target_triangles=3))
        # The 90-degree seam must keep distinct normal groups; a merged smooth
        # normal would make all exported normals parallel.
        n = optimized.meshes[0].normals
        self.assertGreater(float(np.std(n[:, 0]) + np.std(n[:, 2])), 0.1)


class RecipeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = os.path.join(self.temp.name, "grid.nif")
        helpers.write_nif(self.source)
        self.model = import_nif(self.source)
        self.profile = load_profile("static_prop")

    def _recipe(self, model=None):
        model = model or self.model
        operations = [{
            "type": "simplify",
            "settings": {"target_ratio": 0.5, "silhouette_weight": 8,
                         "normal_weight": 3, "uv_weight": 6},
        }]
        return make_recipe(model, "static_prop", self.profile, operations,
                           {"triangles_before": 128, "triangles_after": 60},
                           {"status": "pending"})

    def test_hash_mismatch_is_hard_error(self):
        recipe = self._recipe()
        recipe["source_sha256"] = "f" * 64
        with self.assertRaises(RecipeMismatch) as ctx:
            apply_recipe(self.model, recipe, source_path=self.source)
        self.assertIn("Source asset does not match recipe.",
                      str(ctx.exception))

    def test_apply_recipe_deterministically(self):
        recipe = self._recipe()
        first, _ = apply_recipe(self.model, recipe, source_path=self.source)
        second, _ = apply_recipe(self.model, recipe, source_path=self.source)
        self.assertEqual(first.hash_normalized(), second.hash_normalized())
        self.assertEqual(first.triangle_count, second.triangle_count)

    def test_recipe_validation(self):
        optimized, _ = simplify_model(
            self.model, SimplifySettings(target_ratio=0.5))
        metrics = metrics_report(self.model, optimized)
        report = validate(self.model, optimized, metrics,
                          limits=ValidationLimits(max_normal_error=1.0),
                          source_path=self.source)
        self.assertEqual(report["status"], "passed", report)


class AgentApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = os.path.join(self.temp.name, "grid.nif")
        helpers.write_nif(self.source)
        self.session = AgentSession(self.source,
                                    os.path.join(self.temp.name, "session"),
                                    size=64, views=("front",))

    def test_analyze_classify(self):
        result = self.session.dispatch({"operation": "analyze"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["counts"]["triangles"], 128)
        self.assertIn("profiles", result)
        self.assertIn("suggested", result["classification"])

    def test_plan_profile_materials_collision(self):
        plan = self.session.dispatch({"operation": "plan"})
        self.assertTrue(plan["ok"], plan)
        self.assertIn("operations", plan["plan"])
        profile = self.session.dispatch({"operation": "profile_assets"})
        self.assertTrue(profile["ok"], profile)
        self.assertIn("materials", profile)
        collision = self.session.dispatch({"operation": "collision"})
        self.assertTrue(collision["ok"], collision)
        self.assertIn("analysis", collision)

    def test_simplify_validate_export_rollback(self):
        result = self.session.dispatch({"operation": "simplify",
                                        "target_ratio": 0.5})
        self.assertTrue(result["ok"], result)
        candidate = result["candidate"]
        self.assertLess(result["metrics"]["triangles_after"], 128)
        self.assertTrue(os.path.isdir(self.session.candidates[candidate]["dir"]))
        validation = self.session.dispatch({"operation": "validate"})
        self.assertTrue(validation["ok"])
        export = self.session.dispatch({"operation": "export_nif"})
        self.assertTrue(export["ok"], export)
        self.assertTrue(os.path.isfile(export["export"]["output"]))
        self.assertEqual(export["validation"]["status"], "passed")
        recipe = self.session.dispatch({"operation": "save_recipe"})
        self.assertTrue(recipe["ok"], recipe)
        self.assertTrue(os.path.isfile(recipe["recipe"]))
        with open(recipe["recipe"], "r", encoding="utf-8") as f:
            saved = json.load(f)
        schema = validate_recipe(saved, strict=True)
        self.assertEqual(schema["status"], "passed", schema)
        rollback = self.session.dispatch({"operation": "rollback"})
        self.assertTrue(rollback["ok"], rollback)
        self.assertEqual(rollback["state"]["triangles"], 128)

    def test_candidates_do_not_choose(self):
        result = self.session.dispatch({
            "operation": "candidates",
            "ratios": [0.6], "weight_scales": [1.0],
        })
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["count"], 1)
        self.assertIn("no winner selected", result["note"].lower())


if __name__ == "__main__":
    unittest.main()
