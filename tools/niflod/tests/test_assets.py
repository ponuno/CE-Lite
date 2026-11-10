"""Asset graph, profiling, materials, planner, collision and batch tests."""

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
from niflod.asset_graph import scan_assets, summary  # noqa: E402
from niflod.asset_tool import main as asset_tool_main  # noqa: E402
from niflod.asset_tool import optimize_inputs, validate_inputs  # noqa: E402
from niflod.atlas_uv import (AtlasUVError, apply_atlas_uv,  # noqa: E402
                             merge_materials)
from niflod.collision import (analyze_collision, suggest_collision,  # noqa: E402
                              write_collision_report)
from niflod.collision_write import patch_collision  # noqa: E402
from niflod.exporter import export_model  # noqa: E402
from niflod.hlod import merge_models  # noqa: E402
from niflod.importer import import_nif  # noqa: E402
from niflod.material_analysis import analyze_materials  # noqa: E402
from niflod.metrics import mesh_metrics  # noqa: E402
from niflod.model import Material, Model, sha256_file  # noqa: E402
from niflod.pipeline import run_pipeline  # noqa: E402
from niflod.planner import plan_asset  # noqa: E402
from niflod.profiling import profile_graph  # noqa: E402
from niflod.recipes import (apply_recipe, apply_recipe_file, load_profile,  # noqa: E402
                            make_recipe)
from niflod.texture.dds_write import write_dds  # noqa: E402
from niflod.validator import validate_exported  # noqa: E402


