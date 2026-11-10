"""DDS writer with simple BC1/BC2/BC3/BC5 encoders.

The repository's ``dds.py`` only decodes. This module adds deterministic
encoding so optimized textures can stay in a game-compatible DDS container.
Quality is intentionally conservative: bounding-box BC1 endpoints and a
standard BC4 alpha/one-channel encoder. Uncompressed RGBA is also supported for
formats we cannot safely re-encode.
"""

from __future__ import annotations

import struct

import numpy as np


class DdsWriteError(Exception):
    pass


def _blocks(rgba: np.ndarray) -> np.ndarray:
    rgba = np.asarray(rgba, dtype=np.uint8)
    if rgba.ndim != 3 or rgba.shape[2] != 4:
        raise DdsWriteError("expected HxWx4 RGBA")
    h, w = rgba.shape[:2]
    ph = (-h) % 4
    pw = (-w) % 4
    if ph or pw:
        rgba = np.pad(rgba, ((0, ph), (0, pw), (0, 0)), mode="edge")
    h4, w4 = rgba.shape[0] // 4, rgba.shape[1] // 4
    blocks = rgba.reshape(h4, 4, w4, 4, 4)
    blocks = blocks.transpose(0, 2, 1, 3, 4).reshape(-1, 16, 4)
    return blocks


def _pack565(rgb: np.ndarray) -> np.ndarray:
    r = (rgb[..., 0].astype(np.uint32) >> 3) & 31
    g = (rgb[..., 1].astype(np.uint32) >> 2) & 63
    b = (rgb[..., 2].astype(np.uint32) >> 3) & 31
    return (r << 11) | (g << 5) | b


def _unpack565(value: np.ndarray) -> np.ndarray:
    value = value.astype(np.uint32)
    r = (value >> 11) & 31
    g = (value >> 5) & 63
    b = value & 31
    r = (r << 3) | (r >> 2)
    g = (g << 2) | (g >> 4)
    b = (b << 3) | (b >> 2)
    return np.stack([r, g, b], axis=-1).astype(np.int32)


def _colour_indices(rgb: np.ndarray, palette: np.ndarray) -> np.ndarray:
    # rgb: (N,16,3), palette: (N,4,3)
    dist = ((rgb[:, :, None, :] - palette[:, None, :, :]) ** 2).sum(axis=-1)
    return dist.argmin(axis=-1).astype(np.uint32)


def _pack_indices_2bit(indices: np.ndarray) -> np.ndarray:
    packed = np.zeros(indices.shape[0], dtype=np.uint64)
    for i in range(16):
        packed |= indices[:, i].astype(np.uint64) << np.uint64(2 * i)
    return packed


def _pack_indices_3bit(indices: np.ndarray) -> np.ndarray:
    packed = np.zeros(indices.shape[0], dtype=np.uint64)
    for i in range(16):
        packed |= indices[:, i].astype(np.uint64) << np.uint64(3 * i)
    return packed


