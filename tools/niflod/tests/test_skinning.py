"""Read-only skinning analysis and safe export guard tests."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
sys.path.insert(0, os.path.join(_TOOLS, "niflod", "tests"))

import helpers  # noqa: E402
from niflod.exporter import ExportError, export_model  # noqa: E402
from niflod.importer import ImportError_, import_nif  # noqa: E402
from niflod.optimizer import SimplifySettings, simplify_model  # noqa: E402
from niflod.skinning import describe_skinning  # noqa: E402
from niflod.validator import validate_exported  # noqa: E402


class SkinningTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.source = helpers.write_nif(
            os.path.join(self.temp.name, "npc.nif"), skinning=True)

    def test_describe_skinning(self):
        report = describe_skinning(self.source)
        self.assertTrue(report["skinned"])
        self.assertEqual(len(report["instances"]), 1)
        self.assertEqual(report["instances"][0]["bones"], 1)
        self.assertEqual(len(report["skin_data"]), 1)
        self.assertEqual(len(report["partitions"]), 1)
        self.assertEqual(report["weights"]["vertices"], 3)
        self.assertEqual(report["weights"]["unweighted"], 0)
        self.assertEqual(report["weights"]["bad_sums"], 0)
        self.assertEqual(report["partition_issues"], [])
        self.assertEqual(report["status"], "validated")

    def test_import_requires_opt_in(self):
        with self.assertRaises(ImportError_):
            import_nif(self.source)
        model = import_nif(self.source, allow_skinned=True)
        self.assertTrue(model.metadata["skinned"])
        self.assertEqual(model.metadata["skinning"]["status"], "validated")

    def test_unchanged_skin_can_export_and_validate(self):
        model = import_nif(self.source, allow_skinned=True)
        out = os.path.join(self.temp.name, "same.nif")
        info = export_model(model, self.source, out)
        self.assertEqual(info["meshes"], 1)
        validation = validate_exported(out, model)
        self.assertEqual(validation["status"], "passed", validation)
        self.assertTrue(validation["health"]["skinned"])

    def test_decimation_is_refused_for_skinned_geometry(self):
        model = import_nif(self.source, allow_skinned=True)
        optimized, _ = simplify_model(
            model, SimplifySettings(target_ratio=0.5))
        with self.assertRaises(ExportError):
            export_model(optimized, self.source,
                         os.path.join(self.temp.name, "bad.nif"))


if __name__ == "__main__":
    unittest.main()
