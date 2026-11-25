"""Tests for the CHQ1 manifest writer (tools/assets/character_hq.py)."""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import character_hq


class CharacterHqManifestTests(unittest.TestCase):
    def test_manifest_layout(self):
        rows = [
            (0x00104E84, "republican_02_abcd", 0x11111111, 0x22222222, 512, 1),
            (0x00104F05, "republican_02_ef01", 0x33333333, 0x22222222, 512, 1),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "characters_hq.idx")
            character_hq._write_manifest(path, rows)
            with open(path, "rb") as handle:
                data = handle.read()
        magic, version, count = struct.unpack_from("<4sHH", data, 0)
        self.assertEqual(magic, b"CHQ1")
        self.assertEqual(version, 1)
        self.assertEqual(count, 2)
        self.assertEqual(len(data), 8 + 2 * 48)
        base, key, appearance, outfit, max_texture, flags = (
            struct.unpack_from("<I32sIIHH", data, 8))
        self.assertEqual(base, 0x00104E84)
        self.assertEqual(key.split(b"\0", 1)[0], b"republican_02_abcd")
        self.assertEqual(appearance, 0x11111111)
        self.assertEqual(outfit, 0x22222222)
        self.assertEqual(max_texture, 512)
        self.assertEqual(flags, 1)

    def test_long_key_is_truncated_not_corrupted(self):
        key = "k" * 80
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "characters_hq.idx")
            character_hq._write_manifest(
                path, [(1, key, 0, 0, 512, 0)])
            with open(path, "rb") as handle:
                data = handle.read()
        _base, raw = struct.unpack_from("<I32s", data, 8)
        self.assertEqual(len(raw), 32)
        self.assertTrue(raw.endswith(b"\0"))
        self.assertEqual(raw.split(b"\0", 1)[0], b"k" * 31)


if __name__ == "__main__":
    unittest.main()
