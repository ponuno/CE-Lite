"""Texture toolchain tests (synthetic images, no game files)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from niflod.texture import metrics as tex_metrics  # noqa: E402
from niflod.texture import recipes as tex_recipes  # noqa: E402
from niflod.texture import resize as tex_resize  # noqa: E402
from niflod.texture import cli as tex_cli  # noqa: E402
from niflod.texture.api import TextureSession  # noqa: E402
from niflod.texture.classify import classify  # noqa: E402
from niflod.texture.dds_write import write_dds  # noqa: E402
from niflod.texture.image import (TextureImage, load_texture,  # noqa: E402
                                  save_texture)
from niflod.texture.viewer import build_texture_viewer  # noqa: E402
from niflod.texture.lod import export_texture_lods, plan_texture_lods  # noqa: E402

sys.path.insert(0, os.path.join(_TOOLS, "niflod", "tests"))
import helpers  # noqa: E402


def make_rgba(width=64, height=64, alpha=False) -> np.ndarray:
    y, x = np.mgrid[0:height, 0:width]
    rgba = np.empty((height, width, 4), dtype=np.uint8)
    rgba[..., 0] = (x * 255 // max(1, width - 1)).astype(np.uint8)
    rgba[..., 1] = (y * 255 // max(1, height - 1)).astype(np.uint8)
    rgba[..., 2] = ((x + y) * 127 // max(1, width + height - 2)).astype(np.uint8)
    rgba[..., 3] = 255
    if alpha:
        rgba[..., 3] = np.where(((x // 8) + (y // 8)) % 2 == 0, 255, 0).astype(np.uint8)
    return rgba


def make_normal(width=64, height=64) -> np.ndarray:
    rgba = make_rgba(width, height)
    vec = np.stack([
        (rgba[..., 0].astype(np.float32) / 255) * 2 - 1,
        (rgba[..., 1].astype(np.float32) / 255) * 2 - 1,
        np.ones((height, width), dtype=np.float32),
    ], axis=-1)
    vec /= np.linalg.norm(vec, axis=-1, keepdims=True)
    rgba[..., :3] = np.clip((vec * 0.5 + 0.5) * 255, 0, 255).astype(np.uint8)
    return rgba


class TextureImageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)

    def test_dds_encoders_roundtrip(self):
        rgba = make_rgba(16, 16, alpha=True)
        for fmt in ("dxt1", "dxt3", "dxt5", "bc5", "rgba"):
            path = os.path.join(self.temp.name, f"{fmt}.dds")
            info = write_dds(path, [rgba], fmt)
            loaded = load_texture(path)
            self.assertEqual(loaded.width, 16)
            self.assertEqual(loaded.height, 16)
            self.assertGreater(info["bytes"], 128)

    def test_save_png_and_load(self):
        path = os.path.join(self.temp.name, "a.png")
        rgba = make_rgba(32, 16, alpha=True)
        save_texture(TextureImage("a", rgba), path)
        loaded = load_texture(path)
        self.assertEqual((loaded.width, loaded.height), (32, 16))
        self.assertTrue(loaded.has_alpha)

    def test_classification(self):
        image = TextureImage("textures/architecture/wall.dds", make_rgba(4, 4))
        self.assertEqual(classify(image)["semantic"], "diffuse")
        self.assertEqual(classify(image, "textures/a/wall_n.dds")["semantic"],
                         "normal")
        self.assertEqual(classify(image, "textures/signs/guns_sign.dds")["semantic"],
                         "sign_text")
        self.assertEqual(classify(image, "textures/trees/oak_leaf.dds")["semantic"],
                         "foliage")


class ResizeTests(unittest.TestCase):
    def test_normal_resize_renormalizes(self):
        rgba = make_normal(64, 64)
        image = TextureImage("n.dds", rgba)
        out, warnings = tex_resize.resize(image, 32, 32, semantic="normal")
        self.assertEqual(out.shape, (32, 32, 4))
        vec = out[..., :3].astype(np.float32) / 127.5 - 1
        lengths = np.linalg.norm(vec, axis=2)
        self.assertLess(abs(float(lengths.mean()) - 1.0), 0.03)
        self.assertEqual(warnings, [])

    def test_alpha_survives_diffuse_resize(self):
        rgba = make_rgba(64, 64, alpha=True)
        image = TextureImage("a.png", rgba)
        out, _ = tex_resize.resize(image, 16, 16, semantic="diffuse")
        self.assertTrue(np.any(out[..., 3] < 128))
        self.assertTrue(np.any(out[..., 3] > 128))

    def test_mipmaps_dimensions(self):
        levels, stats = tex_resize.generate_mipmaps(make_rgba(64, 64), "diffuse")
        self.assertEqual([level.shape[:2] for level in levels],
                         [(64, 64), (32, 32), (16, 16), (8, 8), (4, 4)])
        self.assertEqual(len(stats), 4)


class MetricsTests(unittest.TestCase):
    def test_identical_image_passes(self):
        rgba = make_rgba(32, 32, alpha=True)
        m = tex_metrics.compare(rgba, rgba, "diffuse", source_bytes=1000,
                                output_bytes=400)
        self.assertAlmostEqual(m["pixel_error"], 0.0)
        self.assertAlmostEqual(m["ssim"], 1.0)
        self.assertAlmostEqual(m["alpha_error"], 0.0)
        self.assertGreaterEqual(m["estimated_vram_saving"], 0.0)

    def test_normal_error_is_zero_for_identical(self):
        rgba = make_normal(32, 32)
        m = tex_metrics.compare(rgba, rgba, "normal")
        self.assertLess(m["normal_angular_error"], 1e-3)


class TextureRecipeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "Tires01.dds")
        rgba = make_rgba(64, 64)
        write_dds(self.path, [rgba], "dxt1")
        self.image = load_texture(self.path)

    def test_apply_and_verify(self):
        ops = [{"type": "resize", "width": 32, "height": 32},
               {"type": "generate_mipmaps"}]
        out_dir = os.path.join(self.temp.name, "out")
        report = tex_recipes.apply_texture_recipe(
            self.path, self._recipe_path(ops), out_dir)
        self.assertTrue(os.path.isfile(report["output"]["path"]))
        self.assertEqual(report["source_match"], True)
        verify = tex_recipes.verify_texture_recipe(
            self.path, self._recipe_path(ops),
            os.path.join(self.temp.name, "verify"))
        self.assertTrue(verify["source_match"])

    def _recipe_path(self, ops):
        metrics = tex_metrics.compare(self.image.rgba, self.image.rgba,
                                      "diffuse", source_bytes=100,
                                      output_bytes=100)
        recipe = tex_recipes.make_texture_recipe(
            self.image, "diffuse", ops, metrics)
        path = os.path.join(self.temp.name, "texture_recipe.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recipe, f)
        return path

    def test_hash_mismatch(self):
        path = self._recipe_path([{"type": "resize", "width": 32, "height": 32}])
        with open(path, "r", encoding="utf-8") as f:
            recipe = json.load(f)
        recipe["source_sha256"] = "f" * 64
        with open(path, "w", encoding="utf-8") as f:
            json.dump(recipe, f)
        with self.assertRaises(tex_recipes.TextureRecipeMismatch) as ctx:
            tex_recipes.apply_texture_recipe(self.path, path,
                                             os.path.join(self.temp.name, "x"))
        self.assertIn("Source texture does not match recipe.",
                      str(ctx.exception))

    def test_recipe_has_shared_contract(self):
        from niflod.recipe_schema import validate_recipe
        metrics = tex_metrics.compare(self.image.rgba, self.image.rgba,
                                      "diffuse", source_bytes=100,
                                      output_bytes=100)
        recipe = tex_recipes.make_texture_recipe(
            self.image, "diffuse",
            [{"type": "resize", "width": 32, "height": 32}], metrics,
            review={"status": "needs_review"})
        report = validate_recipe(recipe, kind="texture", strict=True)
        self.assertEqual(report["status"], "passed", report)
        self.assertEqual(recipe["kind"], "texture")
        self.assertTrue(recipe["tool_version"])
        self.assertEqual(recipe["normalized_asset_hash"],
                         recipe["normalized_texture_hash"])
        self.assertEqual(recipe["review"]["status"], "needs_review")
        self.assertEqual(recipe["source"], "Tires01.dds")


from niflod.texture.deps import scan_nif  # noqa: E402


class DependencyTests(unittest.TestCase):
    def test_scan_nif_textures(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "model.nif")
            with open(path, "wb") as f:
                f.write(helpers.make_nif(texture="textures/test/wall.dds",
                                         normal_texture="textures/test/wall_n.dds"))
            report = scan_nif(path)
            self.assertEqual(len(report["textures"]), 2)
            self.assertEqual(report["textures"][0]["path"],
                             "textures/test/wall.dds")


class BatchTests(unittest.TestCase):
    def test_apply_folder_and_hash_mismatch(self):
        with tempfile.TemporaryDirectory() as td:
            input_dir = os.path.join(td, "input")
            recipes_dir = os.path.join(td, "recipes")
            out_dir = os.path.join(td, "out")
            os.makedirs(input_dir); os.makedirs(recipes_dir)
            path = os.path.join(input_dir, "a.dds")
            write_dds(path, [make_rgba(64, 64)], "dxt1")
            image = load_texture(path)
            metrics = tex_metrics.compare(image.rgba, image.rgba,
                                          source_bytes=100, output_bytes=100)
            recipe = tex_recipes.make_texture_recipe(
                image, "diffuse", [{"type": "resize", "width": 32,
                                    "height": 32}], metrics)
            with open(os.path.join(recipes_dir, "a.json"), "w",
                      encoding="utf-8") as f:
                json.dump(recipe, f)
            report = tex_recipes.apply_folder(input_dir, recipes_dir, out_dir)
            self.assertEqual(report["applied"], 1)
            self.assertEqual(report["hash_mismatches"], 0)
            self.assertGreater(report["disk_saving"], 0)
            # Change the input; the stem still matches a recipe -> mismatch.
            write_dds(path, [make_rgba(64, 64, alpha=True)], "dxt5")
            report = tex_recipes.apply_folder(input_dir, recipes_dir, out_dir)
            self.assertEqual(report["hash_mismatches"], 1)

    def test_apply_folder_dry_run_and_backup(self):
        with tempfile.TemporaryDirectory() as td:
            input_dir = os.path.join(td, "input")
            recipes_dir = os.path.join(td, "recipes")
            out_dir = os.path.join(td, "out")
            os.makedirs(input_dir)
            os.makedirs(recipes_dir)
            path = os.path.join(input_dir, "a.dds")
            write_dds(path, [make_rgba(64, 64)], "dxt1")
            image = load_texture(path)
            metrics = tex_metrics.compare(image.rgba, image.rgba,
                                          source_bytes=100, output_bytes=100)
            recipe = tex_recipes.make_texture_recipe(
                image, "diffuse", [{"type": "resize", "width": 32,
                                    "height": 32}], metrics)
            with open(os.path.join(recipes_dir, "a.json"), "w",
                      encoding="utf-8") as f:
                json.dump(recipe, f)
            dry = tex_recipes.apply_folder(input_dir, recipes_dir, out_dir,
                                           dry_run=True)
            self.assertTrue(dry["dry_run"])
            self.assertEqual(dry["planned"], 1)
            self.assertEqual(dry["applied"], 0)
            self.assertFalse(os.path.exists(out_dir))
            os.makedirs(out_dir)
            with open(os.path.join(out_dir, "marker.txt"), "w") as f:
                f.write("old")
            report = tex_recipes.apply_folder(input_dir, recipes_dir, out_dir,
                                              backup=True)
            self.assertEqual(report["applied"], 1)
            self.assertTrue(os.path.isfile(
                os.path.join(out_dir + ".bak", "marker.txt")))

    def test_cli_atlas_writes_dds_and_mapping(self):
        with tempfile.TemporaryDirectory() as td:
            paths = []
            for name, alpha in (("a.dds", False), ("b.dds", False)):
                path = os.path.join(td, name)
                write_dds(path, [make_rgba(32, 32, alpha=alpha)], "dxt1")
                paths.append(path)
            out = os.path.join(td, "atlas")
            args = SimpleNamespace(
                textures=paths, out=out, game="", name="props",
                atlas_path="textures/atlas/props.dds", max_size=256,
                padding=2, format="dxt5", no_mipmaps=False,
                allow_mixed_alpha=False)
            self.assertEqual(tex_cli.cmd_atlas(args), 0)
            atlas_path = os.path.join(out, "props.dds")
            self.assertTrue(os.path.isfile(atlas_path))
            loaded = load_texture(atlas_path)
            self.assertGreaterEqual(loaded.width, 64)
            with open(os.path.join(out, "atlas_mapping.json"),
                      encoding="utf-8") as f:
                mapping = json.load(f)
            self.assertEqual(mapping["atlas"],
                             "textures/atlas/props.dds")
            self.assertEqual(len(mapping["mapping"]), 2)
            self.assertTrue(all(item["atlas"] ==
                                "textures/atlas/props.dds"
                                for item in mapping["mapping"]))


class TextureLodTests(unittest.TestCase):
    def test_plan_and_export(self):
        with tempfile.TemporaryDirectory() as td:
            source = os.path.join(td, "tex.dds")
            write_dds(source, [make_rgba(64, 64)], "dxt1")
            plan = plan_texture_lods([source])
            self.assertEqual(len(plan["textures"]), 1)
            self.assertEqual(len(plan["textures"][0]["lods"]), 4)
            self.assertEqual(plan["textures"][0]["lods"][0]["resolution"],
                             [64, 64])
            report = export_texture_lods(source, os.path.join(td, "lods"))
            self.assertEqual(len(report["lods"]), 4)
            for lod in report["lods"]:
                self.assertTrue(os.path.isfile(lod["output"]["path"]))


class TextureViewerTests(unittest.TestCase):
    def test_html_viewer(self):
        with tempfile.TemporaryDirectory() as td:
            source = os.path.join(td, "source.dds")
            optimized = os.path.join(td, "optimized.dds")
            write_dds(source, [make_rgba(64, 64, alpha=True)], "dxt5")
            write_dds(optimized, [make_rgba(32, 32, alpha=True)], "dxt5")
            result = build_texture_viewer(
                source, optimized, os.path.join(td, "viewer"),
                semantic="diffuse")
            self.assertTrue(os.path.isfile(result["viewer"]))
            with open(result["viewer"], encoding="utf-8") as f:
                text = f.read()
            self.assertIn("Texture comparison", text)
            self.assertIn("Mip levels", text)
            self.assertIn("Difference", text)


class TextureApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = os.path.join(self.temp.name, "tex.dds")
        write_dds(self.path, [make_rgba(64, 64, alpha=True)], "dxt5")
        self.session = TextureSession(self.path,
                                      os.path.join(self.temp.name, "session"))

    def test_resize_export_rollback(self):
        result = self.session.dispatch({"operation": "resize", "ratio": 0.5})
        self.assertTrue(result["ok"], result)
        self.assertEqual(result["resolution"], [32, 32])
        export = self.session.dispatch({"operation": "export"})
        self.assertTrue(export["ok"], export)
        self.assertTrue(os.path.isfile(export["export"]["path"]))
        recipe = self.session.dispatch({"operation": "save_recipe"})
        self.assertTrue(recipe["ok"], recipe)
        self.assertTrue(os.path.isfile(recipe["recipe"]))
        from niflod.recipe_schema import validate_recipe
        with open(recipe["recipe"], "r", encoding="utf-8") as f:
            saved = json.load(f)
        schema = validate_recipe(saved, strict=True)
        self.assertEqual(schema["status"], "passed", schema)
        rollback = self.session.dispatch({"operation": "rollback"})
        self.assertTrue(rollback["ok"], rollback)
        self.assertEqual(rollback["state"]["resolution"], [64, 64])

    def test_variants_do_not_choose(self):
        result = self.session.dispatch({"operation": "variants",
                                        "ratios": [0.5]})
        self.assertTrue(result["ok"], result)
        self.assertEqual(len(result["variants"]), 1)
        self.assertIn("no winner", result["note"])


if __name__ == "__main__":
    unittest.main()
