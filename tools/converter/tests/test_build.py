"""End-to-end converter build tests: transaction, determinism, validation."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "converter", "tests"))

import support  # noqa: E402
from converter.build import run_build  # noqa: E402
from converter.checks import validate_build, verify_build  # noqa: E402
from converter.graph import build_graph  # noqa: E402
from converter.package import package_build  # noqa: E402
from converter.vfs import resolve_layers  # noqa: E402


def _hash(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _overlay_hashes(build: str) -> dict[str, str]:
    with open(os.path.join(build, "overlay_manifest.json"),
              encoding="utf-8") as handle:
        manifest = json.load(handle)
    result = {}
    for entry in manifest["entries"]:
        path = os.path.join(build, "overlay", *entry["path"].split("/"))
        result[entry["path"]] = _hash(path)
    return result


class BuildTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.files = support.make_data(self.root)
        self.recipes = os.path.join(self.root, "recipes")
        os.makedirs(self.recipes)
        self.source_hashes = {
            path: _hash(path) for path in self.files.values()
            if isinstance(path, str) and os.path.isfile(path)
        }

    def test_build_is_transactional_and_never_edits_sources(self):
        result = run_build(
            self.files["data"], recipes=self.recipes,
            out_root=os.path.join(self.root, "build"), profile="safe")
        self.assertIn(result["status"], ("passed", "needs_review"))
        build = result["out"]
        self.assertTrue(os.path.isdir(build))
        self.assertFalse(os.path.isdir(build + ".tmp"))
        self.assertTrue(os.path.isfile(os.path.join(build, "overlay",
                                                    "meshes", "test",
                                                    "grid.nif")))
        for path, expected in self.source_hashes.items():
            self.assertEqual(_hash(path), expected, path)
        report = validate_build(build)
        self.assertEqual(report["status"], "passed", report)
        verified = verify_build(build)
        self.assertEqual(verified["status"], "passed", verified)

    def test_fallback_recipes_reapply_byte_identical(self):
        # A model with no approved recipe goes through the safe fallback;
        # the generated fallback recipe must store the full optimizer
        # settings, otherwise verify reports "reapplied output hash differs".
        empty_pack = support.write_pack(os.path.join(self.root, "empty-pack"))
        result = run_build(
            self.files["data"], recipes=empty_pack,
            out_root=os.path.join(self.root, "fallback-build"),
            profile="safe")
        self.assertIn(result["status"], ("passed", "needs_review"))
        used = json.load(open(os.path.join(
            result["out"], "recipes_used.json"), encoding="utf-8"))
        fallback_entries = [e for e in used.get("entries", [])
                            if e.get("kind") == "model"]
        self.assertTrue(fallback_entries)
        for entry in fallback_entries:
            recipe_rel = entry["recipe"]
            recipe = json.load(open(os.path.join(
                result["out"], *recipe_rel.split("/")), encoding="utf-8"))
            for op in recipe.get("operations", []):
                if op.get("type") == "simplify":
                    settings = op.get("settings") or {}
                    self.assertIn("silhouette_weight", settings,
                                  "fallback recipe must store full settings")
        verified = verify_build(result["out"])
        hash_errors = [e for e in verified.get("errors", [])
                       if "reapplied output hash differs" in e]
        self.assertEqual(hash_errors, [], verified.get("errors"))

    def test_dry_run_writes_nothing(self):
        root = os.path.join(self.root, "build")
        result = run_build(self.files["data"], recipes=self.recipes,
                           out_root=root, dry_run=True)
        self.assertTrue(result["dry_run"])
        self.assertFalse(os.path.exists(root))
        self.assertEqual(result["status"], "ok")

    def test_second_run_reuses_cache_and_same_hashes(self):
        root = os.path.join(self.root, "build")
        first = run_build(self.files["data"], recipes=self.recipes,
                          out_root=root)
        hashes = _overlay_hashes(first["out"])
        second = run_build(self.files["data"], recipes=self.recipes,
                           out_root=root, force=True)
        self.assertGreater(second["cache"]["hits"], 0)
        self.assertEqual(_overlay_hashes(second["out"]), hashes)
        self.assertTrue(os.path.isdir(second["out"] + ".previous"))

    def test_same_inputs_different_root_have_same_overlay(self):
        first = run_build(self.files["data"], recipes=self.recipes,
                          out_root=os.path.join(self.root, "b1"))
        second = run_build(self.files["data"], recipes=self.recipes,
                           out_root=os.path.join(self.root, "b2"))
        self.assertEqual(first["build_id"], second["build_id"])
        self.assertEqual(_overlay_hashes(first["out"]),
                         _overlay_hashes(second["out"]))

    def test_failed_recipe_validation_never_replaces_source(self):
        resolved = resolve_layers(self.files["data"])
        graph = build_graph(resolved)
        texture = next(node for node in graph["nodes"].values()
                       if node["path"] == "textures/test/wall.dds")
        item = support.recipe(
            "texture", "wall.dds", texture["sha256"],
            operations=[{"type": "resize", "settings": {"ratio": 0.25}}],
            validation={"max_pixel_error": -0.1, "max_alpha_error": -0.1})
        support.write_pack(self.recipes, [item])
        result = run_build(self.files["data"], recipes=self.recipes,
                           out_root=os.path.join(self.root, "build"))
        self.assertNotIn("textures/test/wall.dds", _overlay_hashes(result["out"]))
        self.assertFalse(os.path.isfile(os.path.join(
            result["out"], "overlay", "textures", "test", "wall.dds")))
        self.assertTrue(any(
            entry["path"] == "textures/test/wall.dds" and
            entry["status"] == "validation_failed"
            for entry in result["items"]))

    def test_approved_recipe_is_applied_and_hash_checked(self):
        from niflod.exporter import export_model
        from niflod.importer import import_nif
        from niflod.metrics import metrics_report
        from niflod.optimizer import simplify_model
        from niflod.recipes import load_profile, make_recipe, \
            settings_from_profile
        from niflod.validator import validate

        source = self.files["model"]
        model = import_nif(source)
        profile = load_profile("static_prop")
        optimized, _ = simplify_model(
            model, settings_from_profile(profile, 0.5))
        metrics = metrics_report(model, optimized)
        validation = validate(model, optimized, metrics)
        self.assertEqual(validation["status"], "passed", validation)
        out = os.path.join(self.root, "recipe_output.nif")
        export_model(optimized, source, out)
        item = make_recipe(
            model, "static_prop", profile,
            [{"type": "simplify", "settings": {"target_ratio": 0.5}}],
            metrics, validation)
        item["result"]["output_sha256"] = _hash(out)
        item["review"] = {"status": "approved", "author": "test",
                          "notes": ""}
        support.write_pack(self.recipes, [item])
        result = run_build(self.files["data"], recipes=self.recipes,
                           out_root=os.path.join(self.root, "build"))
        self.assertEqual(result["counts"]["recipes"], 1)
        overlay = os.path.join(result["out"], "overlay", "meshes", "test",
                               "grid.nif")
        self.assertTrue(os.path.isfile(overlay))
        self.assertEqual(_hash(overlay), _hash(out))
        self.assertEqual(validate_build(result["out"])["status"], "passed")
        self.assertEqual(verify_build(result["out"])["status"], "passed")

    def test_texture_recipe_png_extension_is_reencoded_as_dds(self):
        resolved = resolve_layers(self.files["data"])
        graph = build_graph(resolved)
        texture = next(node for node in graph["nodes"].values()
                       if node["path"] == "textures/test/wall.dds")
        item = support.recipe(
            "texture", "wall.dds", texture["sha256"],
            operations=[{"type": "resize", "width": 128, "height": 128},
                        {"type": "generate_mipmaps"}],
            validation={"max_pixel_error": 1.0, "max_alpha_error": 1.0,
                        "min_ssim": 0.0})
        item["output_extension"] = ".png"
        support.write_pack(self.recipes, [item])
        result = run_build(self.files["data"], recipes=self.recipes,
                           out_root=os.path.join(self.root, "build"))
        entry = next(entry for entry in result["items"]
                     if entry["path"] == "textures/test/wall.dds")
        self.assertEqual(entry["status"], "replaced", entry)
        self.assertEqual(entry["output"], "optimized/textures/test/wall.dds")
        overlay = os.path.join(result["out"], "overlay", "textures", "test",
                               "wall.dds")
        self.assertTrue(os.path.isfile(overlay))
        with open(overlay, "rb") as handle:
            self.assertEqual(handle.read(4), b"DDS ")
        self.assertEqual(_hash(overlay), entry["output_sha256"])
        self.assertEqual(verify_build(result["out"])["status"], "passed")

    def test_second_run_does_not_restore_png_as_dds(self):
        resolved = resolve_layers(self.files["data"])
        graph = build_graph(resolved)
        texture = next(node for node in graph["nodes"].values()
                       if node["path"] == "textures/test/wall.dds")
        item = support.recipe(
            "texture", "wall.dds", texture["sha256"],
            operations=[{"type": "resize", "width": 128, "height": 128}],
            validation={"max_pixel_error": 1.0, "max_alpha_error": 1.0,
                        "min_ssim": 0.0})
        item["output_extension"] = ".png"
        support.write_pack(self.recipes, [item])
        root = os.path.join(self.root, "build")
        first = run_build(self.files["data"], recipes=self.recipes,
                          out_root=root)
        hashes = _overlay_hashes(first["out"])
        second = run_build(self.files["data"], recipes=self.recipes,
                           out_root=root, force=True)
        self.assertEqual(_overlay_hashes(second["out"]), hashes)
        overlay = os.path.join(second["out"], "overlay", "textures", "test",
                               "wall.dds")
        with open(overlay, "rb") as handle:
            self.assertEqual(handle.read(4), b"DDS ")

    def test_package_writes_runtime_manifest(self):
        result = run_build(self.files["data"], recipes=self.recipes,
                           out_root=os.path.join(self.root, "build"))
        runtime = package_build(result["out"])
        self.assertIn(runtime["status"], ("passed", "partial"))
        manifest = os.path.join(result["out"], "runtime", "manifest.json")
        self.assertTrue(os.path.isfile(manifest))
        with open(manifest, encoding="utf-8") as handle:
            value = json.load(handle)
        self.assertEqual(value["kind"], "ce-lite-runtime-manifest")
        self.assertGreaterEqual(value["counts"]["models"], 1)
        import sys as _sys
        _sys.path.insert(0, os.path.join(_TOOLS, "assets"))
        import f3m
        for model in value["models"]:
            path = os.path.join(runtime["out"], *model["output"].split("/"))
            scene = f3m.read_f3m(path)
            self.assertGreaterEqual(len(scene.get("meshes", [])), 1)
        for texture in value["textures"]:
            path = os.path.join(runtime["out"], *texture["output"].split("/"))
            self.assertGreater(os.path.getsize(path), 0)

    def test_bsa_entries_are_resolved_and_materialized(self):
        data = os.path.join(self.root, "bsa", "Data")
        os.makedirs(data)
        nif = os.path.join(self.root, "fixture.nif")
        dds = os.path.join(self.root, "fixture.dds")
        support.helpers.write_nif(nif, texture="textures/test/wall.dds")
        support.make_dds(dds, 128, 128)

        def read_bytes(path: str) -> bytes:
            with open(path, "rb") as handle:
                return handle.read()

        support.helpers.write_bsa(os.path.join(data, "Fixture.bsa"), {
            "meshes/test/grid.nif": read_bytes(nif),
            "textures/test/wall.dds": read_bytes(dds),
        })
        result = run_build(data, recipes=self.recipes,
                           out_root=os.path.join(self.root, "bsa-build"),
                           include_bsa=True)
        self.assertIn(result["status"], ("passed", "needs_review"))
        self.assertTrue(os.path.isfile(os.path.join(
            result["out"], "overlay", "meshes", "test", "grid.nif")))
        report = validate_build(result["out"])
        self.assertEqual(report["status"], "passed", report)


if __name__ == "__main__":
    unittest.main()
