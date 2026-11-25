"""Location graph tests: synthetic graph, classification, DDS estimate."""

from __future__ import annotations

import struct
import unittest

from helpers import fixture_graph

from locopt.location_graph import (LocationGraph, LocationError,
                                   estimated_texture_vram, read_dds_header,
                                   scan_location)
from locopt.util import form_id


class SyntheticGraphTests(unittest.TestCase):
    def setUp(self):
        self.graph = fixture_graph()

    def test_counts(self):
        stats = self.graph.statistics()
        self.assertEqual(stats["refs"], 147)
        self.assertEqual(stats["cells"], 9)
        self.assertEqual(stats["triangles"], 61154)
        self.assertEqual(stats["draw_calls"], 283)
        self.assertEqual(stats["actors"], 18)
        self.assertEqual(stats["lights"], 2)
        self.assertEqual(stats["doors"], 2)
        self.assertEqual(stats["unique_models"], 19)
        self.assertEqual(stats["texture_vram"], 4281670)
        self.assertEqual(stats["stream_bytes"], 4196672)

    def test_protected_refs(self):
        protected = self.graph.protected_ref_ids()
        self.assertEqual(len(protected), 20)  # 18 actors + 2 doors
        reasons = {ref["ref"]: ref["protected_reasons"]
                   for ref in self.graph.protected_refs()}
        self.assertTrue(all(reasons[ref] for ref in protected))
        self.assertTrue(any("door" in values for values in reasons.values()))
        self.assertTrue(any("actor" in values for values in reasons.values()))

    def test_roundtrip_hash(self):
        value = self.graph.to_dict()
        restored = LocationGraph.from_dict(value)
        self.assertEqual(restored.graph_hash(), self.graph.graph_hash())
        self.assertEqual(restored.statistics()["triangles"],
                         self.graph.statistics()["triangles"])

    def test_ref_lookup(self):
        ref = self.graph.refs[0]
        self.assertEqual(self.graph.ref(ref["ref"])["ref"], ref["ref"])
        self.assertIsNone(self.graph.ref("0xDEADBEEF"))

    def test_form_id_canonical(self):
        self.assertEqual(form_id(0x12), "0x00000012")
        self.assertEqual(form_id("0x12"), "0x00000012")

    def test_missing_esm_is_fatal(self):
        with self.assertRaises(LocationError):
            scan_location("no-such-game", "Goodsprings")


class DdsTests(unittest.TestCase):
    def test_header(self):
        data = bytearray(128)
        data[:4] = b"DDS "
        struct.pack_into("<II", data, 12, 256, 512)
        data[84:88] = b"DXT1"
        header = read_dds_header(bytes(data))
        self.assertEqual(header["height"], 256)
        self.assertEqual(header["width"], 512)
        self.assertEqual(header["fourcc"], "DXT1")

    def test_vram_estimate(self):
        dxt1 = estimated_texture_vram(256, 256, "DXT1")
        dxt5 = estimated_texture_vram(256, 256, "DXT5")
        self.assertLess(dxt1, dxt5)
        self.assertGreater(dxt1, 30000)
        self.assertLess(dxt1, 60000)

    def test_non_dds(self):
        self.assertIsNone(read_dds_header(b"not a dds"))


class ModelFactsTests(unittest.TestCase):
    def test_collision_shape_type_attribute(self):
        import importlib.util
        import os
        import sys
        tools = os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))))
        assets = os.path.join(tools, "assets")
        if assets not in sys.path:
            sys.path.insert(0, assets)
        niflod_helpers = os.path.join(tools, "niflod", "tests", "helpers.py")
        spec = importlib.util.spec_from_file_location(
            "niflod_test_helpers", niflod_helpers)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        from locopt.location_graph import _model_info_from_scene
        info = _model_info_from_scene(module.make_nif(collision=True))
        self.assertIsNone(info.get("error"))
        self.assertGreater(info["collision_shapes"], 0)
        self.assertGreater(info["collision_triangles"], 0)


if __name__ == "__main__":
    unittest.main()