def _texture(path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    h = w = 16
    y, x = np.mgrid[0:h, 0:w]
    img = np.stack([x * 16, y * 16, (x + y) * 8,
                    np.full_like(x, 255)], axis=-1).astype(np.uint8)
    write_dds(path, [img], "dxt1")


class AssetGraphTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = os.path.join(self.temp.name, "assets")
        tex = os.path.join(self.root, "textures", "test", "shared.dds")
        _texture(tex)
        for i in range(2):
            mesh = helpers.make_grid(5)
            if i:
                mesh.positions[:, 0] += 10
            helpers.write_nif(os.path.join(self.root, f"m{i}.nif"), mesh,
                              texture="textures/test/shared.dds")

    def test_scan_links_and_hashes(self):
        graph = scan_assets([self.root])
        self.assertEqual(graph["counts"]["models"], 2)
        self.assertEqual(graph["counts"]["textures"], 1)
        texture = next(node for node in graph["nodes"].values()
                       if node["kind"] == "texture")
        self.assertEqual(len(texture["used_by_models"]), 2)
        self.assertTrue(texture["sha256"])
        self.assertEqual(summary(graph)["textures_shared"], 1)

    def test_profile_hotspots(self):
        graph = scan_assets([self.root], hash_files=False)
        profile = profile_graph(graph, load_profile("static_prop"))
        self.assertEqual(profile["totals"]["models"], 2)
        self.assertGreater(profile["totals"]["triangles"], 0)
        self.assertGreaterEqual(profile["totals"]["texture_vram"], 0)
        self.assertIn("hotspots", profile)

    def test_hlod_billboard_foliage(self):
        model = helpers.make_model()
        model.materials[0].texture = "textures/trees/tree_leaf.dds"
        model.materials[0].alpha_test = True
        model.materials[0].two_sided = True
        merged = merge_models([model], billboard_foliage=True)
        self.assertEqual(len(merged.meshes), 2)
        self.assertEqual(merged.triangle_count, 4)
        self.assertEqual(len(merged.metadata["billboard_groups"]), 1)
        normal = merge_models([model], billboard_foliage=False)
        self.assertEqual(normal.triangle_count, model.triangle_count)

    def test_planner_operations(self):
        model = Model("m.nif", meshes=helpers.make_model().meshes,
                      materials=[Material(0, "m",
                                          texture="textures/test/shared.dds")])
        plan = plan_asset(model, load_profile("static_prop"))
        kinds = [op["type"] for op in plan["operations"]]
        self.assertIn("remove_hidden_geometry", kinds)
        self.assertIn("simplify", kinds)
        self.assertIn("texture_lod", kinds)

    def test_material_analysis(self):
        model = helpers.make_model()
        model.materials[0].texture = "textures/a.dds"
        model.materials.append(Material(1, "m2",
                                        texture=model.materials[0].texture))
        model.materials.append(Material(2, "m3",
                                        texture="textures/other.dds"))
        report = analyze_materials(model)
        self.assertEqual(report["material_count"], 3)
        self.assertIn("near_duplicate_materials", report)
        self.assertEqual(len(report["atlas_groups"]), 1)
        self.assertEqual(len(report["atlas_groups"][0]["textures"]), 2)

    def test_collision_without_shapes(self):
        analysis = analyze_collision(os.path.join(self.root, "m0.nif"))
        self.assertEqual(analysis["shape_count"], 0)
        suggestion = suggest_collision(analysis)
        self.assertEqual(suggestion["status"], "analysis_only")

    def test_asset_tool_scan_profile_report(self):
        out = os.path.join(self.temp.name, "build")
        os.makedirs(out, exist_ok=True)
        self.assertEqual(asset_tool_main(
            ["scan", self.root, "--out", os.path.join(out,
                                                       "asset_graph.json")]), 0)
        self.assertEqual(asset_tool_main(
            ["profile", "--graph", os.path.join(out, "asset_graph.json"),
             "--out", os.path.join(out, "profile_report.json")]), 0)
        self.assertEqual(asset_tool_main(
            ["report", out, "--out", os.path.join(out, "report")]), 0)
        self.assertTrue(os.path.isfile(os.path.join(out, "report",
                                                    "index.html")))
        with open(os.path.join(out, "report", "index.html"),
                  encoding="utf-8") as f:
            html = f.read()
        self.assertIn("Savings", html)
        self.assertIn("Assets", html)
        self.assertIn("../asset_graph.json", html)

    def test_scan_cache_is_reused(self):
        cache = os.path.join(self.temp.name, "cache.json")
        first = scan_assets([self.root], cache_path=cache, jobs=2)
        second = scan_assets([self.root], cache_path=cache, jobs=2)
        self.assertEqual(first["sources"]["cache_hits"], 0)
        self.assertEqual(second["sources"]["cache_hits"],
                         first["sources"]["loose"])
        self.assertEqual(first["counts"], second["counts"])
        self.assertEqual({k: (v["sha256"], v["bytes"], v["path"])
                          for k, v in first["nodes"].items()},
                         {k: (v["sha256"], v["bytes"], v["path"])
                          for k, v in second["nodes"].items()})

    def test_scan_bsa_entries(self):
        game = os.path.join(self.temp.name, "game")
        data = os.path.join(game, "Data")
        os.makedirs(data)
        nif_bytes = helpers.make_nif(texture="textures/test/shared.dds")
        tex_path = os.path.join(self.root, "textures", "test", "shared.dds")
        with open(tex_path, "rb") as f:
            tex_bytes = f.read()
        helpers.write_bsa(os.path.join(data, "test.bsa"), {
            "meshes/m0.nif": nif_bytes,
            "textures/test/shared.dds": tex_bytes,
        })
        graph = scan_assets([], game=game, include_bsa=True, hash_bsa=True)
        self.assertEqual(graph["counts"]["models"], 1)
        self.assertEqual(graph["counts"]["textures"], 1)
        model = next(n for n in graph["nodes"].values()
                     if n["kind"] == "model")
        self.assertEqual(model["source"]["type"], "bsa")
        self.assertEqual(model["meta"]["triangles"], 128)
        self.assertTrue(model["sha256"])
        texture = next(n for n in graph["nodes"].values()
                       if n["kind"] == "texture")
        self.assertEqual(texture["used_by_models"], [model["path"]])
        self.assertEqual(texture["meta"]["width"], 16)


class CollisionWriteTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = helpers.write_nif(
            os.path.join(self.temp.name, "m0.nif"), collision=True)

    def test_box_lod_converts_to_real_box_shape(self):
        before = analyze_collision(self.source)
        self.assertEqual(before["triangles"], 32)
        with open(self.source, "rb") as f:
            source = f.read()
        report = patch_collision(source, {"mode": "box"})
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["retypes"][4], "bhkBoxShape")
        self.assertEqual(report["shapes"][0]["after"]["type"], "box")
        self.assertTrue(report["mopp_bypassed"])
        model = import_nif(self.source)
        model.metadata["collision_lod"] = {"mode": "box"}
        out = os.path.join(self.temp.name, "box.nif")
        exported = export_model(model, self.source, out)
        self.assertEqual(exported["collision"]["types"], ["box"])
        self.assertEqual(exported["collision"]["shapes"], 1)
        after = analyze_collision(out)
        self.assertEqual(after["shape_count"], 1)
        self.assertEqual(after["types"], ["box"])
        self.assertGreater(max(after["shapes"][0]["dims"]), 1.0)
        self.assertEqual(exported["triangles"], model.triangle_count)
        with open(self.source, "rb") as f:
            self.assertEqual(f.read(), source)

    def test_box_mesh_lod_reduces_collision(self):
        with open(self.source, "rb") as f:
            source = f.read()
        report = patch_collision(source, {"mode": "box_mesh"})
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["shapes"][0]["after"]["triangles"], 12)
        self.assertNotIn(4, report["retypes"])

    def test_convex_and_capsule_modes(self):
        with open(self.source, "rb") as f:
            source = f.read()
        convex = patch_collision(source, {"mode": "convex"})
        self.assertEqual(convex["retypes"][4], "bhkConvexVerticesShape")
        capsule = patch_collision(source, {"mode": "capsule"})
        self.assertEqual(capsule["retypes"][4], "bhkCapsuleShape")

    def test_simplified_mesh_lod(self):
        with open(self.source, "rb") as f:
            source = f.read()
        report = patch_collision(source, {"mode": "simplified_mesh",
                                          "ratio": 0.4})
        self.assertEqual(report["status"], "ok")
        after = report["shapes"][0]["after"]
        self.assertLess(after["triangles"], 32)
        self.assertGreater(after["triangles"], 0)
        self.assertEqual(after["subparts"], 1)

    def test_threshold_keeps_collision(self):
        with open(self.source, "rb") as f:
            source = f.read()
        report = patch_collision(source, {"mode": "box",
                                          "max_triangles": 500})
        self.assertEqual(report["status"], "unchanged")
        self.assertEqual(report["patches"], {})

    def test_collision_policy_lods(self):
        analysis = analyze_collision(self.source)
        suggestion = suggest_collision(analysis)
        self.assertEqual(suggestion["status"], "ready")
        self.assertTrue(suggestion["write_supported"])
        self.assertEqual([lod["mode"] for lod in suggestion["recommended_lods"]],
                         ["keep", "simplified_mesh", "box"])

    def test_collision_report_proposes_recipe(self):
        out = os.path.join(self.temp.name, "collision_report.json")
        report = write_collision_report(self.source, out)
        self.assertEqual(report["suggestion"]["status"], "ready")
        operations = report["collision_recipe"]["operations"]
        self.assertEqual(operations[0]["type"], "simplify_collision")
        self.assertEqual(operations[0]["settings"]["mode"], "box")
        self.assertTrue(os.path.isfile(out))

    def test_recipe_collision_operation_and_validation(self):
        model = import_nif(self.source)
        recipe = make_recipe(
            model, "static_prop", load_profile("static_prop"),
            [{"type": "simplify_collision",
              "settings": {"mode": "box", "max_triangles": 0}}],
            {"triangles_before": 128, "triangles_after": 128},
            {"status": "pending"})
        path = os.path.join(self.temp.name, "collision.recipe.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recipe, f)
        out = os.path.join(self.temp.name, "recipe_out")
        report = apply_recipe_file(self.source, path, out)
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(report["output"]["collision"]["types"], ["box"])
        exported = os.path.join(out, "m0.nif")
        validation = validate_exported(exported, import_nif(exported))
        self.assertEqual(validation["status"], "passed", validation)
        health = validation["health"]
        self.assertEqual(health["collision"]["types"], ["box"])
        self.assertEqual(health["collision"]["degenerate"], 0)


class AtlasUVTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = helpers.write_nif(
            os.path.join(self.temp.name, "m0.nif"),
            texture="textures/a.dds")

    def _mapping(self, scale=(0.5, 0.25), offset=(0.5, 0.25),
                 atlas="textures/atlas/atlas0.dds"):
        return {
            "atlas": atlas,
            "mapping": [{
                "source": "textures/a.dds",
                "atlas": atlas,
                "uv_scale": list(scale),
                "uv_offset": list(offset),
            }],
        }

    def test_uv_rewrite_and_texture_reference(self):
        model = import_nif(self.source)
        before_uvs = model.meshes[0].uvs.copy()
        seams = mesh_metrics(model.meshes[0])["uv_seam_edges"]
        optimized, stats = apply_atlas_uv(model, self._mapping())
        self.assertEqual(stats["uv_seams_after"], seams)
        self.assertEqual(optimized.materials[0].texture,
                         "textures/atlas/atlas0.dds")
        expected = before_uvs * np.array([0.5, 0.25]) + np.array([0.5, 0.25])
        np.testing.assert_allclose(optimized.meshes[0].uvs, expected)
        out = os.path.join(self.temp.name, "atlas.nif")
        export_model(optimized, self.source, out)
        reloaded = import_nif(out)
        np.testing.assert_allclose(reloaded.meshes[0].uvs, expected,
                                   atol=1e-6)
        self.assertEqual(reloaded.materials[0].texture.lower(),
                         "textures/atlas/atlas0.dds")
        self.assertEqual(mesh_metrics(reloaded.meshes[0])["uv_seam_edges"],
                         seams)

    def test_source_nif_is_not_modified(self):
        with open(self.source, "rb") as f:
            original = f.read()
        model = import_nif(self.source)
        optimized, _ = apply_atlas_uv(model, self._mapping())
        export_model(optimized, self.source,
                     os.path.join(self.temp.name, "atlas.nif"))
        with open(self.source, "rb") as f:
            self.assertEqual(f.read(), original)

    def test_out_of_range_policy(self):
        model = import_nif(self.source)
        with self.assertRaises(AtlasUVError):
            apply_atlas_uv(model, self._mapping(scale=(2.0, 2.0),
                                                offset=(0.0, 0.0)))
        mapping = self._mapping(scale=(2.0, 2.0), offset=(0.0, 0.0))
        mapping["clamp"] = "clamp"
        optimized, _ = apply_atlas_uv(model, mapping)
        uvs = optimized.meshes[0].uvs
        self.assertLessEqual(float(uvs.max()), 1.0)
        self.assertGreaterEqual(float(uvs.min()), 0.0)

    def test_merge_materials_compacts_indices(self):
        model = helpers.make_model()
        model.materials[0].texture = "textures/a.dds"
        model.materials.append(Material(1, model.materials[0].key,
                                        texture="textures/a.dds",
                                        color=model.materials[0].color))
        merged, stats = merge_materials(model)
        self.assertEqual(stats["merged"], 1)
        self.assertEqual(len(merged.materials), 1)
        self.assertEqual(merged.materials[0].index, 0)
        self.assertEqual(merged.meshes[0].material, 0)

    def test_multi_material_atlas_reduces_batches(self):
        model = helpers.make_model()
        model.materials[0].texture = "textures/a.dds"
        second = helpers.make_grid()
        second.name = "Grid2"
        second.positions[:, 0] += 20
        second.material = 1
        model.meshes.append(second)
        model.materials.append(Material(1, "m2", texture="textures/b.dds"))
        self.assertEqual(analyze_materials(model)["batches"], 2)
        mapping = {
            "atlas": "textures/atlas/atlas1.dds",
            "mapping": [
                {"source": "textures/a.dds", "uv_scale": [0.5, 0.5],
                 "uv_offset": [0.0, 0.0]},
                {"source": "textures/b.dds", "uv_scale": [0.5, 0.5],
                 "uv_offset": [0.5, 0.0]},
            ],
        }
        optimized, stats = apply_atlas_uv(model, mapping)
        self.assertEqual(len(stats["materials"]), 2)
        report = analyze_materials(optimized)
        self.assertEqual(report["batches"], 1)
        self.assertEqual(report["draw_calls"], 1)

    def test_recipe_atlas_operation(self):
        model = import_nif(self.source)
        recipe = make_recipe(
            model, "static_prop", load_profile("static_prop"),
            [{"type": "atlas_uv", **self._mapping()}],
            {"triangles_before": 128, "triangles_after": 128},
            {"status": "pending"})
        optimized, info = apply_recipe(model, recipe,
                                       source_path=self.source)
        self.assertEqual(info["operations"][0]["status"], "applied")
        out = os.path.join(self.temp.name, "recipe_atlas")
        path = os.path.join(self.temp.name, "atlas_recipe.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recipe, f)
        report = apply_recipe_file(self.source, path, out)
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(report["output"]["meshes"], 1)
        reloaded = import_nif(os.path.join(out, "m0.nif"))
        self.assertEqual(reloaded.materials[0].texture.lower(),
                         "textures/atlas/atlas0.dds")


class EolNormalizerTests(unittest.TestCase):
    def test_safe_normalization_and_binary_skip(self):
        script = os.path.join(_TOOLS, "niflod", "tools")
        if script not in sys.path:
            sys.path.insert(0, script)
        import normalize_eol  # noqa: E402

        with tempfile.TemporaryDirectory() as td:
            text = os.path.join(td, "a.py")
            with open(text, "wb") as f:
                f.write(b"a\r\nb\rc\n")
            check = normalize_eol.normalize_file(text, check=True)
            self.assertTrue(check["changed"])
            with open(text, "rb") as f:
                self.assertEqual(f.read(), b"a\r\nb\rc\n")
            result = normalize_eol.normalize_file(text)
            self.assertEqual(result["status"], "changed")
            with open(text, "rb") as f:
                self.assertEqual(f.read(), b"a\nb\nc\n")
            binary = os.path.join(td, "b.bin")
            with open(binary, "wb") as f:
                f.write(b"\x00\r\n")
            skipped = normalize_eol.normalize_file(binary)
            self.assertEqual(skipped["status"], "skipped_binary")
            with open(binary, "rb") as f:
                self.assertEqual(f.read(), b"\x00\r\n")


class BatchPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = os.path.join(self.temp.name, "assets")
        tex = os.path.join(self.root, "textures", "test", "shared.dds")
        _texture(tex)
        self.source = helpers.write_nif(
            os.path.join(self.root, "m0.nif"),
            texture="textures/test/shared.dds")

    def _write_recipe(self, recipes_dir: str) -> dict:
        os.makedirs(recipes_dir, exist_ok=True)
        model = import_nif(self.source)
        recipe = make_recipe(
            model, "static_prop", load_profile("static_prop"),
            [{"type": "simplify",
              "settings": {"target_ratio": 0.5, "silhouette_weight": 8}}],
            {"triangles_before": 128, "triangles_after": 60},
            {"status": "pending"})
        path = os.path.join(recipes_dir, "m0.recipe.json")
        # First apply once to learn the deterministic output hash.
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recipe, f, indent=2)
        probe = apply_recipe_file(self.source, path,
                                  os.path.join(self.temp.name, "probe"))
        recipe["result"]["output_sha256"] = probe["output_sha256"]
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recipe, f, indent=2)
        return recipe

    def test_optimize_dry_run_writes_nothing(self):
        recipes = os.path.join(self.temp.name, "recipes")
        self._write_recipe(recipes)
        out = os.path.join(self.temp.name, "optimized")
        report = optimize_inputs([self.root], recipes, out, dry_run=True)
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["planned"], 1)
        self.assertEqual(report["applied"], 0)
        self.assertFalse(os.path.exists(out))

    def test_optimize_backup_and_stale_recipe(self):
        recipes = os.path.join(self.temp.name, "recipes")
        self._write_recipe(recipes)
        late = {
            "source_sha256": "f" * 64, "asset_id": "gone",
            "source": "gone.nif", "operations": [],
            "lods": [],
        }
        with open(os.path.join(recipes, "gone.json"), "w",
                  encoding="utf-8") as f:
            json.dump(late, f)
        out = os.path.join(self.temp.name, "optimized")
        os.makedirs(out)
        with open(os.path.join(out, "marker.txt"), "w") as f:
            f.write("old")
        report = optimize_inputs([self.root], recipes, out, backup=True)
        self.assertEqual(report["applied"], 1)
        self.assertTrue(os.path.isfile(os.path.join(out + ".bak",
                                                    "marker.txt")))
        self.assertEqual(len(report["stale_recipes"]), 1)
        self.assertEqual(report["manual_review"], [])
        self.assertGreater(report["disk_saving"], 0)

    def test_hash_mismatch_goes_to_manual_review(self):
        recipes = os.path.join(self.temp.name, "recipes")
        recipe = self._write_recipe(recipes)
        recipe["source_sha256"] = "0" * 64
        path = os.path.join(recipes, "m0.recipe.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recipe, f)
        out = os.path.join(self.temp.name, "optimized")
        report = optimize_inputs([self.root], recipes, out)
        self.assertEqual(report["applied"], 0)
        self.assertEqual(report["hash_mismatches"], 1)
        self.assertEqual(len(report["manual_review"]), 1)

    def test_pipeline_with_recipe_and_savings(self):
        recipes = os.path.join(self.temp.name, "recipes")
        self._write_recipe(recipes)
        out = os.path.join(self.temp.name, "build")
        report = run_pipeline(
            [self.root], out, recipes_dir=recipes, skip_candidates=True,
            jobs=2)
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["stages"]["scan"]["status"], "ok")
        self.assertEqual(report["stages"]["optimize"]["applied"], 1)
        self.assertEqual(report["stages"]["validate"]["status"], "ok")
        self.assertIsNotNone(report["savings"])
        self.assertGreater(report["savings"]["triangles"]["saved"], 0)
        self.assertEqual(report["manual_review"], [])
        self.assertTrue(os.path.isfile(os.path.join(
            out, "pipeline_report.json")))
        self.assertTrue(os.path.isfile(os.path.join(
            out, "report", "index.html")))

    def test_pipeline_dry_run_skips_work(self):
        out = os.path.join(self.temp.name, "build")
        report = run_pipeline([self.root], out, dry_run=True,
                              skip_candidates=True)
        self.assertEqual(report["stages"]["candidates"]["status"], "skipped")
        self.assertEqual(report["stages"]["optimize"]["status"], "skipped")
        self.assertEqual(report["stages"]["validate"]["status"], "skipped")
        self.assertFalse(os.path.exists(os.path.join(out, "optimized")))



if __name__ == "__main__":
    unittest.main()
