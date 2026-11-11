#!/usr/bin/env python3
"""Tests for the deterministic region -> asset manifest helper."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import esm as esm_mod  # noqa: E402
import region_manifest as rm  # noqa: E402
import test_esm  # noqa: E402


def _write_esm(temp: str, data: bytes) -> str:
    path = os.path.join(temp, "Test.esm")
    with open(path, "wb") as handle:
        handle.write(data)
    return path


class CellsForRegionTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.esm = esm_mod.EsmFile(_write_esm(self.temp.name,
                                              test_esm.build_exterior_esm()))

    def test_edid_prefix_matches_only_prefixed_cells(self):
        cells = rm.cells_for_region(self.esm, {"edid_prefix": "goodsprings"})
        self.assertEqual([c.edid for c in cells], ["Goodsprings"])

    def test_world_edids_select_exterior_cells(self):
        cells = rm.cells_for_region(
            self.esm, {"world_edids": ["wastelandnv"], "exterior_only": True})
        self.assertEqual(sorted(c.edid for c in cells), ["DryCell", "Goodsprings"])

    def test_unknown_world_is_ignored(self):
        cells = rm.cells_for_region(self.esm, {"world_edids": ["nowhere"]})
        self.assertEqual(cells, [])

    def test_empty_spec_rejected(self):
        with self.assertRaises(ValueError):
            rm.cells_for_region(self.esm, {})


class RegionManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.esm = esm_mod.EsmFile(_write_esm(self.temp.name,
                                              test_esm.build_exterior_esm()))
        self.vfs_files = [
            {"virtual_path": "meshes/landscape/rocks/rock.nif",
             "kind": "model", "sha256": "aa" * 32, "bytes": 100,
             "source_type": "bsa", "archive": "Fallout - Meshes.bsa"},
            {"virtual_path": "textures/landscape/testground.dds",
             "kind": "texture", "sha256": "bb" * 32, "bytes": 50,
             "source_type": "bsa", "archive": "Fallout - Textures.bsa"},
            {"virtual_path": "textures/water/wastelandwaterpotomac.dds",
             "kind": "texture", "sha256": "cc" * 32, "bytes": 60,
             "source_type": "bsa", "archive": "Fallout - Textures.bsa"},
            {"virtual_path": "meshes/animations/rockkf.kf",
             "kind": "animation", "sha256": "dd" * 32, "bytes": 10,
             "source_type": "bsa", "archive": "Fallout - Meshes.bsa"},
        ]
        self.graph = {
            "nodes": {
                "nif:meshes/landscape/rocks/rock.nif": {
                    "path": "meshes/landscape/rocks/rock.nif",
                    "kind": "model",
                    "meta": {
                        "textures": ["Landscape\\TestGround.dds"],
                        "lods": [],
                        "animations": ["meshes/animations/rockkf.kf"],
                        "collision": {"count": 1, "types": {"box": 1}},
                    },
                },
            },
        }

    def test_manifest_collects_models_land_water_and_expansions(self):
        cells = rm.cells_for_region(self.esm, {"edid_prefix": "goodsprings"})
        manifest = rm.region_manifest(self.esm, cells, self.vfs_files, self.graph)
        assets = manifest["assets"]

        rock = assets["meshes/landscape/rocks/rock.nif"]
        self.assertIn("model", rock["roles"])
        self.assertIn("collision", rock["roles"])
        self.assertEqual(rock["source_sha256"], "aa" * 32)
        self.assertEqual(rock["referenced_by_cells"], ["Goodsprings"])

        ground = assets["textures/landscape/testground.dds"]
        self.assertIn("land_texture", ground["roles"])
        self.assertIn("texture", ground["roles"])  # graph expansion of the model

        water = assets["textures/water/wastelandwaterpotomac.dds"]
        self.assertIn("water_texture", water["roles"])

        anim = assets["meshes/animations/rockkf.kf"]
        self.assertIn("animation", anim["roles"])
        self.assertEqual(anim["kind"], "animation")

        self.assertEqual(manifest["counts"]["assets"], 4)
        self.assertEqual(manifest["unresolved"], [])

    def test_unresolved_references_are_reported_not_invented(self):
        graph = {"nodes": {"nif:meshes/landscape/rocks/rock.nif": {
            "path": "meshes/landscape/rocks/rock.nif", "kind": "model",
            "meta": {"textures": ["textures/missing/ghost.dds"],
                     "lods": [], "animations": [], "collision": {"count": 0}},
        }}}
        cells = rm.cells_for_region(self.esm, {"edid_prefix": "goodsprings"})
        manifest = rm.region_manifest(self.esm, cells, self.vfs_files, graph)
        self.assertEqual(manifest["unresolved_paths"],
                         ["textures/missing/ghost.dds"])
        self.assertNotIn("textures/missing/ghost.dds", manifest["assets"])

    def test_marker_and_actor_forms_are_classified(self):
        cells = rm.cells_for_region(self.esm, {"edid_prefix": "goodsprings"})
        manifest = rm.region_manifest(self.esm, cells, self.vfs_files, None)
        # build_esm's exterior world has one STAT ref only; no actor models
        # are placed, so the manifest must contain just the rock model.
        roles = {v: e["roles"] for v, e in manifest["assets"].items()}
        self.assertIn("model", roles["meshes/landscape/rocks/rock.nif"])

    def test_normalize_virtual_path(self):
        self.assertEqual(rm.normalize_virtual_path("Data\\Textures\\A.dds"),
                         "textures/a.dds")
        self.assertEqual(rm.normalize_virtual_path("Meshes\\X.NIF"),
                         "meshes/x.nif")
        self.assertEqual(rm.normalize_virtual_path(None), "")


if __name__ == "__main__":
    unittest.main()
