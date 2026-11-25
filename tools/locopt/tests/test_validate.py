"""Validation and reconciliation tests."""

from __future__ import annotations

import unittest

from helpers import (fixture_budget, fixture_graph, fixture_report,
                     fixture_summary, selected_candidate)

from locopt import candidates as candidates_mod
from locopt import validate as validate_mod


class ValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.report = fixture_report(cls.graph)
        cls.candidate = selected_candidate(cls.graph, cls.report["budget"])
        cls.summary = fixture_summary(cls.graph, cls.candidate, cls.report)

    def test_fixture_candidate_needs_built_payload(self):
        result = validate_mod.validate_candidate(
            self.graph, self.report, self.candidate, summary=self.summary)
        self.assertEqual(result["status"], "needs_review", result["failed"])
        self.assertIn("protected_refs_touched", result["passed"])
        self.assertIn("doors_present", result["passed"])
        self.assertIn("summary_reconcile", result["passed"])
        self.assertIn("collision_payload", result["not_checked"])
        self.assertFalse(result["accepted_for_apply"])

    def test_built_payload_can_accept(self):
        built = {
            "collision_triangles":
                self.candidate["after"]["collision_triangles"],
        }
        result = validate_mod.validate_candidate(
            self.graph, self.report, self.candidate, summary=self.summary,
            built=built)
        self.assertEqual(result["status"], "passed", result["failed"])
        self.assertTrue(result["accepted_for_apply"])
        self.assertEqual(result["evidence_level"], "built")

    def test_protected_cut_is_detected_even_with_empty_declared_list(self):
        candidate = dict(self.candidate)
        protected = self.graph.protected_ref_ids()[0]
        candidate["protected_refs_touched"] = []
        candidate["cuts"] = list(candidate["cuts"]) + [{
            "cut_id": "cut-test-protected",
            "operation": "cap_refs",
            "scope": {"ref": protected},
            "before": {"refs": 1},
            "after": {"refs": 0},
            "delta": {"refs": -1},
            "reason": "test",
            "evidence": ["test"],
        }]
        result = validate_mod.validate_candidate(
            self.graph, self.report, candidate, summary=None)
        self.assertEqual(result["status"], "failed")
        self.assertIn("protected_refs_touched", result["failed"])
        self.assertIn("derived", " ".join(
            check["detail"] for check in result["checks"]
            if check["id"] == "protected_refs_touched"))

    def test_removing_a_door_fails(self):
        candidate = dict(self.candidate)
        door = next(ref for ref in self.graph.refs
                    if ref.get("kind") == "door")
        candidate["cuts"] = list(candidate["cuts"]) + [{
            "cut_id": "cut-test-door",
            "operation": "cap_refs",
            "scope": {"cell": door.get("cell"), "ref": door["ref"]},
            "before": {"refs": 1, "triangles": 40, "draw_calls": 2},
            "after": {"refs": 0, "triangles": 0, "draw_calls": 0},
            "delta": {"refs": -1, "triangles": -40, "draw_calls": -2},
            "reason": "test",
            "evidence": ["test"],
        }]
        result = validate_mod.validate_candidate(
            self.graph, self.report, candidate, summary=None)
        self.assertEqual(result["status"], "failed")
        self.assertIn("doors_present", result["failed"])

    def test_touching_protected_ref_fails(self):
        candidate = dict(self.candidate)
        protected = self.graph.protected_ref_ids()[0]
        candidate["protected_refs_touched"] = [protected]
        result = validate_mod.validate_candidate(
            self.graph, self.report, candidate, summary=None)
        self.assertEqual(result["status"], "failed")
        self.assertIn("protected_refs_touched", result["failed"])

    def test_over_budget_needs_review(self):
        spec = {"id": "c001", "name": "conservative", "max_refs": 0,
                "decimate": 0.90, "mesh_bin": 0, "hlod": 0.0,
                "texture": 512, "drop_small": 0, "keep_lights": 0}
        candidate = candidates_mod.apply_plan(
            self.graph, spec, budget=self.report["budget"])
        result = validate_mod.validate_candidate(
            self.graph, self.report, candidate, summary=None)
        self.assertEqual(result["status"], "needs_review")
        self.assertIn("budget", result["failed"])
        hard = validate_mod.validate_candidate(
            self.graph, self.report, candidate, summary=None,
            budget_is_hard=True)
        self.assertEqual(hard["status"], "failed")

    def test_tampered_summary_fails(self):
        summary = fixture_summary(self.graph, self.candidate, self.report)
        tampered = dict(summary)
        tampered["cuts"] = list(summary["cuts"])[:-1]
        result = validate_mod.validate_candidate(
            self.graph, self.report, self.candidate, summary=tampered)
        self.assertEqual(result["status"], "failed")
        self.assertIn("summary_reconcile", result["failed"])

    def test_recipe_source_hash_mismatch_fails(self):
        recipe = {
            "kind": "location",
            "schema_version": 1,
            "tool_version": "1",
            "location": self.graph.location,
            "source_sha256": {"esm": "a" * 64},
            "budget": self.report["budget"],
            "protected_refs": self.graph.protected_ref_ids(),
            "operations": [],
            "result": {"triangles": 0, "draw_calls": 0,
                       "texture_vram": 0, "validation": "pending",
                       "output_sha256": "b" * 64},
        }
        result = validate_mod.validate_candidate(
            self.graph, self.report, self.candidate, recipe=recipe,
            summary=self.summary)
        self.assertEqual(result["status"], "failed")
        self.assertIn("recipe_source_hash", result["failed"])

    def test_summary_only_reconciliation(self):
        metrics = {"before": self.candidate["before"],
                   "after": self.candidate["after"]}
        result = validate_mod.validate_summary_only(self.summary, metrics)
        self.assertEqual(result["status"], "passed", result)


if __name__ == "__main__":
    unittest.main()
