"""BSA archive cache: one table parse per archive, shared read-only instances."""

from __future__ import annotations

import hashlib
import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
_ASSETS = os.path.join(_TOOLS, "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import bsa as bsa_mod  # noqa: E402
from converter.graph import build_graph  # noqa: E402

import support  # noqa: E402


class BsaCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        bsa_mod.clear_archive_cache()
        self.addCleanup(bsa_mod.clear_archive_cache)

    def _make_archive(self) -> tuple[str, bytes]:
        data = os.path.join(self.root, "Data")
        os.makedirs(data)
        dds = os.path.join(self.root, "fixture.dds")
        support.make_dds(dds, 64, 64)
        with open(dds, "rb") as handle:
            payload = handle.read()
        archive_path = os.path.join(data, "Fixture.bsa")
        support.helpers.write_bsa(archive_path, {
            "textures/a.dds": payload,
            "textures/b.dds": payload,
        })
        return archive_path, payload

    def test_open_cached_shares_one_instance_per_archive(self):
        archive_path, payload = self._make_archive()
        first = bsa_mod.open_cached(archive_path)
        second = bsa_mod.open_cached(archive_path)
        self.assertIs(first, second)
        entry = first.find("textures/a.dds")
        self.assertIsNotNone(entry)
        self.assertEqual(first.read(entry), payload)
        other = first.find("textures/b.dds")
        self.assertIsNotNone(other)
        self.assertIsNot(entry, other)
        self.assertIsNone(first.find("textures/missing.dds"))
        bsa_mod.clear_archive_cache()
        third = bsa_mod.open_cached(archive_path)
        self.assertIsNot(first, third)
        self.assertEqual(third.read(third.find("textures/b.dds")), payload)

    def test_build_graph_parses_each_archive_once(self):
        archive_path, payload = self._make_archive()
        digest = hashlib.sha256(payload).hexdigest()

        def item(name: str) -> dict:
            return {
                "virtual_path": f"textures/{name}.dds",
                "source_type": "bsa",
                "source_mod": "Data",
                "source_path": archive_path,
                "archive": "Fixture.bsa",
                "inner": f"textures/{name}.dds",
                "priority": -1,
                "bytes": len(payload),
                "sha256": digest,
                "kind": "texture",
                "shadowed_by": [],
            }

        resolved = {"files": [item("a"), item("b")]}
        constructions: list[str] = []
        real_bsa = bsa_mod.Bsa

        def counting(path: str) -> bsa_mod.Bsa:
            constructions.append(path)
            return real_bsa(path)

        bsa_mod.Bsa = counting
        self.addCleanup(setattr, bsa_mod, "Bsa", real_bsa)
        graph = build_graph(resolved)
        self.assertEqual(len(constructions), 1)
        self.assertEqual(graph["counts"]["textures"], 2)
        for node in graph["nodes"].values():
            self.assertEqual(node["sha256"], digest)


if __name__ == "__main__":
    unittest.main()
