"""Candidate generation, cut audit and determinism tests."""

from __future__ import annotations

import os
import unittest

from helpers import fixture_budget, fixture_graph, remove_dir, temp_dir

from locopt import candidates as candidates_mod
from locopt.location_graph import estimated_texture_vram


class CandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = temp_dir()
        cls.graph = fixture_graph()
        cls.budget = fixture_budget()
        cls.result = candidates_mod.generate_candidates(
            cls.graph, budget=cls.budget,
            grid=candidates_mod.CANDIDATE_GRID)  # default grid, 5 candidates
        cls.fixture_result = candidates_mod.generate_candidates(
            cls.graph, budget=cls.budget)
        cls.fixture_candidate = candidates_mod.apply_plan(
            cls.graph, next(item for item in candidates_mod.CANDIDATE_GRID
                            if item["id"] == "c002"), budget=cls.budget)

    @classmethod
    def tearDownClass(cls):
        remove_dir(cls.out)

    def test_five_candidates(self):
        self.assertEqual(len(self.result["candidates"]), 5)
        ids = [item["candidate_id"] for item in self.result["candidates"]]
        self.assertEqual(ids, sorted(ids))

    def test_fixture_cut_count_and_operations(self):
        candidate = candidates_mod.apply_plan(
            self.graph, {
                "id": "c002", "name": "balanced", "max_refs": 119,
                "decimate": 0.70, "mesh_bin": 1024, "hlod": 0.0,
                "texture": 256, "drop_small": 0, "keep_lights": 0,
            }, budget=self.budget)
        self.assertEqual(candidate["cuts_total"], 37)
        self.assertEqual(candidate["by_operation"], {
            "cap_refs": 8,
            "decimate_props": 12,
            "disable_lights": 2,
            "merge_batches": 6,
            "texture_lod": 9,
        })

    def test_cuts_are_auditable(self):
        candidate = self._fixture_candidate()
        self.assertEqual(candidate["reconcile"], {})
        for cut in candidate["cuts"]:
            self.assertTrue(cut["cut_id"].startswith("cut-"))
            self.assertIn("operation", cut)
            self.assertIsInstance(cut["scope"], dict)
            self.assertIsInstance(cut["before"], dict)
            self.assertIsInstance(cut["after"], dict)
            self.assertTrue(cut["reason"])
            self.assertTrue(cut["evidence"])

    def test_cut_ids_stable(self):
        first = self._fixture_candidate()
        second = self._fixture_candidate()
        self.assertEqual([cut["cut_id"] for cut in first["cuts"]],
                         [cut["cut_id"] for cut in second["cuts"]])
        self.assertEqual([cut["scope"] for cut in first["cuts"]],
                         [cut["scope"] for cut in second["cuts"]])

    def test_protected_refs_not_cut(self):
        candidate = self._fixture_candidate()
        protected = set(self.graph.protected_ref_ids())
        for cut in candidate["cuts"]:
            ref = cut["scope"].get("ref")
            if ref:
                self.assertNotIn(ref, protected)
        self.assertEqual(candidate["protected_refs_touched"], [])

    def test_totals_reconcile(self):
        candidate = self._fixture_candidate()
        self.assertEqual(candidate["hard_gates"]["totals_reconcile"], True)
        self.assertEqual(candidate["reconcile"], {})
        self.assertEqual(candidate["negative_totals"], [])

    def test_artifacts_written(self):
        out = temp_dir()
        try:
            candidates_mod.generate_candidates(
                self.graph, budget=self.budget, out_dir=out)
            for candidate_id in ("c001", "c002", "c003", "c004", "c005"):
                folder = os.path.join(out, candidate_id)
                for name in ("recipe.json", "plan.json", "metrics.json",
                             "change_log.json"):
                    self.assertTrue(os.path.isfile(
                        os.path.join(folder, name)), name)
            self.assertTrue(os.path.isfile(os.path.join(out, "candidates.json")))
        finally:
            remove_dir(out)

    def test_source_graph_unchanged(self):
        before = self.graph.graph_hash()
        self._fixture_candidate()
        self.assertEqual(before, self.graph.graph_hash())

    def test_texture_cut_count_matches_textures(self):
        candidate = self._fixture_candidate()
        texture_cuts = [cut for cut in candidate["cuts"]
                        if cut["operation"] == "texture_lod"]
        self.assertEqual(len(texture_cuts), 9)
        for cut in texture_cuts:
            self.assertGreater(cut["before"]["texture_vram"],
                               cut["after"]["texture_vram"])
            self.assertLessEqual(cut["details"]["new_width"], 256)
            self.assertLessEqual(cut["details"]["new_height"], 256)

    def test_impostor_operation(self):
        from locopt.location_graph import build_synthetic_graph
        graph = build_synthetic_graph({
            "location": "Grove",
            "kind": "cell",
            "cells": [{
                "edid": "Grove", "gx": -1, "gy": 0, "refs": [
                    {"ref": "0x00001001", "base": "0x00002001",
                     "signature": "STAT", "edid": "TreeA",
                     "model": "meshes/treea.nif"},
                    {"ref": "0x00001002", "base": "0x00002002",
                     "signature": "STAT", "edid": "TreeB",
                     "model": "meshes/treeb.nif"},
                ]}],
            "models": {
                "meshes/treea.nif": {"triangles": 1000, "vertices": 600,
                                     "materials": 1},
                "meshes/treeb.nif": {"triangles": 1200, "vertices": 700,
                                     "materials": 1},
            },
        })
        budget = {"target_fps": 20, "frame_ms": 50.0, "triangles": 150000,
                  "draw_calls": 250, "texture_vram": 4194304,
                  "stream_bytes": 4000000, "actors": 12, "lights": 0}
        result = candidates_mod.apply_plan(
            graph, {"id": "c900", "name": "impostor", "impostor": 0.2},
            budget=budget)
        self.assertEqual(result["cuts_total"], 1)
        self.assertEqual(result["by_operation"], {"impostor": 1})
        self.assertEqual(result["after"]["triangles"], 4)
        self.assertEqual(result["reconcile"], {})

    def test_cap_refs_never_removes_non_disposable_statics(self):
        from locopt.location_graph import build_synthetic_graph
        graph = build_synthetic_graph({
            "location": "Street",
            "kind": "cell",
            "cells": [{
                "edid": "Street", "gx": 0, "gy": 0, "refs": [
                    {"ref": "0x00001001", "base": "0x00002001",
                     "signature": "STAT", "edid": "WallSection",
                     "model": "meshes/wall.nif"},
                    {"ref": "0x00001002", "base": "0x00002002",
                     "signature": "STAT", "edid": "PowerPylon",
                     "model": "meshes/pylon.nif"},
                    {"ref": "0x00001003", "base": "0x00002003",
                     "signature": "STAT", "edid": "ClutterCrate",
                     "model": "meshes/crate.nif"},
                ]}],
            "models": {
                "meshes/wall.nif": {"triangles": 500, "vertices": 300},
                "meshes/pylon.nif": {"triangles": 400, "vertices": 250},
                "meshes/crate.nif": {"triangles": 100, "vertices": 80},
            },
        })
        budget = {"target_fps": 20, "frame_ms": 50.0, "triangles": 150000,
                  "draw_calls": 250, "texture_vram": 4194304,
                  "stream_bytes": 4000000, "actors": 12, "lights": 0}
        result = candidates_mod.apply_plan(
            graph, {"id": "c901", "name": "cap", "max_refs": 1},
            budget=budget)
        removed = {cut["scope"]["ref"] for cut in result["cuts"]}
        self.assertEqual(len(removed), 1)
        self.assertNotIn("0x00001001", removed)
        self.assertNotIn("0x00001002", removed)
        self.assertIn("0x00001003", removed)

    def test_candidate_metrics_are_labelled_predicted(self):
        candidate = self._fixture_candidate()
        self.assertEqual(candidate["evidence"]["stage"], "predicted")
        self.assertFalse(candidate["evidence"]["built"])
        self.assertFalse(candidate["evidence"]["metrics_measured"])
        self.assertEqual(candidate["visual_error_kind"], "proxy")

    def _fixture_candidate(self):
        spec = next(item for item in candidates_mod.CANDIDATE_GRID
                    if item["id"] == "c002")
        spec = {
            "id": "c002", "name": "balanced", "max_refs": 119,
            "decimate": 0.70, "mesh_bin": 1024, "hlod": 0.0,
            "texture": 256, "drop_small": 0, "keep_lights": 0,
        }
        return candidates_mod.apply_plan(self.graph, spec, budget=self.budget)


if __name__ == "__main__":
    unittest.main()
