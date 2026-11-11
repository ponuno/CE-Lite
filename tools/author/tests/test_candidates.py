"""Deterministic candidate generation and hard-gate tests."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from author.candidates import (eligible_candidate, find_candidate,  # noqa: E402
                               generate_candidates)
from author.classify import plan_policy  # noqa: E402
from author.fixtures import generate_fixtures  # noqa: E402


class CandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = os.path.join(cls.temp.name, "fixtures")
        generate_fixtures(cls.root)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_model_candidates_are_bounded_and_ranked(self):
        source = os.path.join(self.root, "static_prop", "crate.nif")
        out = os.path.join(self.temp.name, "crate-candidates")
        result = generate_candidates(
            source, "model", out, plan_policy("clutter"),
            limits={"max_candidates": 2, "max_runtime_s": 60,
                    "max_output_bytes": 2 * 1024 * 1024},
            render=True)
        self.assertEqual(result["status"], "ok")
        self.assertEqual(len(result["candidates"]), 2)
        self.assertTrue(result["eligible"])
        ids = [candidate["candidate_id"] for candidate in result["candidates"]]
        self.assertEqual(len(ids), len(set(ids)))
        ranks = [candidate["rank"] for candidate in result["candidates"]
                 if candidate["status"] == "validated"]
        self.assertEqual(sorted(ranks), list(range(1, len(ranks) + 1)))
        for candidate in result["candidates"]:
            self.assertTrue(candidate["export"]["sha256"])
            if candidate["status"] == "validated":
                self.assertTrue(all(candidate["hard_gates"].values()))
            else:
                self.assertIsNone(candidate["score"])

    def test_candidate_generation_is_deterministic(self):
        source = os.path.join(self.root, "static_prop", "crate.nif")
        first = generate_candidates(
            source, "model", os.path.join(self.temp.name, "det-a"),
            plan_policy("clutter"),
            limits={"max_candidates": 1}, render=False)
        second = generate_candidates(
            source, "model", os.path.join(self.temp.name, "det-b"),
            plan_policy("clutter"),
            limits={"max_candidates": 1}, render=False)
        self.assertEqual(
            [c["candidate_id"] for c in first["candidates"]],
            [c["candidate_id"] for c in second["candidates"]])
        self.assertEqual(
            [c["export"]["sha256"] for c in first["candidates"]],
            [c["export"]["sha256"] for c in second["candidates"]])

    def test_character_policy_is_inspect_only(self):
        source = os.path.join(self.root, "skinned", "character.nif")
        result = generate_candidates(
            source, "model", os.path.join(self.temp.name, "character"),
            plan_policy("character"), render=False)
        self.assertEqual(result["status"], "preserved")
        self.assertEqual(result["candidates"], [])

    def test_texture_candidates_respect_semantic(self):
        source = os.path.join(self.root, "normals", "rock_n.png")
        result = generate_candidates(
            source, "texture", os.path.join(self.temp.name, "texture"),
            plan_policy("static_prop", "texture"),
            limits={"max_candidates": 2}, render=False)
        self.assertEqual(result["semantic"], "normal")
        self.assertTrue(result["eligible"])
        for candidate in result["candidates"]:
            self.assertEqual(candidate["semantic"], "normal")
            self.assertTrue(candidate["export"]["sha256"])

    def test_failed_candidate_is_never_eligible(self):
        failed = {
            "candidate_id": "c00_failed",
            "status": "failed",
            "hard_gates": {"validation_passed": False},
        }
        result = {"candidates": [failed]}
        self.assertIsNotNone(find_candidate(result, "c00_failed"))
        self.assertIsNone(eligible_candidate(result, "c00_failed"))

    def test_failed_gate_blocks_validated_status(self):
        blocked = {
            "candidate_id": "c01",
            "status": "validated",
            "hard_gates": {"validation_passed": True,
                           "output_size_ok": False},
        }
        self.assertIsNone(eligible_candidate({"candidates": [blocked]}, "c01"))


if __name__ == "__main__":
    unittest.main()
