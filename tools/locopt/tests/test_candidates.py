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
