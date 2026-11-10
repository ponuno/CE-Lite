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
    bw, bh = (w + 3) // 4, (h + 3) // 4
    need = bw * bh * 8
    if len(payload) < need:
        raise DdsError(f"truncated BC4 data: want {need}, got {len(payload)}")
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
    bw, bh = (w + 3) // 4, (h + 3) // 4
    need = bw * bh * 16
    if len(payload) < need:
        raise DdsError(f"truncated BC5 data: want {need}, got {len(payload)}")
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
    bw, bh = (w + 3) // 4, (h + 3) // 4
    need = bw * bh * block_size
    if len(payload) < need:
        raise DdsError(f"truncated {name} data: want {need}, got {len(payload)}")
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
