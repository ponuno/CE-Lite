"""Synthetic fixture corpus acceptance suite."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_TOOLS = os.path.dirname(os.path.dirname(_HERE))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from author.fixtures import generate_fixtures, run_fixture_suite  # noqa: E402


class FixtureSuiteTests(unittest.TestCase):
    def test_full_fixture_corpus_passes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = os.path.join(temp, "fixtures")
            manifest = generate_fixtures(root)
            self.assertIn("static_prop/crate.nif", manifest["assets"])
            self.assertTrue(os.path.isfile(
                os.path.join(root, "fixtures.json")))
            report = run_fixture_suite(root, os.path.join(temp, "work"))
            failed = [check for check in report["checks"]
                      if not check["ok"]]
            self.assertEqual(report["status"], "passed",
                             "\n".join(f"{check['name']}: {check['detail']}"
                                       for check in failed))
            names = {check["name"] for check in report["checks"]}
            self.assertIn("wrong-hash recipe is rejected", names)
            self.assertIn("failed candidate never becomes eligible", names)
            self.assertIn("duplicate assets share an output hash", names)
            self.assertIn("MO2 priority conflict resolves to ModB", names)
            self.assertIn("exported pack validates", names)


if __name__ == "__main__":
    unittest.main()