def _bc1_blocks(rgba: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    blocks = _blocks(rgba)
    rgb = blocks[:, :, :3].astype(np.int32)
    cmin = rgb.min(axis=1)
    cmax = rgb.max(axis=1)
    c0 = _pack565(cmax)
    c1 = _pack565(cmin)
    equal = c0 <= c1
    c1 = np.where(equal, np.maximum(c0.astype(np.int64) - 1, 0),
                  c1.astype(np.int64)).astype(np.uint32)
    c0 = np.where((c0 == 0) & (c1 == 0), 1, c0).astype(np.uint32)
    p0 = _unpack565(c0)
    p1 = _unpack565(c1)
    p2 = (2 * p0 + p1) // 3
    p3 = (p0 + 2 * p1) // 3
    palette = np.stack([p0, p1, p2, p3], axis=1)
    idx = _colour_indices(rgb, palette)
    packed = _pack_indices_2bit(idx)
    out = np.empty((blocks.shape[0], 8), dtype=np.uint8)
    out[:, 0:2] = c0.astype("<u2").view(np.uint8).reshape(-1, 2)
    out[:, 2:4] = c1.astype("<u2").view(np.uint8).reshape(-1, 2)
    out[:, 4:8] = packed.astype("<u4").view(np.uint8).reshape(-1, 4)
    return out, blocks


def _bc4_channel(values: np.ndarray) -> np.ndarray:
    values = values.astype(np.int32)
    a0 = values.max(axis=1)
    a1 = values.min(axis=1)
    equal = a0 == a1
    a1 = np.where(equal, np.maximum(a0 - 1, 0), a1).astype(np.int32)
    a0 = np.where((a0 == 0) & (a1 == 0), 1, a0).astype(np.int32)
    palette = np.stack([
        a0, a1,
        (6 * a0 + a1) // 7,
        (5 * a0 + 2 * a1) // 7,
        (4 * a0 + 3 * a1) // 7,
        (3 * a0 + 4 * a1) // 7,
        (2 * a0 + 5 * a1) // 7,
        (a0 + 6 * a1) // 7,
    ], axis=1)
    dist = ((values[:, :, None] - palette[:, None, :]) ** 2)
    idx = dist.argmin(axis=-1).astype(np.uint32)
    packed = _pack_indices_3bit(idx)
    out = np.empty((values.shape[0], 8), dtype=np.uint8)
    out[:, 0] = a0.astype(np.uint8)
    out[:, 1] = a1.astype(np.uint8)
    le = packed.astype("<u8").view(np.uint8).reshape(-1, 8)
    out[:, 2:8] = le[:, 0:6]
    return out


def encode_bc1(rgba: np.ndarray) -> bytes:
    colour, _blocks_ = _bc1_blocks(rgba)
    return colour.tobytes()


def encode_bc2(rgba: np.ndarray) -> bytes:
    colour, blocks = _bc1_blocks(rgba)
    alpha = blocks[:, :, 3].astype(np.uint32)
    a4 = (alpha * 15 + 127) // 255
    packed = np.zeros(blocks.shape[0], dtype=np.uint64)
    for i in range(16):
        packed |= a4[:, i].astype(np.uint64) << np.uint64(4 * i)
    alpha_bytes = packed.astype("<u8").view(np.uint8).reshape(-1, 8)
    out = np.empty((blocks.shape[0], 16), dtype=np.uint8)
    out[:, 0:8] = alpha_bytes
    out[:, 8:16] = colour
    return out.tobytes()


def encode_bc3(rgba: np.ndarray) -> bytes:
    colour, blocks = _bc1_blocks(rgba)
    alpha = _bc4_channel(blocks[:, :, 3])
    out = np.empty((blocks.shape[0], 16), dtype=np.uint8)
    out[:, 0:8] = alpha
    out[:, 8:16] = colour
    return out.tobytes()


def encode_bc5(rgba: np.ndarray) -> bytes:
    blocks = _blocks(rgba)
    red = _bc4_channel(blocks[:, :, 0])
    green = _bc4_channel(blocks[:, :, 1])
    out = np.empty((blocks.shape[0], 16), dtype=np.uint8)
    out[:, 0:8] = red
    out[:, 8:16] = green
    return out.tobytes()


ENCODERS = {
    "dxt1": (encode_bc1, b"DXT1"),
    "bc1": (encode_bc1, b"DXT1"),
    "dxt3": (encode_bc2, b"DXT3"),
    "bc2": (encode_bc2, b"DXT3"),
    "dxt5": (encode_bc3, b"DXT5"),
    "bc3": (encode_bc3, b"DXT5"),
    "bc5": (encode_bc5, b"ATI2"),
    "ati2": (encode_bc5, b"ATI2"),
}


def _header(width: int, height: int, mip_count: int, fmt: str) -> bytes:
    header = bytearray(124)
    struct.pack_into("<I", header, 0, 124)
    flags = 0x1 | 0x2 | 0x4 | 0x1000
    if mip_count > 1:
        flags |= 0x20000
    fmt = fmt.lower()
    compressed = fmt in ENCODERS
    if compressed:
        flags |= 0x80000       # LINEARSIZE
    else:
        flags |= 0x8           # PITCH
    struct.pack_into("<I", header, 4, flags)
    struct.pack_into("<I", header, 8, height)
    struct.pack_into("<I", header, 12, width)
    if compressed:
        block = 8 if fmt in ("dxt1", "bc1") else 16
        struct.pack_into("<I", header, 16,
                         ((width + 3) // 4) * ((height + 3) // 4) * block)
    else:
        struct.pack_into("<I", header, 16, width * 4)
    if mip_count > 1:
        struct.pack_into("<I", header, 24, mip_count)
    struct.pack_into("<I", header, 72, 32)       # ddspf.dwSize
    if compressed:
        fourcc = ENCODERS[fmt][1]
        struct.pack_into("<I", header, 76, 0x4)  # DDPF_FOURCC
        header[80:84] = fourcc
    else:
        struct.pack_into("<I", header, 76, 0x41)  # RGB | ALPHAPIXELS
        struct.pack_into("<I", header, 84, 32)    # bit count
        struct.pack_into("<I", header, 88, 0x00FF0000)
        struct.pack_into("<I", header, 92, 0x0000FF00)
        struct.pack_into("<I", header, 96, 0x000000FF)
        struct.pack_into("<I", header, 100, 0xFF000000)
    caps = 0x1000
    if mip_count > 1:
        caps |= 0x8 | 0x400000
    struct.pack_into("<I", header, 100, caps)
    return b"DDS " + bytes(header)


def write_dds(path: str, mipmaps: list[np.ndarray], fmt: str = "dxt5") -> dict:
    """Write a DDS with the given mip chain (largest first)."""
    if not mipmaps:
        raise DdsWriteError("no mip levels")
    base = mipmaps[0]
    height, width = base.shape[:2]
    mip_count = len(mipmaps)
    header = _header(width, height, mip_count, fmt)
    payload = bytearray()
    total = 0
    for level in mipmaps:
        level = np.ascontiguousarray(level, dtype=np.uint8)
        if fmt.lower() in ENCODERS:
            data = ENCODERS[fmt.lower()][0](level)
        else:
            data = level.tobytes()           # RGBA8 top-down
        payload += data
        total += len(data)
    with open(path, "wb") as f:
        f.write(header)
        f.write(payload)
    return {"path": path, "width": width, "height": height,
            "format": ("rgba" if fmt.lower() not in ENCODERS else fmt.lower()),
            "mipmaps": mip_count, "bytes": len(header) + total,
            "data_bytes": total}
