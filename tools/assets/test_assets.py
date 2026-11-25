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
import collision_policy
from convert_textures import (dilate_rgb, image_has_alpha, resize_rgba,
                               select_format, target_size, write_tga)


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


class DdsNumpyEquivalenceTests(unittest.TestCase):
    """The numpy fast path must be byte-identical to the pure-Python path."""

    def _decode_both(self, data: bytes):
        fast = dds.decode_bytes(data)
        saved = dds.np
        dds.np = None
        try:
            slow = dds.decode_bytes(data)
        finally:
            dds.np = saved
        return fast, slow

    def test_all_formats_match_reference(self):
        if dds.np is None:
            self.skipTest("numpy unavailable")
        import random
        rng = random.Random(20260511)
        for w, h in ((4, 4), (5, 3), (8, 8), (7, 5), (1, 1)):
            n = ((w + 3) // 4) * ((h + 3) // 4)
            cases = [
                (b"DXT1", n * 8),
                (b"DXT2", n * 16),
                (b"DXT3", n * 16),
                (b"DXT4", n * 16),
                (b"DXT5", n * 16),
                (b"ATI1", n * 8),
                (b"BC4U", n * 8),
                (b"ATI2", n * 16),
                (b"BC5U", n * 16),
            ]
            for fourcc, size in cases:
                payload = bytes(rng.randrange(256) for _ in range(size))
                fast, slow = self._decode_both(make_dds(w, h, fourcc, payload))
                self.assertEqual(bytes(fast.rgba), bytes(slow.rgba),
                                 f"{fourcc} {w}x{h}")
                self.assertEqual(fast.src_format, slow.src_format)
            payload = bytes(rng.randrange(256) for _ in range(w * h * 4))
            fast, slow = self._decode_both(make_rgba_dds(w, h, payload))
            self.assertEqual(bytes(fast.rgba), bytes(slow.rgba), "RGB32")

    def test_trailing_mip_bytes_match(self):
        if dds.np is None:
            self.skipTest("numpy unavailable")
        import random
        rng = random.Random(7)
        for fourcc, size in ((b"DXT1", 8), (b"DXT5", 16), (b"ATI2", 16)):
            n = 4  # 8x8 image -> 4 blocks
            payload = bytes(rng.randrange(256) for _ in range(n * size))
            payload += bytes(rng.randrange(256) for _ in range(1024))
            fast, slow = self._decode_both(make_dds(8, 8, fourcc, payload))
            self.assertEqual(bytes(fast.rgba), bytes(slow.rgba), fourcc)

    def test_dxt1_both_palette_modes_match(self):
        if dds.np is None:
            self.skipTest("numpy unavailable")
        # block 0: c0 > c1 (4-colour), block 1: c0 < c1 (3-colour+transparent)
        b0 = struct.pack("<HHI", 0xF800, 0x001F, 0xAAAAAAAA)
        b1 = struct.pack("<HHI", 0x001F, 0xF800, 0x55555555)
        data = make_dds(8, 4, b"DXT1", b0 + b1)
        fast, slow = self._decode_both(data)
        self.assertEqual(bytes(fast.rgba), bytes(slow.rgba))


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


class TextureGapTests(unittest.TestCase):
    def test_dilate_fills_transparent_rgb_only(self):
        # A bright 1-texel island inside a dark 3x3 atlas gap.  The gap RGB
        # must become the island colour (otherwise mipmaps darken the edge),
        # while alpha stays 0 so the cut-out silhouette does not change.
        pixels = bytearray([5, 6, 7, 0] * 9)
        pixels[4 * 4:4 * 4 + 4] = bytes((200, 100, 50, 255))
        filled = dilate_rgb(pixels, 3, 3)
        self.assertEqual(filled, 8)
        for i in range(9):
            self.assertEqual(tuple(pixels[i * 4:i * 4 + 3]),
                             (200, 100, 50))
        self.assertEqual(pixels[4 * 4 + 3], 255)
        for i in (0, 1, 2, 3, 5, 6, 7, 8):
            self.assertEqual(pixels[i * 4 + 3], 0)

    def test_dilate_noop_for_opaque(self):
        pixels = bytearray([10, 20, 30, 255]) * 4
        self.assertEqual(dilate_rgb(pixels, 2, 2), 0)
        self.assertEqual(tuple(pixels[0:4]), (10, 20, 30, 255))

    def test_dilate_fills_dxt1_black_padding(self):
        # DXT1 atlases have alpha=255 everywhere and mark unused space with
        # pure black.  Without the fill the mip chain averages that black into
        # the islands (distant walls break out in dark specks).
        pixels = bytearray([90, 60, 30, 255] * 16)
        pixels[5 * 4:5 * 4 + 4] = bytes((0, 0, 0, 255))
        self.assertEqual(dilate_rgb(pixels, 4, 4), 0)
        self.assertEqual(dilate_rgb(pixels, 4, 4, fill_black=True), 1)
        self.assertEqual(tuple(pixels[5 * 4:5 * 4 + 3]), (90, 60, 30))

    def test_dilate_skips_mostly_black_texture(self):
        # A genuinely black texture must not be repainted from its few
        # non-black texels (e.g. tyres or dark cloth).
        pixels = bytearray([0, 0, 0, 255] * 16)
        pixels[0:4] = bytes((200, 200, 200, 255))
        self.assertEqual(dilate_rgb(pixels, 4, 4, fill_black=True), 0)

    def test_image_has_alpha(self):
        self.assertFalse(image_has_alpha(bytes((1, 2, 3, 255) * 2)))
        self.assertTrue(image_has_alpha(bytes((1, 2, 3, 255, 1, 2, 3, 254))))

    def test_select_format_uses_etc1_for_opaque(self):
        # tex3ds' auto-etc1 looks at the TGA layout, so a 32-bit fully opaque
        # image would otherwise become ETC1A4 (twice the VRAM).
        self.assertEqual(select_format("auto-etc1", False), "etc1")
        self.assertEqual(select_format("auto-etc1", True), "etc1a4")
        self.assertEqual(select_format("auto-etc1".upper(), False), "etc1")
        self.assertEqual(select_format("rgba", False), "rgba")
        self.assertEqual(select_format("etc1a4", False), "etc1a4")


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


def _acmr(indices, cache_size=32):
    """Average cache miss ratio: vertex-shader invocations per triangle."""
    order = []
    seen = set()
    misses = 0
    for i in range(0, len(indices), 3):
        for v in indices[i:i + 3]:
            if v in seen:
                order.remove(v)
            else:
                misses += 1
            order.insert(0, v)
            seen.add(v)
            if len(order) > cache_size:
                seen.discard(order.pop())
    return misses / max(1, len(indices) // 3)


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
        self.assertEqual(data["version"], f3m.VERSION)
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

    def test_alpha_blend_flag_is_explicit(self):
        # Alpha test alone must stay in the opaque pass even when a Gamebryo
        # material also carries a (mostly opaque) alpha value.
        cutout = self._mesh()          # alpha 1.0 + alpha test: opaque pass
        cutout.alpha_test = True
        blend = self._mesh(alpha=0.99)
        blend.alpha_blend = True
        material_only = self._mesh(alpha=0.5)
        material_only.alpha_blend = False
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [cutout, blend, material_only])
            data = f3m.read_f3m(path)
        flags = [m.flags for m in data["meshes"]]
        self.assertFalse(flags[0] & f3m.FLAG_ALPHA_BLEND)
        self.assertTrue(flags[1] & f3m.FLAG_ALPHA_BLEND)
        self.assertTrue(flags[2] & f3m.FLAG_ALPHA_BLEND)
        self.assertAlmostEqual(data["meshes"][2].color[3], 0.5)

    def test_vertex_cache_order_keeps_triangles(self):
        # A 32x32 grid whose triangles are emitted in an interleaved order
        # (front half / back half), which thrashes a 32-entry vertex cache.
        n = 32
        verts = [(float(x), float(y), 0.0)
                 for y in range(n) for x in range(n)]
        tris = []
        for y in range(n - 1):
            for x in range(n - 1):
                i = y * n + x
                tris.append((i, i + 1, i + n))
                tris.append((i + 1, i + n + 1, i + n))
        indices = []
        # 16-way interleave: consecutive triangles are far apart on the grid.
        for phase in range(16):
            for t in range(phase, len(tris), 16):
                indices.extend(tris[t])
        self.assertGreater(_acmr(indices), 2.0)
        ordered, remap = f3m.optimize_vertex_cache(indices, len(verts))
        self.assertEqual(len(remap), len(set(remap)))
        before = {tuple(sorted(indices[i:i + 3]))
                  for i in range(0, len(indices), 3)}
        after = {tuple(sorted(remap[ordered[i]] for i in range(i0, i0 + 3)))
                 for i0 in range(0, len(ordered), 3)}
        self.assertEqual(before, after)
        self.assertLess(_acmr(ordered), _acmr(indices))

    def test_vertex_cache_drops_unused_vertices(self):
        mesh = self._mesh()
        mesh.vertices.append((5.0, 5.0, 5.0))
        mesh.normals.append((0.0, 0.0, 1.0))
        mesh.uvs.append((0.5, 0.5))
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [mesh], optimize_cache=True)
            out = f3m.read_f3m(path)["meshes"][0]
        self.assertEqual(len(out.vertices), 3)
        self.assertEqual(len(out.uvs), 3)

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

    def test_packed_vertex_layout_is_24_bytes(self):
        self.assertEqual(f3m.PACKED5_VERTEX_SIZE, 24)
        mesh = self._mesh()
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.f3m")
            f3m.write_f3m(path, [mesh])
            with open(path, "rb") as f:
                data = f.read()
            out = f3m.read_f3m(path)["meshes"][0]
        expected = (f3m.SCENE_HEADER.size + f3m.MESH_HEADER5.size +
                    len(mesh.texture.encode()) + 3 * f3m.PACKED5_VERTEX_SIZE +
                    3 * 2)
        self.assertEqual(len(data), expected)
        self.assertAlmostEqual(out.normals[0][2], 1.0)
        self.assertAlmostEqual(out.tangents[0][0], 1.0)
        self.assertAlmostEqual(out.vertices[1][0], 1.0, delta=0.13)
        self.assertAlmostEqual(out.uvs[1][0], 1.0)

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


