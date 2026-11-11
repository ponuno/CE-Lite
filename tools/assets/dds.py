#!/usr/bin/env python3
"""Minimal DDS reader for Fallout: New Vegas textures.

Supports the formats the game actually ships in its texture archives:

    DXT1 / DXT2 / DXT3 / DXT4 / DXT5
    BC4 (ATI1) single channel and BC5 (ATI2) two-channel normal maps
    uncompressed RGB/RGBA with arbitrary channel masks (8 bits per channel)

The decoder returns top-down RGBA8.  Mipmaps are ignored: the converter
downsamples the base level and asks tex3ds to regenerate mipmaps.

This module is deliberately dependency-free (no Pillow/ImageMagick).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass

try:  # optional: vectorized decode when numpy is available
    import numpy as np
except Exception:  # pragma: no cover - numpy-free fallback stays pure Python
    np = None

DDS_MAGIC = b"DDS "

DDPF_ALPHAPIXELS = 0x1
DDPF_FOURCC = 0x4
DDPF_RGB = 0x40

DXT1 = b"DXT1"
DXT2 = b"DXT2"
DXT3 = b"DXT3"
DXT4 = b"DXT4"
DXT5 = b"DXT5"
ATI1 = b"ATI1"
BC4U = b"BC4U"
ATI2 = b"ATI2"
BC5U = b"BC5U"


class DdsError(Exception):
    pass


@dataclass
class Image:
    width: int
    height: int
    rgba: bytearray
    src_format: str


def _rgb565(c: int) -> tuple[int, int, int]:
    r = (c >> 11) & 0x1F
    g = (c >> 5) & 0x3F
    b = c & 0x1F
    return ((r << 3) | (r >> 2),
            (g << 2) | (g >> 4),
            (b << 3) | (b >> 2))


def _decode_dxt_color(block: bytes, out: bytearray, stride: int,
                      w: int, h: int, x: int, y: int, force_four: bool,
                      keep_alpha: bool = False) -> bool:
    c0, c1, bits = struct.unpack_from("<HHI", block, 0)
    r0, g0, b0 = _rgb565(c0)
    r1, g1, b1 = _rgb565(c1)
    p = [(r0, g0, b0, 255), (r1, g1, b1, 255)]
    opaque = bool(c0 > c1) or force_four
    if opaque:
        p.append(((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3, 255))
        p.append(((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3, 255))
    else:
        p.append(((r0 + r1) // 2, (g0 + g1) // 2, (b0 + b1) // 2, 255))
        p.append((0, 0, 0, 0))
    for i in range(16):
        idx = (bits >> (2 * i)) & 3
        px, py = x + (i & 3), y + (i >> 2)
        if px < w and py < h:
            r, g, b, a = p[idx]
            o = (py * stride + px) * 4
            if keep_alpha:
                # DXT3/DXT5 decode their alpha block separately; writing the
                # colour block must not reset it to 255.
                out[o] = r
                out[o + 1] = g
                out[o + 2] = b
            else:
                out[o:o + 4] = bytes((r, g, b, a))
    return opaque


def _decode_dxt3_alpha(block: bytes, out: bytearray, stride: int,
                       w: int, h: int, x: int, y: int) -> None:
    for i in range(16):
        a = ((block[i >> 1] >> (4 * (i & 1))) & 0xF) * 17
        px, py = x + (i & 3), y + (i >> 2)
        if px < w and py < h:
            out[(py * stride + px) * 4 + 3] = a


def _decode_dxt5_alpha(block: bytes, out: bytearray, stride: int,
                       w: int, h: int, x: int, y: int) -> None:
    a0, a1 = block[0], block[1]
    bits = int.from_bytes(block[2:8], "little")
    if a0 > a1:
        table = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
    else:
        table = [a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)] + [0, 255]
    for i in range(16):
        a = table[(bits >> (3 * i)) & 7]
        px, py = x + (i & 3), y + (i >> 2)
        if px < w and py < h:
            out[(py * stride + px) * 4 + 3] = a


def _bc4_values(block: bytes) -> list[int]:
    """Decode the eight-byte BC4 block into 16 single-channel samples."""
    a0, a1 = block[0], block[1]
    bits = int.from_bytes(block[2:8], "little")
    if a0 > a1:
        table = [a0, a1] + [((7 - i) * a0 + i * a1) // 7 for i in range(1, 7)]
    else:
        table = ([a0, a1] + [((5 - i) * a0 + i * a1) // 5 for i in range(1, 5)]
                 + [0, 255])
    return [table[(bits >> (3 * i)) & 7] for i in range(16)]


def _decode_bc4(payload: bytes, w: int, h: int) -> Image:
    if np is not None:
        return _decode_bc4_np(payload, w, h)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    need = bw * bh * 8
    if len(payload) < need:
        raise DdsError(f"truncated BC4 data: want {need}, got {len(payload)}")
    payload = payload[:need]  # trailing mip levels are ignored
    out = bytearray(w * h * 4)
    for by in range(bh):
        for bx in range(bw):
            off = (by * bw + bx) * 8
            values = _bc4_values(payload[off:off + 8])
            for i, value in enumerate(values):
                px, py = bx * 4 + (i & 3), by * 4 + (i >> 2)
                if px < w and py < h:
                    o = (py * w + px) * 4
                    out[o:o + 4] = bytes((value, value, value, 255))
    return Image(w, h, out, "BC4")


def _decode_bc5(payload: bytes, w: int, h: int) -> Image:
    """ATI2/BC5: X in the first BC4 block, Y in the second, Z reconstructed."""
    if np is not None:
        return _decode_bc5_np(payload, w, h)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    need = bw * bh * 16
    if len(payload) < need:
        raise DdsError(f"truncated BC5 data: want {need}, got {len(payload)}")
    payload = payload[:need]  # trailing mip levels are ignored
    out = bytearray(w * h * 4)
    for by in range(bh):
        for bx in range(bw):
            off = (by * bw + bx) * 16
            xs = _bc4_values(payload[off:off + 8])
            ys = _bc4_values(payload[off + 8:off + 16])
            for i in range(16):
                px, py = bx * 4 + (i & 3), by * 4 + (i >> 2)
                if px >= w or py >= h:
                    continue
                x = xs[i] / 255.0 * 2.0 - 1.0
                y = ys[i] / 255.0 * 2.0 - 1.0
                z = max(0.0, 1.0 - x * x - y * y) ** 0.5
                o = (py * w + px) * 4
                out[o] = xs[i]
                out[o + 1] = ys[i]
                out[o + 2] = int(z * 255.0 + 0.5)
                out[o + 3] = 255
    return Image(w, h, out, "BC5")


def _uncompressed(data: bytes, header: bytes, w: int, h: int) -> Image:
    # ``header`` is the 124-byte DDS_HEADER, i.e. offsets are the DDS
    # structure offsets minus the 4-byte magic.
    flags = struct.unpack_from("<I", header, 76)[0]
    fourcc = header[80:84]
    if flags & DDPF_FOURCC:
        raise DdsError(f"unsupported compressed format {fourcc!r}")
    bits = struct.unpack_from("<I", header, 84)[0]
    rmask, gmask, bmask, amask = struct.unpack_from("<IIII", header, 88)
    if bits not in (24, 32):
        raise DdsError(f"unsupported uncompressed bit count {bits}")
    bpp = bits // 8
    need = w * h * bpp
    if len(data) < need:
        raise DdsError(f"truncated pixel data: want {need}, got {len(data)}")
    if np is not None:
        return _uncompressed_np(data, header, w, h)

    def shift(mask: int) -> tuple[int, int]:
        if not mask:
            return 0, 0
        s = (mask & -mask).bit_length() - 1
        n = mask.bit_length() - s
        return s, n

    rs, rn = shift(rmask)
    gs, gn = shift(gmask)
    bs, bn = shift(bmask)
    as_, an = shift(amask)
    out = bytearray(w * h * 4)
    for i in range(w * h):
        v = int.from_bytes(data[i * bpp:(i + 1) * bpp], "little")
        r = (v & rmask) >> rs
        g = (v & gmask) >> gs
        b = (v & bmask) >> bs
        a = ((v & amask) >> as_) if amask else ((1 << 8) - 1)
        out[i * 4 + 0] = r * 255 // ((1 << rn) - 1) if rn else 0
        out[i * 4 + 1] = g * 255 // ((1 << gn) - 1) if gn else 0
        out[i * 4 + 2] = b * 255 // ((1 << bn) - 1) if bn else 0
        out[i * 4 + 3] = a * 255 // ((1 << an) - 1) if an else 255
    return Image(w, h, out, f"RGB{bits}")


def decode(path: str) -> Image:
    with open(path, "rb") as f:
        data = f.read()
    return decode_bytes(data, path)


# ---------------------------------------------------------------------------
# numpy fast paths.  Each vectorized decoder must produce byte-identical
# output to the pure-Python reference above; tools/assets/test_assets.py
# asserts that equivalence on deterministic random inputs.
# ---------------------------------------------------------------------------

def _rgb565_np(c):
    r = (c >> 11) & 0x1F
    g = (c >> 5) & 0x3F
    b = c & 0x1F
    return ((r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2))


def _pixel_grid(n: int, bw: int, w: int, h: int):
    bx = np.arange(n, dtype=np.int64) % bw
    by = np.arange(n, dtype=np.int64) // bw
    i = np.arange(16, dtype=np.int64)
    px = bx[:, None] * 4 + (i & 3)[None, :]
    py = by[:, None] * 4 + (i >> 2)[None, :]
    valid = (px < w) & (py < h)
    return px, py, valid


def _dxt_color_palette_np(c0, c1, force_four: bool):
    r0, g0, b0 = _rgb565_np(c0)
    r1, g1, b1 = _rgb565_np(c1)
    opaque = (c0 > c1) | force_four
    full = np.full(c0.shape, 255, dtype=np.uint32)
    p2 = np.stack([
        np.where(opaque, (2 * r0 + r1) // 3, (r0 + r1) // 2),
        np.where(opaque, (2 * g0 + g1) // 3, (g0 + g1) // 2),
        np.where(opaque, (2 * b0 + b1) // 3, (b0 + b1) // 2),
        full,
    ], axis=1)
    p3 = np.stack([
        np.where(opaque, (r0 + 2 * r1) // 3, np.zeros_like(r0)),
        np.where(opaque, (g0 + 2 * g1) // 3, np.zeros_like(g0)),
        np.where(opaque, (b0 + 2 * b1) // 3, np.zeros_like(b0)),
        np.where(opaque, full, np.zeros_like(r0)),
    ], axis=1)
    pal = np.empty((c0.shape[0], 4, 4), dtype=np.uint8)
    pal[:, 0] = np.stack([r0, g0, b0, full], axis=1)
    pal[:, 1] = np.stack([r1, g1, b1, full], axis=1)
    pal[:, 2] = p2
    pal[:, 3] = p3
    return pal


def _gather_colors_np(pal, bits):
    shifts = (2 * np.arange(16, dtype=np.uint32))[None, :]
    idx = ((bits[:, None] >> shifts) & 3).astype(np.intp)
    return pal[np.arange(pal.shape[0])[:, None], idx]


def _dxt3_alpha_np(alpha_bytes):
    # alpha_bytes: (n, 8) uint8
    out = np.empty((alpha_bytes.shape[0], 16), dtype=np.uint8)
    for i in range(16):
        out[:, i] = (((alpha_bytes[:, i >> 1] >> (4 * (i & 1))) & 0xF) * 17)
    return out


def _bc4_table_np(a0, a1, bits48):
    a0u = a0.astype(np.uint32)
    a1u = a1.astype(np.uint32)
    n = a0u.shape[0]
    big = a0u > a1u
    j = np.arange(1, 7, dtype=np.uint32)
    big_vals = ((7 - j)[None, :] * a0u[:, None] + j[None, :] * a1u[:, None]) // 7
    k = np.arange(1, 5, dtype=np.uint32)
    small_vals = ((5 - k)[None, :] * a0u[:, None] + k[None, :] * a1u[:, None]) // 5
    t_big = np.empty((n, 8), dtype=np.uint32)
    t_big[:, 0] = a0u
    t_big[:, 1] = a1u
    t_big[:, 2:8] = big_vals
    t_small = np.empty((n, 8), dtype=np.uint32)
    t_small[:, 0] = a0u
    t_small[:, 1] = a1u
    t_small[:, 2:6] = small_vals
    t_small[:, 6] = 0
    t_small[:, 7] = 255
    table = np.where(big[:, None], t_big, t_small)
    shifts = (3 * np.arange(16, dtype=np.uint64))[None, :]
    idx = ((bits48[:, None] >> shifts) & 7).astype(np.intp)
    return table[np.arange(n)[:, None], idx].astype(np.uint8)


def _decode_blocks_np(payload: bytes, w: int, h: int, block_size: int,
                      name: str, dxt: int) -> Image:
    bw, bh = (w + 3) // 4, (h + 3) // 4
    n = bw * bh
    need = n * block_size
    if len(payload) < need:
        raise DdsError(f"truncated {name} data: want {need}, got {len(payload)}")
    payload = payload[:need]  # trailing mip levels are ignored
    out = bytearray(w * h * 4)
    out4 = np.frombuffer(out, dtype=np.uint8).reshape(h, w, 4)
    px, py, valid = _pixel_grid(n, bw, w, h)
    if dxt == 1:
        blocks = np.frombuffer(payload, dtype=np.dtype(
            [("c0", "<u2"), ("c1", "<u2"), ("bits", "<u4")]), count=n)
        c0 = blocks["c0"].astype(np.uint32)
        c1 = blocks["c1"].astype(np.uint32)
        pal = _dxt_color_palette_np(c0, c1, force_four=False)
        cols = _gather_colors_np(pal, blocks["bits"].astype(np.uint32))
        out4[py[valid], px[valid]] = cols[valid]
    else:
        blocks = np.frombuffer(payload, dtype=np.dtype(
            [("alpha", "u1", (8,)), ("c0", "<u2"), ("c1", "<u2"),
             ("bits", "<u4")]), count=n)
        if dxt == 3:
            avals = _dxt3_alpha_np(blocks["alpha"])
        else:
            raw = np.frombuffer(payload, dtype=np.uint8).reshape(n, block_size)
            a0 = raw[:, 0].astype(np.uint32)
            a1 = raw[:, 1].astype(np.uint32)
            bits48 = _le48_np(raw[:, 2:8])
            avals = _bc4_table_np(a0, a1, bits48)
        out4[py[valid], px[valid], 3] = avals[valid]
        c0 = blocks["c0"].astype(np.uint32)
        c1 = blocks["c1"].astype(np.uint32)
        pal = _dxt_color_palette_np(c0, c1, force_four=True)
        cols = _gather_colors_np(pal, blocks["bits"].astype(np.uint32))
        out4[py[valid], px[valid], 0:3] = cols[valid][:, 0:3]
    return Image(w, h, out, name)


def _le48_np(raw6):
    """Assemble a 48-bit little-endian selector from six bytes per block."""
    b = raw6.astype(np.uint64)
    return (b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16) | (b[:, 3] << 24)
            | (b[:, 4] << 32) | (b[:, 5] << 40))


def _bc4_values_np(raw: np.ndarray):
    """raw: (n, 8) uint8 array of BC4 blocks -> (n, 16) uint8 samples."""
    n = raw.shape[0]
    a0 = raw[:, 0].astype(np.uint32)
    a1 = raw[:, 1].astype(np.uint32)
    bits48 = _le48_np(raw[:, 2:8])
    return _bc4_table_np(a0, a1, bits48)


def _decode_bc4_np(payload: bytes, w: int, h: int) -> Image:
    bw, bh = (w + 3) // 4, (h + 3) // 4
    n = bw * bh
    need = n * 8
    if len(payload) < need:
        raise DdsError(f"truncated BC4 data: want {need}, got {len(payload)}")
    payload = payload[:need]  # trailing mip levels are ignored
    out = bytearray(w * h * 4)
    out4 = np.frombuffer(out, dtype=np.uint8).reshape(h, w, 4)
    px, py, valid = _pixel_grid(n, bw, w, h)
    values = _bc4_values_np(np.frombuffer(payload, dtype=np.uint8).reshape(n, 8))
    out4[py[valid], px[valid], 0] = values[valid]
    out4[py[valid], px[valid], 1] = values[valid]
    out4[py[valid], px[valid], 2] = values[valid]
    out4[py[valid], px[valid], 3] = 255
    return Image(w, h, out, "BC4")


def _decode_bc5_np(payload: bytes, w: int, h: int) -> Image:
    bw, bh = (w + 3) // 4, (h + 3) // 4
    n = bw * bh
    need = n * 16
    if len(payload) < need:
        raise DdsError(f"truncated BC5 data: want {need}, got {len(payload)}")
    payload = payload[:need]  # trailing mip levels are ignored
    out = bytearray(w * h * 4)
    out4 = np.frombuffer(out, dtype=np.uint8).reshape(h, w, 4)
    px, py, valid = _pixel_grid(n, bw, w, h)
    raw = np.frombuffer(payload, dtype=np.uint8).reshape(n, 16)
    xs = _bc4_values_np(raw[:, 0:8]).astype(np.float64)
    ys = _bc4_values_np(raw[:, 8:16]).astype(np.float64)
    x = xs / 255.0 * 2.0 - 1.0
    y = ys / 255.0 * 2.0 - 1.0
    z = np.maximum(0.0, 1.0 - x * x - y * y) ** 0.5
    b = (z * 255.0 + 0.5).astype(np.int64).astype(np.uint8)
    out4[py[valid], px[valid], 0] = xs[valid].astype(np.uint8)
    out4[py[valid], px[valid], 1] = ys[valid].astype(np.uint8)
    out4[py[valid], px[valid], 2] = b[valid]
    out4[py[valid], px[valid], 3] = 255
    return Image(w, h, out, "BC5")


def _uncompressed_np(data: bytes, header: bytes, w: int, h: int) -> Image:
    flags = struct.unpack_from("<I", header, 76)[0]
    fourcc = header[80:84]
    if flags & DDPF_FOURCC:
        raise DdsError(f"unsupported compressed format {fourcc!r}")
    bits = struct.unpack_from("<I", header, 84)[0]
    rmask, gmask, bmask, amask = struct.unpack_from("<IIII", header, 88)
    if bits not in (24, 32):
        raise DdsError(f"unsupported uncompressed bit count {bits}")
    bpp = bits // 8
    count = w * h
    need = count * bpp
    if len(data) < need:
        raise DdsError(f"truncated pixel data: want {need}, got {len(data)}")
    data = data[:need]  # trailing mip levels are ignored
    if bpp == 4:
        v = np.frombuffer(data, dtype="<u4", count=count)
    else:
        raw = np.frombuffer(data, dtype=np.uint8, count=need).reshape(count, 3)
        v = (raw[:, 0].astype(np.uint32) | (raw[:, 1].astype(np.uint32) << 8)
             | (raw[:, 2].astype(np.uint32) << 16))

    def shift(mask: int) -> tuple[int, int]:
        if not mask:
            return 0, 0
        s = (mask & -mask).bit_length() - 1
        n = mask.bit_length() - s
        return s, n

    def channel(mask: int, default: int) -> np.ndarray:
        s, n = shift(mask)
        if not mask:
            return np.full(count, default, dtype=np.uint8)
        val = (v & np.uint32(mask)) >> np.uint32(s)
        if n:
            val = val * np.uint32(255) // np.uint32((1 << n) - 1)
        else:
            val = np.full(count, default, dtype=np.uint32)
        return val.astype(np.uint8)

    r = channel(rmask, 0)
    g = channel(gmask, 0)
    b = channel(bmask, 0)
    a = channel(amask, 255)
    out = bytearray(w * h * 4)
    out4 = np.frombuffer(out, dtype=np.uint8).reshape(count, 4)
    out4[:, 0] = r
    out4[:, 1] = g
    out4[:, 2] = b
    out4[:, 3] = a
    return Image(w, h, out, f"RGB{bits}")


def decode_bytes(data: bytes, name: str = "<memory>") -> Image:
    if len(data) < 128 or data[:4] != DDS_MAGIC:
        raise DdsError(f"{name}: not a DDS file")
    header = data[4:128]
    height, width = struct.unpack_from("<II", header, 8)
    if not width or not height:
        raise DdsError(f"{name}: zero dimensions")
    pf_flags = struct.unpack_from("<I", header, 76)[0]
    caps2 = struct.unpack_from("<I", header, 108)[0]
    fourcc = header[80:84]
    if caps2 & 0x200:
        raise DdsError(f"{name}: cubemaps are not converted")
    if caps2 & 0x200000:
        raise DdsError(f"{name}: volume textures are not converted")
    payload = data[128:]

    if pf_flags & DDPF_FOURCC:
        if fourcc in (DXT1,):
            return _decode_blocks(payload, width, height, 8, "DXT1", dxt=1)
        if fourcc in (DXT2, DXT3):
            return _decode_blocks(payload, width, height, 16, "DXT3", dxt=3)
        if fourcc in (DXT4, DXT5):
            return _decode_blocks(payload, width, height, 16, "DXT5", dxt=5)
        if fourcc in (ATI1, BC4U):
            return _decode_bc4(payload, width, height)
        if fourcc in (ATI2, BC5U):
            return _decode_bc5(payload, width, height)
        raise DdsError(f"{name}: unsupported FourCC {fourcc!r}")
    return _uncompressed(payload, header, width, height)


def _decode_blocks(payload: bytes, w: int, h: int, block_size: int,
                   name: str, dxt: int) -> Image:
    if np is not None:
        return _decode_blocks_np(payload, w, h, block_size, name, dxt)
    bw, bh = (w + 3) // 4, (h + 3) // 4
    need = bw * bh * block_size
    if len(payload) < need:
        raise DdsError(f"truncated {name} data: want {need}, got {len(payload)}")
    payload = payload[:need]  # trailing mip levels are ignored
    out = bytearray(w * h * 4)
    for by in range(bh):
        for bx in range(bw):
            off = (by * bw + bx) * block_size
            block = payload[off:off + block_size]
            x, y = bx * 4, by * 4
            if dxt == 1:
                _decode_dxt_color(block, out, w, w, h, x, y, force_four=False)
            elif dxt == 3:
                _decode_dxt3_alpha(block[:8], out, w, w, h, x, y)
                _decode_dxt_color(block[8:16], out, w, w, h, x, y,
                                  force_four=True, keep_alpha=True)
            elif dxt == 5:
                _decode_dxt5_alpha(block[:8], out, w, w, h, x, y)
                _decode_dxt_color(block[8:16], out, w, w, h, x, y,
                                  force_four=True, keep_alpha=True)
    return Image(w, h, out, name)
