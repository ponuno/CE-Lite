#!/usr/bin/env python3
"""Tests for the .t3x texture packer."""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import pack_textures as pt  # noqa: E402


def _make_world(root: Path, files: dict[str, bytes]) -> Path:
    for rel, data in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return root


class PackTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_round_trip_offsets_point_at_the_blobs(self):
        _make_world(self.root, {
            "textures/a.t3x": b"AAAA",
            "textures/sub/b.t3x": b"BBBBBBBB",
        })
        count, total = pt.build(
            self.root, self.root / "textures.pak", self.root / "textures.idx"
        )
        self.assertEqual(count, 2)

        blob = (self.root / "textures.pak").read_bytes()
        self.assertEqual(len(blob), total)
        self.assertEqual(blob[:4], pt.MAGIC)
        (stored,) = struct.unpack_from("<I", blob, 4)
        self.assertEqual(stored, 2)

        pos = 8
        found = {}
        for _ in range(stored):
            offset, size, path_len = struct.unpack_from("<IIH", blob, pos)
            pos += 10
            rel = blob[pos:pos + path_len].decode("utf-8")
            pos += path_len
            found[rel] = blob[offset:offset + size]
        self.assertEqual(found["textures/a.t3x"], b"AAAA")
        self.assertEqual(found["textures/sub/b.t3x"], b"BBBBBBBB")

    def test_paths_use_forward_slashes(self):
        _make_world(self.root, {"textures/x/y/z.t3x": b"z"})
        pt.build(self.root, self.root / "textures.pak",
                 self.root / "textures.idx")
        blob = (self.root / "textures.pak").read_bytes()
        self.assertIn(b"textures/x/y/z.t3x", blob)
        self.assertNotIn(b"textures\\x", blob)

    def test_blobs_are_aligned(self):
        _make_world(self.root, {
            "textures/odd.t3x": b"12345",
            "textures/next.t3x": b"6789",
        })
        pt.build(self.root, self.root / "textures.pak",
                 self.root / "textures.idx")
        blob = (self.root / "textures.pak").read_bytes()
        (count,) = struct.unpack_from("<I", blob, 4)
        pos = 8
        for _ in range(count):
            offset, _size, path_len = struct.unpack_from("<IIH", blob, pos)
            self.assertEqual(offset % pt.ALIGN, 0)
            pos += 10 + path_len

    def test_check_accepts_a_fresh_pack(self):
        _make_world(self.root, {"textures/a.t3x": b"AAAA"})
        pt.build(self.root, self.root / "textures.pak",
                 self.root / "textures.idx")
        self.assertEqual(pt.check(self.root), 0)

    def test_check_rejects_a_missing_pack(self):
        _make_world(self.root, {"textures/a.t3x": b"AAAA"})
        self.assertEqual(pt.check(self.root), 1)

    def test_empty_texture_tree_is_an_error(self):
        (self.root / "textures").mkdir()
        with self.assertRaises(SystemExit):
            pt.build(self.root, self.root / "textures.pak",
                     self.root / "textures.idx")


if __name__ == "__main__":
    unittest.main()
