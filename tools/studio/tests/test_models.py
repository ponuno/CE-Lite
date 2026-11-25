"""Unit tests for status separation and capability boundaries."""

from __future__ import annotations

import os
import sys
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from studio.capabilities import capabilities  # noqa: E402
from studio.errors import ValidationError  # noqa: E402
from studio.models import (check_summary, review_satisfied, validate_policy,  # noqa: E402
                           validate_target)


class StatusTests(unittest.TestCase):
    def test_missing_validation_is_not_checked(self):
        self.assertEqual(check_summary({}), "not_checked")
        self.assertEqual(check_summary({"status": "failed"}), "failed")
        self.assertEqual(check_summary({"status": "passed"}), "passed")

    def test_safe_policy_requires_review(self):
        policy = validate_policy({"name": "safe"})
        self.assertTrue(policy["require_review"])
        self.assertFalse(policy["auto_approve"])
        candidate = {"review": {"status": "pending"}}
        self.assertFalse(review_satisfied(candidate, policy))
        candidate["review"]["status"] = "approved"
        self.assertTrue(review_satisfied(candidate, policy))

    def test_auto_safe_is_an_explicit_policy(self):
        policy = validate_policy({"name": "auto-safe"})
        self.assertTrue(policy["auto_approve"])
        self.assertFalse(policy["require_review"])
        candidate = {
            "review": {"status": "pending"},
            "status": "ready",
            "evidence": "built",
            "operations": [{"type": "simplify"}],
            "risks": [],
            "validation": {"status": "passed", "acceptance_level": "full",
                           "not_checked": []},
        }
        self.assertTrue(review_satisfied(candidate, policy))
        candidate["validation"]["not_checked"] = ["silhouette_error"]
        self.assertFalse(review_satisfied(candidate, policy))
        candidate["validation"]["not_checked"] = []
        candidate["operations"] = [{"type": "simplify"},
                                   {"type": "remove_hidden_geometry"}]
        self.assertFalse(review_satisfied(candidate, policy))

    def test_safe_policy_cannot_be_overridden_by_caller_flags(self):
        policy = validate_policy({"name": "safe", "auto_approve": True,
                                  "require_review": False})
        self.assertFalse(policy["auto_approve"])
        self.assertTrue(policy["require_review"])

    def test_auto_safe_rejects_risks_and_below_policy(self):
        policy = validate_policy({"name": "auto-safe"})
        candidate = {
            "review": {"status": "pending"},
            "status": "ready",
            "evidence": "built",
            "operations": [{"type": "simplify"}],
            "risks": [],
            "validation": {"status": "passed", "acceptance_level": "full",
                           "not_checked": []},
        }
        self.assertTrue(review_satisfied(candidate, policy))
        candidate["risks"] = ["alpha_sensitive"]
        self.assertFalse(review_satisfied(candidate, policy))
        candidate["risks"] = []
        candidate["status"] = "below_policy"
        self.assertFalse(review_satisfied(candidate, policy))

    def test_candidate_limit_is_bounded(self):
        self.assertEqual(validate_policy({"max_candidates": 99})[
            "max_candidates"], 4)

    def test_unknown_target_and_policy_are_rejected(self):
        with self.assertRaises(ValidationError):
            validate_target("nes")
        with self.assertRaises(ValidationError):
            validate_policy({"name": "reckless"})

    def test_capabilities_do_not_claim_m3(self):
        caps = capabilities()
        kinds = {item["id"]: item for item in caps["kinds"]}
        self.assertTrue(kinds["single_asset"]["supported"])
        self.assertTrue(kinds["asset_pack"]["supported"])
        self.assertFalse(kinds["location"]["supported"])
        self.assertEqual(caps["checks"]["hardware_fps"], "not measured")
        self.assertEqual(caps["checks"]["gameplay"], "not checked")
        self.assertFalse(caps["privacy"]["telemetry"])

    def test_ui_is_english_by_default(self):
        import os
        import re
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for relative in ("ui/index.html", "ui/static/app.js"):
            with open(os.path.join(root, relative), "r", encoding="utf-8") as handle:
                text = handle.read()
            self.assertIsNone(re.search(r"[А-Яа-яЁё]", text),
                              f"Cyrillic text remained in {relative}")

    def test_ai_contract_is_bounded_agent_not_auto_approval(self):
        caps = capabilities()
        providers = {item["id"]: item for item in caps["providers"]}
        self.assertTrue(providers["openai"]["supported"])
        self.assertTrue(providers["openai"]["vision"])
        self.assertTrue(providers["none"]["supported"])
        self.assertFalse(providers["none"]["vision"])
        self.assertFalse(providers["google_gemini"]["supported"])
        self.assertFalse(caps["ai"]["auto_approval"])
        self.assertFalse(caps["ai"]["export_by_ai"])
        self.assertTrue(caps["ai"]["vision"])
        self.assertIn("image consent", caps["ai"]["vision_policy"])
        self.assertIn("build_candidate", caps["ai"]["tools"])
        self.assertEqual(caps["scope"]["agent"], "one static asset")


if __name__ == "__main__":
    unittest.main()
