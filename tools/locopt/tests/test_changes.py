"""Change log and simplification summary tests."""

from __future__ import annotations

import unittest

from helpers import (fixture_graph, fixture_report, fixture_summary,
                     selected_candidate)

from locopt import changes as changes_mod
from locopt import metrics as metrics_mod


class SummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = fixture_graph()
        cls.report = fixture_report(cls.graph)
        cls.candidate = selected_candidate(cls.graph, cls.report["budget"])

    def test_summary_totals(self):
        summary = fixture_summary(self.graph, self.candidate, self.report)
        s = summary["summary"]
        self.assertEqual(s["cuts_total"], 37)
        self.assertEqual(s["operations_total"], 5)
        self.assertEqual(s["protected_refs_touched"], 0)
        self.assertEqual(summary["reconciliation"]["status"], "passed")
        self.assertEqual(s["before"]["triangles"],
                         self.candidate["before"]["triangles"])
        self.assertEqual(s["after"]["triangles"],
                         self.candidate["after"]["triangles"])

    def test_deterministic_comments_without_ai(self):
        summary = fixture_summary(self.graph, self.candidate, self.report)
        self.assertTrue(all(cut["comment"]["source"] == "deterministic"
                            for cut in summary["cuts"]))
        self.assertEqual(summary["ai_commentary"]["comments_deterministic"],
                         37)

    def test_ai_comments_attached(self):
        comments = []
        for index, cut in enumerate(self.candidate["cuts"]):
            after = cut.get("after") or {}
            numbers = {}
            for key in ("triangles", "texture_vram", "draw_calls", "lights",
                        "actors"):
                if key in after:
                    numbers[key] = after[key]
                    break
            comments.append({
                "cut_id": cut["cut_id"],
                "text": f"comment {index}",
                "confidence": 0.8,
                "numbers": numbers,
                "provider": {"name": "test", "model": "mock"},
                "prompt_hash": "a" * 64,
                "response_hash": "b" * 64,
            })
        summary = changes_mod.build_summary(
            self.graph, self.candidate, self.report, comments=comments,
            ai_commentary={"summary": "narrative",
                           "provider": {"name": "test", "model": "mock"}})
        self.assertEqual(summary["ai_commentary"]["comments_total"], 37)
        self.assertEqual(summary["ai_commentary"]["comments_deterministic"], 0)
        self.assertTrue(all(cut["comment"]["source"] == "ai"
                            for cut in summary["cuts"]))

    def test_inconsistent_comment_flagged(self):
        cut = self.candidate["cuts"][0]
        after = cut["after"]
        key = "triangles" if "triangles" in after else next(iter(after))
        comments = [{
            "cut_id": cut["cut_id"],
            "text": "wrong numbers",
            "confidence": 0.9,
            "numbers": {key: int(after[key]) + 1},
            "provider": {"name": "test", "model": "mock"},
        }]
        summary = changes_mod.build_summary(
            self.graph, self.candidate, self.report, comments=comments)
        flagged = [item for item in summary["cuts"]
                   if item["comment"]["status"] == "inconsistent"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(summary["ai_commentary"][
            "comments_flagged_inconsistent"], 1)

    def test_unknown_cut_id_rejected(self):
        comments = [{
            "cut_id": "cut-9999",
            "text": "invented",
            "confidence": 0.5,
            "numbers": {},
            "provider": {"name": "test", "model": "mock"},
        }]
        with self.assertRaises(changes_mod.CommentError):
            changes_mod.build_summary(
                self.graph, self.candidate, self.report, comments=comments)

    def test_empty_comment_text_rejected(self):
        cut = self.candidate["cuts"][0]
        with self.assertRaises(changes_mod.CommentError):
            changes_mod.build_summary(
                self.graph, self.candidate, self.report,
                comments=[{"cut_id": cut["cut_id"], "text": "",
                           "confidence": 0.5}])

    def test_markdown_deterministic(self):
        summary = fixture_summary(self.graph, self.candidate, self.report)
        first = metrics_mod.summary_markdown(summary)
        second = metrics_mod.summary_markdown(summary)
        self.assertEqual(first, second)
        self.assertIn("AI comments are explanatory only", first)
        self.assertIn("cut-0001", first)
        self.assertIn("protected refs touched: 0", first)

    def test_export_payload(self):
        summary = fixture_summary(self.graph, self.candidate, self.report)
        payload = changes_mod.summary_export(summary)
        self.assertEqual(payload["schema_version"], 1)
        self.assertIn("json", payload)
        self.assertIn("# Simplification summary", payload["markdown"])


if __name__ == "__main__":
    unittest.main()
