#!/usr/bin/env python3
"""Unit tests for the asset converter (no game files required).

Run with:
    python tools/assets/test_assets.py
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import dds
import f3m
import nif
from convert_textures import resize_rgba, target_size, write_tga


def make_dds(width: int, height: int, fourcc: bytes, payload: bytes) -> bytes:
    header = bytearray(124)
    struct.pack_into("<I", header, 0, 124)            # dwSize
    struct.pack_into("<I", header, 4, 0x81007)        # flags
    struct.pack_into("<I", header, 8, height)
    struct.pack_into("<I", header, 12, width)
    struct.pack_into("<I", header, 16, len(payload))
    struct.pack_into("<I", header, 20, 1)             # depth
    struct.pack_into("<I", header, 24, 1)             # mipmaps
    struct.pack_into("<I", header, 72, 32)            # pixel format size
    struct.pack_into("<I", header, 76, dds.DDPF_FOURCC)
    header[80:84] = fourcc
    struct.pack_into("<I", header, 100, 0x1000)       # caps: texture
    return b"DDS " + bytes(header) + payload


class DdsTests(unittest.TestCase):
    def test_dxt1_opaque(self):
        block = struct.pack("<HHI", 0xF800, 0x001F, 0)  # c0 > c1: red
        img = dds.decode_bytes(make_dds(4, 4, b"DXT1", block))
        self.assertEqual((img.width, img.height), (4, 4))
        for i in range(0, len(img.rgba), 4):
            self.assertEqual(tuple(img.rgba[i:i + 4]), (255, 0, 0, 255))

    def test_dxt1_transparent(self):
        block = struct.pack("<HHI", 0x001F, 0xF800, 0xFFFFFFFF)
        img = dds.decode_bytes(make_dds(4, 4, b"DXT1", block))
        for i in range(0, len(img.rgba), 4):
            self.assertEqual(img.rgba[i + 3], 0)

    def test_dxt5_alpha(self):
        alpha = struct.pack("<BB", 255, 0) + b"\x00" * 6
        color = struct.pack("<HHI", 0xFFFF, 0x0000, 0)
        img = dds.decode_bytes(make_dds(4, 4, b"DXT5", alpha + color))
        for i in range(0, len(img.rgba), 4):
            self.assertEqual(tuple(img.rgba[i:i + 4]), (255, 255, 255, 255))

    def test_cubemap_rejected(self):
        data = bytearray(make_dds(4, 4, b"DXT1", b"\x00" * 8))
        struct.pack_into("<I", data, 4 + 108, 0x200)
        with self.assertRaises(dds.DdsError):
            dds.decode_bytes(bytes(data))


class ResizeTests(unittest.TestCase):
    def test_downscale_averages(self):
        pixels = bytearray([
            0, 0, 0, 255,
            100, 0, 0, 255,
            50, 0, 0, 255,
            150, 0, 0, 255,
        ])
        out = resize_rgba(pixels, 2, 2, 1, 1)
        self.assertEqual(out[0], 75)
        self.assertEqual(out[3], 255)

    def test_target_size_preserves_aspect(self):
        self.assertEqual(target_size(1024, 768, 256), (256, 192))
        self.assertEqual(target_size(128, 64, 512), (128, 64))
        self.assertEqual(target_size(100, 50, 100), (100, 50))


class TgaTests(unittest.TestCase):
    def test_bgra_order(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.tga")
            write_tga(path, bytes((10, 20, 30, 40)), 1, 1)
            with open(path, "rb") as f:
                data = f.read()
        self.assertEqual(len(data), 18 + 4)
        self.assertEqual(data[18:22], bytes((30, 20, 10, 40)))
        self.assertEqual(struct.unpack_from("<HH", data, 12), (1, 1))


class F3mTests(unittest.TestCase):
    def _mesh(self, alpha=1.0):
        mesh = nif.Mesh()
        mesh.name = "test"
        mesh.texture = "textures/test/x.t3x"
        mesh.material_alpha = alpha
        mesh.vertices = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
        mesh.normals = [(0.0, 0.0, 1.0)] * 3
        mesh.uvs = [(0.0, 0.0), (1.0, 0.0), (0.0, 1.0)]
        mesh.indices = [0, 1, 2]
        return mesh

    def test_writer_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            lo, hi = f3m.write_f3m(path, [self._mesh()])
            data = f3m.read_f3m(path)
        self.assertEqual(data["bounds_min"], lo)
        self.assertEqual(data["bounds_max"], hi)
        self.assertEqual(len(data["meshes"]), 1)
        self.assertEqual(data["meshes"][0].texture, "textures/test/x.t3x")
        self.assertEqual(data["meshes"][0].color[3], 1.0)

    def test_alpha_is_stored_in_color_alpha(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [self._mesh(alpha=0.5)])
            data = f3m.read_f3m(path)
        self.assertAlmostEqual(data["meshes"][0].color[3], 0.5)


if __name__ == "__main__":
    unittest.main()
