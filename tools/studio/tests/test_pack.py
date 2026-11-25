"""M2 file-layer tests: winning files, shadowing and per-asset overlay export."""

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

from studio.adapters.sources import resolve_pack  # noqa: E402
from studio.services.projects import ProjectService  # noqa: E402

import helpers  # noqa: E402


class PackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        game = os.path.join(self.temp.name, "Game")
        self.data = os.path.join(game, "Data")
        self.mod_a = os.path.join(self.temp.name, "mods", "A")
        self.mod_b = os.path.join(self.temp.name, "mods", "B")
        helpers.make_nif(os.path.join(self.data, "meshes"), "base.nif")
        helpers.make_nif(os.path.join(self.data, "meshes"), "override.nif")
        helpers.make_nif(os.path.join(self.mod_a, "meshes"), "override.nif")
        helpers.make_nif(os.path.join(self.mod_b, "meshes"), "override.nif")
        helpers.make_nif(os.path.join(self.mod_b, "meshes"), "only_b.nif")
        self.sources = {"data": self.data,
                        "mods": [self.mod_a, self.mod_b]}

    def test_vfs_winner_and_shadowing(self):
        resolved = resolve_pack(self.sources)
        winner = next(item for item in resolved["files"]
                      if item["virtual_path"].lower() ==
                      "meshes/override.nif")
        self.assertEqual(winner["source_mod"], "B")
        self.assertTrue(winner["shadowed_by"])
        self.assertEqual(winner["source_type"], "loose")

    def test_pack_project_scan_and_batch(self):
        project = ProjectService.create(
            os.path.join(self.temp.name, "project"), name="Pack",
            kind="asset_pack", sources=self.sources, inline_workers=True,
            workers=2)
        try:
            scan = project.scan()
            self.assertTrue(scan["source"]["supported"])
            self.assertEqual(len(scan["source"]["layers"]), 3)
            files = scan["source"]["files"]
            override = next(item for item in files
                            if item["virtual_path"] == "meshes/override.nif")
            self.assertEqual(override["source_layer"], "B")
            run = project.runs.create(ratios=[0.5], weight_scales=[1.0],
                                      size=96, limit=3)
            self.assertTrue(helpers.wait(project, 180))
            detail = project.runs.detail(run["id"])
            self.assertEqual(detail["kind"], "asset_pack")
            self.assertEqual(detail["state"], "completed", detail)
            self.assertEqual(len(detail["candidates"]), 3)
            by_path = {item["virtual_path"]: item
                       for item in detail["candidates"]}
            self.assertIn("meshes/base.nif", by_path)
            self.assertIn("meshes/override.nif", by_path)
            labels = [item["label"] for item in detail["candidates"]]
            self.assertEqual(len(labels), len(set(labels)))
            candidate = by_path["meshes/override.nif"]
            project.candidates.decide(candidate["id"], "approve",
                                      actor="pack-test")
            export = project.builds.export(candidate["id"])
            self.assertTrue(helpers.wait(project, 120))
            export = project.builds.get(export["id"])
            self.assertEqual(export["state"], "ready", export)
            manifest = export["manifest"]
            self.assertEqual(manifest["product"], "asset-overlay")
            output = next(item for item in manifest["files"]
                          if item["kind"] == "output")
            self.assertEqual(output["path"], "Data/meshes/override.nif")
            self.assertTrue(os.path.isfile(os.path.join(
                project.root, "exports", export["id"],
                *output["path"].split("/"))))
            project.builds.verify(export["id"])
            self.assertTrue(helpers.wait(project, 120))
            self.assertEqual(project.builds.get(export["id"])["verify"]["status"],
                             "passed")
            # A combined overlay can include every approved winning asset.
            base = by_path["meshes/base.nif"]
            project.candidates.decide(base["id"], "approve",
                                      actor="pack-test")
            pack_export = project.builds.export_pack(run["id"])
            self.assertTrue(helpers.wait(project, 120))
            pack_export = project.builds.get(pack_export["id"])
            self.assertEqual(pack_export["state"], "ready", pack_export)
            manifest = pack_export["manifest"]
            self.assertEqual(manifest["product"], "asset-overlay")
            self.assertEqual(len(manifest["assets"]), 2)
            paths = {item["path"] for item in manifest["files"]}
            self.assertIn("Data/meshes/base.nif", paths)
            self.assertIn("Data/meshes/override.nif", paths)
            report = next(item for item in manifest["files"]
                          if item["kind"] == "report")
            with open(os.path.join(project.root, "exports", pack_export["id"],
                                   *report["path"].split("/")), "r",
                      encoding="utf-8") as handle:
                report_text = handle.read()
            self.assertNotIn(self.temp.name, report_text)
            project.builds.verify(pack_export["id"])
            self.assertTrue(helpers.wait(project, 120))
            self.assertEqual(
                project.builds.get(pack_export["id"])["verify"]["status"],
                "passed")
            # A new higher-priority mod changes the winning source. A fresh
            # verification must fail instead of trusting the old candidate.
            mod_c = os.path.join(self.temp.name, "mods", "C")
            mesh = helpers.nif_helpers.make_grid(n=6)
            dest = os.path.join(mod_c, "meshes", "override.nif")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "wb") as handle:
                handle.write(helpers.nif_helpers.make_nif(mesh))
            project.local["sources"]["mods"].append(mod_c)
            project.builds.verify(pack_export["id"])
            self.assertTrue(helpers.wait(project, 120))
            stale = project.builds.get(pack_export["id"])["verify"]
            self.assertEqual(stale["status"], "failed")
            self.assertTrue(stale["failures"], stale)
        finally:
            project.close()

    def test_auto_safe_pack_export_records_policy_actor(self):
        project = ProjectService.create(
            os.path.join(self.temp.name, "auto-project"), name="AutoPack",
            kind="asset_pack", sources=self.sources,
            policy={"name": "auto-safe"}, inline_workers=True, workers=1)
        try:
            run = project.runs.create(ratios=[0.5], weight_scales=[1.0],
                                      size=96, limit=1)
            self.assertTrue(helpers.wait(project, 120))
            detail = project.runs.detail(run["id"])
            candidate = detail["candidates"][0]
            export = project.builds.export_pack(run["id"])
            self.assertTrue(helpers.wait(project, 120))
            export = project.builds.get(export["id"])
            self.assertEqual(export["state"], "ready", export)
            refreshed = project.candidates.get(candidate["id"])
            self.assertEqual(refreshed["review"]["status"],
                             "approved_by_policy")
            decisions = project.candidates.decisions(candidate["id"])
            self.assertEqual(decisions[-1]["actor"], "policy:auto-safe")
            self.assertEqual(
                export["manifest"]["assets"][0]["review"]["actor"],
                "policy:auto-safe")
        finally:
            project.close()

    def test_ambiguous_mo2_installation_is_rejected(self):
        root = os.path.join(self.temp.name, "MO2")
        os.makedirs(os.path.join(root, "profiles", "A"))
        os.makedirs(os.path.join(root, "profiles", "B"))
        from studio.adapters.sources import normalize_sources
        with self.assertRaises(Exception):
            normalize_sources({"mo2": root, "data": self.data})

    def test_project_root_inside_pack_inputs_is_rejected(self):
        from studio.errors import ValidationError
        with self.assertRaises(ValidationError):
            ProjectService.create(
                os.path.join(self.data, "StudioProject"), name="bad",
                kind="asset_pack", sources=self.sources,
                inline_workers=True)

    def test_bsa_winner_is_materialized_for_batch(self):
        bsa_data = os.path.join(self.temp.name, "BsaGame", "Data")
        os.makedirs(bsa_data, exist_ok=True)
        nif = helpers.make_nif(os.path.join(self.temp.name, "fixture"))
        with open(nif, "rb") as handle:
            payload = handle.read()
        helpers.nif_helpers.write_bsa(
            os.path.join(bsa_data, "test.bsa"),
            {"meshes/from_bsa.nif": payload})
        project = ProjectService.create(
            os.path.join(self.temp.name, "bsa-project"), name="BSA",
            kind="asset_pack",
            sources={"data": bsa_data, "include_bsa": True},
            inline_workers=True, workers=1)
        try:
            run = project.runs.create(ratios=[0.5], weight_scales=[1.0],
                                      size=96, limit=1)
            self.assertTrue(helpers.wait(project, 120))
            detail = project.runs.detail(run["id"])
            self.assertEqual(len(detail["candidates"]), 1, detail)
            self.assertEqual(detail["candidates"][0]["virtual_path"],
                             "meshes/from_bsa.nif")
        finally:
            project.close()

    def test_one_bad_asset_does_not_hide_other_candidates(self):
        broken = os.path.join(self.mod_b, "meshes", "broken.nif")
        os.makedirs(os.path.dirname(broken), exist_ok=True)
        with open(broken, "wb") as handle:
            handle.write(b"not a nif")
        project = ProjectService.create(
            os.path.join(self.temp.name, "project"), name="Pack",
            kind="asset_pack", sources=self.sources, inline_workers=True,
            workers=2)
        try:
            run = project.runs.create(ratios=[0.5], weight_scales=[1.0],
                                      size=96, limit=4)
            self.assertTrue(helpers.wait(project, 180))
            detail = project.runs.detail(run["id"])
            self.assertGreaterEqual(len(detail["candidates"]), 1)
            failed = [task for task in detail["tasks"]
                      if task["state"] == "failed"]
            self.assertTrue(failed)
            self.assertTrue(all(task["output"] is not None for task in
                                detail["tasks"] if task["state"] == "completed"))
        finally:
            project.close()


if __name__ == "__main__":
    unittest.main()