class HavokCollisionLayerTest(unittest.TestCase):
    """BUGS B-07: the body filter carries the Fallout 3/NV collision layer."""

    def _body(self, data: bytes, size: int | None = None):
        f = nif.NifFile.__new__(nif.NifFile)
        f.data = data
        f.blocks = []
        return f, nif.Block("bhkRigidBody", 0, len(data) if size is None else size)

    def test_reads_fo3_cinfo_filter_at_36(self):
        data = bytearray(80)
        data[4] = 1          # world-object filter (fallback)
        data[36] = 15        # CInfo filter: FOL_NONCOLLIDABLE
        body, block = self._body(bytes(data))
        self.assertEqual(body._collision_layer(block), 15)

    def test_falls_back_to_world_object_filter(self):
        data = bytearray(32)   # too short for the CInfo filter at +36
        data[4] = 9            # FOL_TREES
        body, block = self._body(bytes(data), 32)
        self.assertEqual(body._collision_layer(block), 9)

    def test_non_collidable_contains_vegetation_layer(self):
        self.assertIn(15, nif.NON_COLLIDING_LAYERS)
        self.assertIn(42, nif.NON_COLLIDING_LAYERS)     # FOL_DROPPINGPICK
        self.assertNotIn(1, nif.NON_COLLIDING_LAYERS)   # FOL_STATIC
        self.assertNotIn(9, nif.NON_COLLIDING_LAYERS)   # FOL_TREES


