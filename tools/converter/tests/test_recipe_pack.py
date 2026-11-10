"""Recipe pack manifest, index and selection tests."""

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

from converter.recipe_pack import (load_pack, write_json_pack_manifest,  # noqa: E402
                                   write_manifest_index)


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _recipe(kind: str, name: str, review: str = "approved",
            output_sha: str | None = None) -> dict:
    source_sha = _sha("source:" + name)
    normalized = _sha("normalized:" + name)
    return {
        "kind": kind,
        "recipe_version": 1,
        "asset_id": name + "_" + source_sha[:8],
        "source": name,
        "source_sha256": source_sha,
        "normalized_asset_hash": normalized,
        "normalized_mesh_hash": normalized if kind == "model" else None,
        "normalized_texture_hash": normalized if kind == "texture" else None,
        "tool_version": "0.1.0",
        "operations": [{"type": "resize", "settings": {"ratio": 0.5}}],
        "validation": {},
        "result": {"output_sha256": output_sha or _sha("output:" + name)},
        "review": {"status": review, "author": "test", "notes": ""},
    }


class RecipePackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.pack = os.path.join(self.temp.name, "pack")
        os.makedirs(os.path.join(self.pack, "models"))
        os.makedirs(os.path.join(self.pack, "textures"))

    def _write(self, kind: str, recipe: dict, name: str | None = None) -> str:
        sha = recipe.get("source_sha256") or _sha(name or "missing")
        path = os.path.join(self.pack, kind + "s", f"{sha}.json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(recipe, handle, indent=2)
        return path

    def _manifest(self, **kwargs) -> dict:
        values = {
            "name": "test-pack",
            "version": "1",
            "target_game": "fnv",
            "target_platform": "n3ds-fnv",
            "min_converter_version": "0.1.0",
            "author": "test",
            "license": "CC0",
        }
        values.update(kwargs)
        manifest = write_manifest_index(
            self.pack, name=values["name"], version=values["version"],
            target_game=values["target_game"],
            target_platform=values["target_platform"],
            min_converter_version=values["min_converter_version"],
            author=values["author"], license=values["license"],
            created="2026-01-01T00:00:00Z")
        write_json_pack_manifest(self.pack, manifest)
        return manifest

    def test_manifest_and_approved_selection(self):
        model = _recipe("model", "crate.nif")
        texture = _recipe("texture", "wall.dds")
        self._write("model", model)
        self._write("texture", texture)
        self._manifest()
        pack = load_pack(self.pack)
        self.assertEqual(pack.status, "passed")
        self.assertEqual(len(pack.entries), 2)
        entry, reason = pack.select(model["source_sha256"], "model",
                                    "fnv", "n3ds-fnv")
        self.assertIsNotNone(entry)
        self.assertEqual(reason, "approved")
        self.assertEqual(entry.relative_path.split("/")[0], "models")
        self.assertEqual(pack.status, "passed")

    def test_needs_review_is_not_auto_applied(self):
        recipe = _recipe("model", "tree.nif", review="needs_review")
        self._write("model", recipe)
        self._manifest()
        pack = load_pack(self.pack)
        entry, reason = pack.select(recipe["source_sha256"], "model")
        self.assertIsNone(entry)
        self.assertIn("no approved", reason)
        self.assertEqual(len(pack.review_entries(
            recipe["source_sha256"], "model")), 1)

    def test_invalid_recipe_and_index_tamper(self):
        valid = _recipe("model", "ok.nif")
        invalid = _recipe("model", "bad.nif")
        invalid.pop("validation")
        self._write("model", valid)
        self._write("model", invalid)
        self._manifest()
        pack = load_pack(self.pack)
        self.assertEqual(len(pack.invalid), 1)
        self.assertEqual(pack.status, "needs_review")

        with open(self._write("model", valid), "a", encoding="utf-8") as handle:
            handle.write("\n")
        tampered = load_pack(self.pack)
        self.assertTrue(any("index_hash" in error
                            for error in tampered.manifest_errors))
        self.assertEqual(tampered.status, "failed")

    def test_legacy_directory_without_manifest(self):
        recipe = _recipe("texture", "legacy.dds")
        path = os.path.join(self.pack, "textures",
                            recipe["source_sha256"] + ".json")
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(recipe, handle, indent=2)
        pack = load_pack(self.pack)
        self.assertTrue(pack.legacy)
        self.assertEqual(len(pack.entries), 1)
        self.assertTrue(pack.manifest_warnings)

    def test_pack_target_mismatch_is_not_selected(self):
        recipe = _recipe("model", "crate.nif")
        self._write("model", recipe)
        self._manifest(target_game="fo3", target_platform="n3ds-fo3")
        pack = load_pack(self.pack)
        entry, reason = pack.select(recipe["source_sha256"], "model",
                                    "fnv", "n3ds-fnv")
        self.assertIsNone(entry)
        self.assertIn("does not match", reason)
        compatible, _ = pack.target_compatible("fo3", "n3ds-fo3")
        self.assertTrue(compatible)


if __name__ == "__main__":
    unittest.main()
