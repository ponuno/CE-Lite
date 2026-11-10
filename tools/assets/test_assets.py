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


def make_rgba_dds(width: int, height: int, pixels: bytes) -> bytes:
    """Uncompressed A8R8G8B8 with the usual BGRA byte order in memory."""
    header = bytearray(124)
    struct.pack_into("<I", header, 0, 124)
    struct.pack_into("<I", header, 4, 0x1007)
    struct.pack_into("<I", header, 8, height)
    struct.pack_into("<I", header, 12, width)
    struct.pack_into("<I", header, 16, width * 4)
    struct.pack_into("<I", header, 20, 1)
    struct.pack_into("<I", header, 24, 1)
    struct.pack_into("<I", header, 72, 32)
    struct.pack_into("<I", header, 76, dds.DDPF_RGB | dds.DDPF_ALPHAPIXELS)
    struct.pack_into("<I", header, 84, 32)
    struct.pack_into("<IIII", header, 88,
                     0x00FF0000, 0x0000FF00, 0x000000FF, 0xFF000000)
    struct.pack_into("<I", header, 104, 0x1000)
    return b"DDS " + bytes(header) + pixels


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

    def test_dxt3_alpha_is_preserved(self):
        # First four pixels alpha 0, the rest alpha 15 (opaque).  The colour
        # block used to overwrite the decoded alpha with 255, making every
        # DXT3/DXT5 cut-out (tree billboards, signs) a solid rectangle.
        alpha = bytes((0x00, 0x00, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF))
        color = struct.pack("<HHI", 0xFFFF, 0x0000, 0)
        img = dds.decode_bytes(make_dds(4, 4, b"DXT3", alpha + color))
        for i in range(0, 4):
            self.assertEqual(img.rgba[i * 4 + 3], 0)
        for i in range(4, 16):
            self.assertEqual(img.rgba[i * 4 + 3], 255)

    def test_dxt5_alpha(self):
        alpha = struct.pack("<BB", 255, 0) + b"\x00" * 6
        color = struct.pack("<HHI", 0xFFFF, 0x0000, 0)
        img = dds.decode_bytes(make_dds(4, 4, b"DXT5", alpha + color))
        for i in range(0, len(img.rgba), 4):
            self.assertEqual(tuple(img.rgba[i:i + 4]), (255, 255, 255, 255))

    def test_bc5_normal_reconstructs_z(self):
        block = struct.pack("<BB", 128, 128) + b"\x00" * 6
        img = dds.decode_bytes(make_dds(4, 4, b"ATI2", block * 2))
        for i in range(0, len(img.rgba), 4):
            self.assertEqual(tuple(img.rgba[i:i + 2]), (128, 128))
            self.assertGreaterEqual(img.rgba[i + 2], 254)
            self.assertEqual(img.rgba[i + 3], 255)

    def test_bc4_is_grayscale(self):
        block = struct.pack("<BB", 200, 100) + b"\x00" * 6
        img = dds.decode_bytes(make_dds(4, 4, b"ATI1", block))
        for i in range(0, len(img.rgba), 4):
            self.assertEqual(img.rgba[i], 200)
            self.assertEqual(img.rgba[i + 1], 200)
            self.assertEqual(img.rgba[i + 2], 200)

    def test_cubemap_rejected(self):
        data = bytearray(make_dds(4, 4, b"DXT1", b"\x00" * 8))
        struct.pack_into("<I", data, 4 + 108, 0x200)
        with self.assertRaises(dds.DdsError):
            dds.decode_bytes(bytes(data))

    def test_uncompressed_bgra(self):
        # Two pixels: (B=30,G=20,R=10,A=40) and (B=3,G=2,R=1,A=4).
        img = dds.decode_bytes(make_rgba_dds(
            2, 1, bytes((30, 20, 10, 40, 3, 2, 1, 4))))
        self.assertEqual(img.src_format, "RGB32")
        self.assertEqual(tuple(img.rgba[0:4]), (10, 20, 30, 40))
        self.assertEqual(tuple(img.rgba[4:8]), (1, 2, 3, 4))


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
        self.assertEqual(data["version"], 2)
        self.assertEqual(data["bounds_min"], lo)
        self.assertEqual(data["bounds_max"], hi)
        self.assertEqual(len(data["meshes"]), 1)
        mesh = data["meshes"][0]
        self.assertEqual(mesh.texture, "textures/test/x.t3x")
        self.assertEqual(mesh.color[3], 1.0)
        self.assertEqual(len(mesh.tangents), 3)
        self.assertAlmostEqual(mesh.tangents[0][0], 1.0)

    def test_writer_flips_v_by_default(self):
        mesh = self._mesh()
        mesh.uvs = [(0.0, 0.25), (1.0, 0.25), (0.0, 0.75)]
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [mesh])
            flipped = f3m.read_f3m(path)["meshes"][0]
            f3m.write_f3m(path, [mesh], flip_v=False)
            raw = f3m.read_f3m(path)["meshes"][0]
        self.assertAlmostEqual(flipped.uvs[0][1], 0.75)
        self.assertAlmostEqual(flipped.uvs[2][1], 0.25)
        self.assertAlmostEqual(raw.uvs[0][1], 0.25)
        self.assertAlmostEqual(raw.uvs[2][1], 0.75)

    def test_alpha_is_stored_in_color_alpha(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [self._mesh(alpha=0.5)])
            data = f3m.read_f3m(path)
        self.assertAlmostEqual(data["meshes"][0].color[3], 0.5)

    def test_material_flags_and_normal_map(self):
        mesh = self._mesh()
        mesh.normal_texture = "textures/test/x_n.t3x"
        mesh.alpha_test = True
        mesh.alpha_threshold = 160
        mesh.alpha_func = 6
        mesh.blend_src = 6
        mesh.blend_dst = 0
        mesh.two_sided = True
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [mesh])
            data = f3m.read_f3m(path)
        out = data["meshes"][0]
        self.assertEqual(out.normal_texture, "textures/test/x_n.t3x")
        self.assertTrue(out.alpha_test)
        self.assertEqual(out.alpha_threshold, 160)
        self.assertEqual(out.alpha_func, 6)
        self.assertEqual((out.blend_src, out.blend_dst), (6, 0))
        self.assertTrue(out.two_sided)
        self.assertFalse(out.unlit)

    def test_detail_flag_roundtrip(self):
        mesh = self._mesh()
        mesh.detail = True
        mesh.normal_texture = "textures/landscape/dirt.t3x"
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [mesh])
            out = f3m.read_f3m(path)["meshes"][0]
        self.assertTrue(out.detail)
        self.assertEqual(out.normal_texture, "textures/landscape/dirt.t3x")

    def test_water_flag_roundtrip(self):
        mesh = self._mesh(alpha=0.5)
        mesh.water = True
        mesh.two_sided = True
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [mesh])
            data = f3m.read_f3m(path)
        out = data["meshes"][0]
        self.assertTrue(out.water)
        self.assertTrue(out.two_sided)
        self.assertAlmostEqual(out.color[3], 0.5)

    def test_tangent_follows_u_direction(self):
        mesh = self._mesh()
        mesh.vertices = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0),
                         (1.0, 1.0, 0.0), (0.0, 1.0, 0.0)]
        mesh.uvs = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
        mesh.normals = [(0.0, 0.0, 1.0)] * 4
        mesh.indices = [0, 1, 2, 0, 2, 3]
        for flip in (False, True):
            tangents = f3m.compute_tangents(
                mesh.vertices, mesh.normals, mesh.uvs, mesh.indices,
                flip_v=flip)
            for tangent in tangents:
                self.assertAlmostEqual(tangent[0], 1.0)
                self.assertAlmostEqual(tangent[1], 0.0)
                self.assertAlmostEqual(tangent[2], 0.0)

    def test_reads_legacy_version_1(self):
        vertices = [(0.0, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)]
        body = f3m.LEGACY_MESH_HEADER.pack(3, 3, 1.0, 1.0, 1.0, 1.0, 0)
        for p in vertices:
            body += struct.pack(f3m.LEGACY_VERTEX_FORMAT,
                                p[0], p[1], p[2], 0.0, 0.0, 0.0, 0.0, 1.0)
        body += struct.pack("<3H", 0, 1, 2)
        header = f3m.SCENE_HEADER.pack(
            f3m.MAGIC, 1, 1, 0.0, 0.0, 0.0, 1.0, 1.0, 1.0)
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "old.f3m")
            with open(path, "wb") as f:
                f.write(header + body)
            data = f3m.read_f3m(path)
        self.assertEqual(data["version"], 1)
        self.assertEqual(len(data["meshes"][0].vertices), 3)
        self.assertEqual(data["meshes"][0].tangents, [])
        self.assertFalse(data["meshes"][0].alpha_test)


if __name__ == "__main__":
    unittest.main()