class CollisionRootStripTest(unittest.TestCase):
    """A placed reference replaces the model root for meshes and colliders."""

    class FakeBody(nif.NifFile):
        def __init__(self, root, body):
            self.data = bytearray(256)
            self.blocks = [nif.Block("bhkCollisionObject", 0, 8),
                           nif.Block("bhkRigidBody", 8, 200)]
            struct.pack_into("<IHI", self.data, 0, 0, 1, 1)  # target/flags/body
            struct.pack_into("<I", self.data, 8, 0)          # shape ref
            self._root = root
            self._body = body

        def root_transform(self):
            return "root", self._root

        def _collision_layer(self, block):
            return 1

        def _body_transform(self, block):
            return self._body

        def _collect_shape(self, index, transform, out, visited, depth=0):
            out.append(nif.CollisionShape("box", transform, dims=(1, 1, 1),
                                          layer=1))

    def _translation(self, x, y, z):
        m = nif.identity()
        m[0][3], m[1][3], m[2][3] = x, y, z
        return m

    def test_strip_root_removes_root_translation(self):
        root = self._translation(10.0, 0.0, 0.0)
        body = self._translation(10.0, 5.0, 0.0)
        n = self.FakeBody(root, body)
        raw = n.collision_shapes(strip_root=False)[0].transform
        stripped = n.collision_shapes(strip_root=True)[0].transform
        self.assertAlmostEqual(raw[0][3], 10.0)
        self.assertAlmostEqual(raw[1][3], 5.0)
        self.assertAlmostEqual(stripped[0][3], 0.0)
        self.assertAlmostEqual(stripped[1][3], 5.0)

    def test_identity_root_is_unchanged(self):
        body = self._translation(3.0, 4.0, 5.0)
        n = self.FakeBody(nif.identity(), body)
        stripped = n.collision_shapes(strip_root=True)[0].transform
        self.assertAlmostEqual(stripped[0][3], 3.0)
        self.assertAlmostEqual(stripped[1][3], 4.0)
        self.assertAlmostEqual(stripped[2][3], 5.0)


class VegetationCollisionPolicyTest(unittest.TestCase):
    """BUGS B-07: soft plants stay visual-only even on Static/Clutter layers."""

    def test_plants_are_skipped(self):
        for path in (
            r"landscape\plants\NVBuffaloGourd.NIF",
            r"landscape\trees\NVHoneyMesquite.NIF",
            r"trees\nevada_agave\NV_nevadaagave04.NIF",
            r"clutter\CreosoteBush\CreosoteBushLg.NIF",
            r"clutter\vine\Vine01.NIF",
        ):
            self.assertTrue(collision_policy.is_vegetation_model(path), path)

    def test_architecture_is_not_skipped(self):
        for path in (
            r"architecture\powerplant\PowerPlant01.NIF",
            r"dungeons\NV_CraftsmanHomesInterior\NVCraftsmanRmWallExSmB.nif",
            r"architecture\Goodsprings\SaloonSign.NIF",
        ):
            self.assertFalse(collision_policy.is_vegetation_model(path), path)


if __name__ == "__main__":
    unittest.main()
