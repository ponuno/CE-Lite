"""Content cache: a hit must never change the payload container."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

_TOOLS = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)

from converter.cache import ContentCache  # noqa: E402


class ContentCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = self.temp.name
        self.cache = ContentCache(os.path.join(self.root, "cache"))
        self.key = self.cache.key({"asset": "textures/test/wall.dds"})

    def _write(self, name: str, payload: bytes) -> str:
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "wb") as handle:
            handle.write(payload)
        return path

    def test_lookup_refuses_a_different_extension(self):
        payload = b"\x89PNG\r\n\x1a\n" + b"payload"
        source = self._write("output.png", payload)
        self.assertTrue(self.cache.store(self.key, source, {"recipe": {}}))

        destination = os.path.join(self.root, "restore", "texture.dds")
        self.assertIsNone(self.cache.lookup(self.key, destination))
        self.assertFalse(os.path.isfile(destination))
        self.assertEqual(self.cache.hits, 0)

    def test_lookup_restores_the_matching_extension(self):
        payload = b"\x89PNG\r\n\x1a\n" + b"payload"
        source = self._write("output.png", payload)
        self.assertTrue(self.cache.store(self.key, source, {"recipe": {}}))

        destination = os.path.join(self.root, "restore", "texture.png")
        meta = self.cache.lookup(self.key, destination)
        self.assertIsNotNone(meta)
        with open(destination, "rb") as handle:
            self.assertEqual(handle.read(), payload)

    def test_store_replaces_a_stale_container(self):
        png = b"\x89PNG\r\n\x1a\n" + b"png"
        dds = b"DDS " + b"dds"
        self.assertTrue(self.cache.store(
            self.key, self._write("a.png", png), {"recipe": {}}))
        self.assertTrue(self.cache.store(
            self.key, self._write("a.dds", dds), {"recipe": {}}))

        destination = os.path.join(self.root, "restore", "texture.dds")
        self.assertIsNotNone(self.cache.lookup(self.key, destination))
        with open(destination, "rb") as handle:
            self.assertEqual(handle.read(), dds)


if __name__ == "__main__":
    unittest.main()
