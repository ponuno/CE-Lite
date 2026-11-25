"""Asset-pack texture resolution, explicit selection and batch agent."""

from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.providers.mock import ScriptedProvider, iterative_policy  # noqa: E402
from studio.services.projects import ProjectService  # noqa: E402
from studio.services.secrets import SecretStore  # noqa: E402
from studio.util import sha256_file  # noqa: E402

import helpers  # noqa: E402


def _dds(color):
    width = height = 2
    header = bytearray(124)
    struct.pack_into("<I", header, 0, 124)
    struct.pack_into("<I", header, 4, 0x1007)
    struct.pack_into("<I", header, 8, height)
    struct.pack_into("<I", header, 12, width)
    struct.pack_into("<I", header, 16, width * 4)
    struct.pack_into("<I", header, 72, 32)
    struct.pack_into("<I", header, 76, 0x41)
    struct.pack_into("<I", header, 84, 32)
    struct.pack_into("<I", header, 88, 0x00FF0000)
    struct.pack_into("<I", header, 92, 0x0000FF00)
    struct.pack_into("<I", header, 96, 0x000000FF)
    struct.pack_into("<I", header, 100, 0xFF000000)
    r, g, b, a = color
    return b"DDS " + bytes(header) + bytes([b, g, r, a]) * (width * height)


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as handle:
        handle.write(data)


class PackTextureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.data = os.path.join(self.temp.name, "Data")
        self.mod = os.path.join(self.temp.name, "mod")
        os.makedirs(os.path.join(self.data, "meshes"))
        os.makedirs(os.path.join(self.mod, "textures"))
        nif = helpers.nif_helpers.make_nif(texture="textures/foo.dds")
        helpers.nif_helpers.write_bsa(
            os.path.join(self.data, "test.bsa"), {
                "meshes/from_bsa.nif": nif,
                "textures/foo.dds": _dds((255, 0, 0, 255)),
            })
        self.loose_texture = os.path.join(self.mod, "textures", "foo.dds")
        _write(self.loose_texture, _dds((0, 255, 0, 255)))
        self.project = ProjectService.create(
            os.path.join(self.temp.name, "project"), name="Pack",
            kind="asset_pack",
            sources={"data": self.data, "mods": [self.mod],
                     "include_bsa": True},
            inline_workers=True,
            secrets=SecretStore(os.path.join(self.temp.name, "secrets")))

    def tearDown(self):
        self.project.close()

    def test_catalog_search_and_explicit_selection(self):
        catalog = self.project.packs.catalog(query="from_bsa")
        self.assertEqual(catalog["total"], 1)
        self.assertEqual(catalog["assets"][0]["virtual_path"],
                         "meshes/from_bsa.nif")
        empty = self.project.packs.catalog(query="no-such-model")
        self.assertEqual(empty["total"], 0)
        run = self.project.runs.create(
            ratios=[0.5], size=96, assets=["meshes/from_bsa.nif"])
        self.assertTrue(helpers.wait(self.project, 120))
        detail = self.project.runs.detail(run["id"])
        self.assertEqual(detail["state"], "completed")
        self.assertEqual(detail["input_snapshot"]["selected"], 1)

    def test_winning_loose_texture_overrides_bsa(self):
        from studio.adapters.sources import resolve_pack
        resolved = resolve_pack(self.project.packs.sources(), hash_files=True)
        item = next(entry for entry in resolved["files"]
                    if entry["virtual_path"] == "meshes/from_bsa.nif")
        item["source_path"] = self.project.packs._materialize_bsa(item)
        report = self.project.packs.resolve_textures(
            item, resolved, resolved["vfs"]["signature"])
        self.assertEqual(report["support"], "resolved")
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["textures"][0]["source_type"], "loose")
        self.assertEqual(report["textures"][0]["sha256"],
                         sha256_file(self.loose_texture))

    def test_pack_run_records_resolved_textures(self):
        run = self.project.runs.create(
            ratios=[0.5], size=96, assets=["meshes/from_bsa.nif"])
        self.assertTrue(helpers.wait(self.project, 120))
        detail = self.project.runs.detail(run["id"])
        self.assertEqual(detail["state"], "completed")
        self.assertEqual(detail["input_snapshot"]["texture_support"],
                         "resolved")
        self.assertTrue(detail["candidates"])
        candidate = detail["candidates"][0]
        self.assertEqual(candidate["texture_support"], "resolved")
        self.assertEqual(candidate["validation"]["status"], "passed")


class PackAgentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.temp.cleanup)
        self.data = os.path.join(self.temp.name, "Data")
        self.mod = os.path.join(self.temp.name, "mod")
        os.makedirs(os.path.join(self.data, "meshes"))
        os.makedirs(os.path.join(self.mod, "textures"))
        loose = helpers.nif_helpers.make_nif(texture="textures/loose.dds")
        _write(os.path.join(self.data, "meshes", "loose.nif"), loose)
        _write(os.path.join(self.data, "textures", "loose.dds"),
               _dds((20, 40, 60, 255)))
        bsa_nif = helpers.nif_helpers.make_nif(texture="textures/bsa.dds")
        helpers.nif_helpers.write_bsa(
            os.path.join(self.data, "test.bsa"), {
                "meshes/from_bsa.nif": bsa_nif,
                "textures/bsa.dds": _dds((255, 0, 0, 255)),
            })
        _write(os.path.join(self.mod, "textures", "bsa.dds"),
               _dds((0, 255, 0, 255)))
        self.project = ProjectService.create(
            os.path.join(self.temp.name, "project"), name="Pack",
            kind="asset_pack",
            sources={"data": self.data, "mods": [self.mod],
                     "include_bsa": True},
            inline_workers=True,
            secrets=SecretStore(os.path.join(self.temp.name, "secrets")))
        self.project.secrets.set("openai", "sk-pack-agent")
        self.project.agent_loop.provider_factory = \
            lambda profile: ScriptedProvider(profile, iterative_policy)

    def tearDown(self):
        self.project.close()

    def test_batch_agent_per_asset_proposals_and_combined_export(self):
        run = self.project.agent_loop.create_pack_run({
            "goal": "reduce triangles for both buildings",
            "consent": True,
            "images_consent": True,
            "provider": "openai",
            "model": "mock-vision-1",
            "assets": ["meshes/loose.nif", "meshes/from_bsa.nif"],
            "budget": {
                "max_steps": 8, "max_tool_calls": 24, "max_candidates": 3,
                "max_requests": 16, "max_tokens": 100_000,
                "max_output_tokens": 500, "max_images": 16,
                "max_wall_seconds": 600,
            },
        })
        self.assertTrue(helpers.wait(self.project, 240))
        detail = self.project.agent_loop.detail(run["id"])
        self.assertEqual(detail["state"], "waiting_user")
        self.assertEqual(detail["scope_kind"], "asset_pack")
        self.assertEqual(len(detail["children"]), 2)
        self.assertEqual(len(detail["proposals"]), 2)
        self.assertGreaterEqual(len(detail["candidates"]), 4)
        self.assertTrue(detail["mock"])
        for child in detail["children"]:
            self.assertIn(child["state"], ("waiting_user", "completed"))
            self.assertEqual(child["proposals"], 1)
            self.assertGreaterEqual(child["candidates"], 2)
        # Approve the proposed candidate for each asset.
        for proposal in detail["proposals"]:
            self.project.candidates.decide(
                proposal["candidate_id"], "approve", actor="test-user")
        export = self.project.builds.export_pack(run["run_id"])
        self.assertTrue(helpers.wait(self.project, 240))
        export = self.project.builds.get(export["id"])
        self.assertEqual(export["state"], "ready")
        self.assertEqual(export["verify"]["status"], "passed")
        self.assertEqual(len(export["manifest"]["assets"]), 2)
        paths = {asset["virtual_path"]
                 for asset in export["manifest"]["assets"]}
        self.assertEqual(paths, {"meshes/loose.nif",
                                 "meshes/from_bsa.nif"})
        candidate_sources = {
            candidate["virtual_path"]: candidate["validation"]["source_sha256"]
            for candidate in detail["candidates"]}
        for asset in export["manifest"]["assets"]:
            self.assertEqual(asset["source_sha256"],
                             candidate_sources[asset["virtual_path"]])

    def test_batch_agent_keeps_partial_failures_visible(self):
        data = os.path.join(self.temp.name, "partial", "Data")
        good = helpers.make_nif(os.path.join(data, "meshes"), "good.nif")
        bad = os.path.join(data, "meshes", "bad.nif")
        _write(bad, b"not a nif")
        project = ProjectService.create(
            os.path.join(self.temp.name, "partial-project"), name="Partial",
            kind="asset_pack", sources={"data": data},
            inline_workers=True,
            secrets=SecretStore(os.path.join(self.temp.name, "partial-secrets")))
        try:
            project.secrets.set("openai", "sk-partial")
            project.agent_loop.provider_factory = \
                lambda profile: ScriptedProvider(profile, iterative_policy)
            run = project.agent_loop.create_pack_run({
                "goal": "optimise both assets",
                "consent": True, "images_consent": True,
                "provider": "openai", "model": "mock-vision-1",
                "assets": ["meshes/good.nif", "meshes/bad.nif"],
                "budget": {
                    "max_steps": 8, "max_tool_calls": 24,
                    "max_candidates": 3, "max_requests": 16,
                    "max_tokens": 100_000, "max_output_tokens": 500,
                    "max_images": 16, "max_wall_seconds": 600,
                },
            })
            self.assertTrue(helpers.wait(project, 240))
            detail = project.agent_loop.detail(run["id"])
            self.assertEqual(detail["state"], "waiting_user")
            states = sorted(child["state"] for child in detail["children"])
            self.assertEqual(states, ["failed", "waiting_user"])
            self.assertEqual(len(detail["proposals"]), 1)
            self.assertGreaterEqual(len(detail["candidates"]), 2)
            self.assertEqual(detail["summary"]["assets_failed"], 1)
            proposal = detail["proposals"][0]
            project.candidates.decide(proposal["candidate_id"], "approve",
                                      actor="test-user")
            export = project.builds.export_pack(run["run_id"])
            self.assertTrue(helpers.wait(project, 240))
            export = project.builds.get(export["id"])
            self.assertEqual(export["state"], "ready")
            self.assertEqual(export["verify"]["status"], "passed")
            self.assertEqual(len(export["manifest"]["assets"]), 1)
        finally:
            project.close()

    def test_batch_agent_requires_pack_project(self):
        single = helpers.make_project(self.temp.name + "-single")
        try:
            with self.assertRaises(Exception):
                single.agent_loop.create_pack_run({
                    "goal": "x", "consent": True,
                    "provider": "openai", "model": "m",
                })
        finally:
            single.close()


if __name__ == "__main__":
    unittest.main()
