"""Texture I/O for DDS, PNG and TGA, with DDS metadata."""

from __future__ import annotations

import hashlib
import os
import struct
import sys
from dataclasses import dataclass

import numpy as np
from PIL import Image

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.dirname(os.path.abspath(__file__)))), "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import dds as dds_mod  # noqa: E402

from . import dds_write  # noqa: E402


class TextureError(Exception):
    pass


@dataclass
class TextureImage:
    path: str
    rgba: np.ndarray
    source_format: str = "RGBA"
    source_bytes: int = 0
    source_sha256: str = ""
    mip_count: int = 1

    @property
    def width(self) -> int:
        return int(self.rgba.shape[1])

    @property
    def height(self) -> int:
        return int(self.rgba.shape[0])

    @property
    def has_alpha(self) -> bool:
        return bool(np.any(self.rgba[..., 3] < 250))

    @property
    def alpha_coverage(self) -> float:
        return float(np.mean(self.rgba[..., 3] > 8))

    def to_dict(self) -> dict:
        return {
            "path": self.path.replace("\\", "/"),
            "width": self.width,
            "height": self.height,
            "format": self.source_format,
            "channels": 4,
            "has_alpha": self.has_alpha,
            "alpha_coverage": self.alpha_coverage,
            "bytes": self.source_bytes,
            "source_sha256": self.source_sha256,
            "mip_count": self.mip_count,
        }


def dds_info(data: bytes) -> dict:
    if len(data) < 128 or data[:4] != b"DDS ":
        raise TextureError("not a DDS file")
    header = data[4:128]
    height, width = struct.unpack_from("<II", header, 8)
    mips = struct.unpack_from("<I", header, 24)[0] or 1
    pf_flags = struct.unpack_from("<I", header, 76)[0]
    fourcc = header[80:84]
    bits = struct.unpack_from("<I", header, 84)[0]
    fmt = fourcc.decode("ascii", "replace").strip("\0") if pf_flags & 0x4 else f"RGB{bits}"
    return {"width": width, "height": height, "fourcc": fmt,
            "mip_count": mips, "compressed": bool(pf_flags & 0x4)}


def load_texture(source, game: str = "") -> TextureImage:
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
        name = "<memory>"
    else:
        name = str(source)
        if not os.path.isfile(name):
            if not game:
                raise TextureError(f"texture not found: {name}")
            assets = os.path.dirname(_ASSETS)
            if assets not in sys.path:
                sys.path.insert(0, assets)
            import gamefs
            fs = gamefs.GameFiles(game, quiet=True)
            src = fs.read_texture_source(name)
            if src is None:
                raise TextureError(f"texture not found in game: {name}")
            data = src.read()
        else:
            with open(name, "rb") as f:
                data = f.read()
    if data[:4] == b"DDS ":
        info = dds_info(data)
        img = dds_mod.decode_bytes(data, name)
        rgba = np.frombuffer(bytes(img.rgba), dtype=np.uint8)
        rgba = rgba.reshape(img.height, img.width, 4).copy()
        fmt = info["fourcc"]
    else:
        try:
            pil = Image.open(_BytesReader(data)).convert("RGBA")
        except Exception as exc:  # noqa: BLE001
            raise TextureError(f"{name}: {exc}") from exc
        rgba = np.asarray(pil, dtype=np.uint8)
        fmt = "PNG" if name.lower().endswith(".png") else "TGA"
        info = {"mip_count": 1}
    return TextureImage(path=name, rgba=rgba, source_format=fmt,
                        source_bytes=len(data),
                        source_sha256=hashlib.sha256(data).hexdigest(),
                        mip_count=int(info.get("mip_count", 1)))


def load_texture_from_game(path: str, game: str) -> TextureImage:
    """Read a texture through loose files/BSA archives."""
    if not game:
        return load_texture(path)
    assets = os.path.dirname(_ASSETS)
    if assets not in sys.path:
        sys.path.insert(0, assets)
    import gamefs
    fs = gamefs.GameFiles(game, quiet=True)
    src = fs.read_texture_source(path)
    if src is None:
        raise TextureError(f"texture not found in game: {path}")
    image = load_texture(src.read())
    image.path = path
    return image


def load_texture_mips(source, game: str = "") -> list[TextureImage]:
    """Decode every mip level when the source is DDS; PNG/TGA give one level."""
    if isinstance(source, (bytes, bytearray)):
        data = bytes(source)
        name = "<memory>"
    else:
        name = str(source)
        if os.path.isfile(name):
            with open(name, "rb") as f:
                data = f.read()
        elif game:
            assets = os.path.dirname(_ASSETS)
            if assets not in sys.path:
                sys.path.insert(0, assets)
            import gamefs
            fs = gamefs.GameFiles(game, quiet=True)
            src = fs.read_texture_source(name)
            if src is None:
                raise TextureError(f"texture not found in game: {name}")
            data = src.read()
        else:
            raise TextureError(f"texture not found: {name}")
    if data[:4] != b"DDS ":
        image = load_texture(data)
        image.path = name
        return [image]
    info = dds_info(data)
    width, height, mips = info["width"], info["height"], info["mip_count"]
    fourcc = info["fourcc"]
    header = bytearray(data[4:128])
    payload = data[128:]
    offset = 0
    levels = []
    for level in range(max(1, mips)):
        w = max(1, width >> level)
        h = max(1, height >> level)
        if fourcc == "DXT1":
            size = ((w + 3) // 4) * ((h + 3) // 4) * 8
        elif fourcc in ("ATI1", "BC4U"):
            size = ((w + 3) // 4) * ((h + 3) // 4) * 8
        elif fourcc in ("DXT2", "DXT3", "DXT4", "DXT5", "ATI2", "BC5U"):
            size = ((w + 3) // 4) * ((h + 3) // 4) * 16
        else:
            bits = struct.unpack_from("<I", header, 84)[0] or 32
            size = w * h * max(1, bits // 8)
        chunk = payload[offset:offset + size]
        if len(chunk) < size:
            break
        offset += size
        level_header = bytearray(header)
        struct.pack_into("<II", level_header, 8, h, w)
        struct.pack_into("<I", level_header, 16, size)
        struct.pack_into("<I", level_header, 24, 1)
        try:
            decoded = dds_mod.decode_bytes(b"DDS " + bytes(level_header) + chunk,
                                           f"{name}#mip{level}")
        except Exception:  # noqa: BLE001 - a broken tail mip is not fatal
            break
        rgba = np.frombuffer(bytes(decoded.rgba), dtype=np.uint8)
        rgba = rgba.reshape(decoded.height, decoded.width, 4).copy()
        levels.append(TextureImage(path=f"{name}#mip{level}", rgba=rgba,
                                   source_format=fourcc, mip_count=1))
    return levels or [load_texture(data)]



class _BytesReader:
    def __init__(self, data: bytes):
        import io
        self._io = io.BytesIO(data)

    def __getattr__(self, name):
        return getattr(self._io, name)


def _fmt_token(image: TextureImage) -> str:
    fmt = (image.source_format or "").upper()
    if fmt in ("DXT1", "BC1"):
        return "dxt1"
    if fmt in ("DXT3", "BC2"):
        return "dxt3"
    if fmt in ("DXT5", "BC3"):
        return "dxt5"
    if fmt in ("ATI2", "BC5", "BC5U"):
        return "bc5"
    return "rgba"


def choose_format(image: TextureImage, requested: str = "auto") -> str:
    requested = (requested or "auto").lower()
    if requested != "auto":
        return requested
    token = _fmt_token(image)
    if token == "rgba":
        return "dxt5" if image.has_alpha else "dxt1"
    if token == "dxt1" and image.has_alpha:
        return "dxt5"
    return token


def save_texture(image: TextureImage, path: str, fmt: str = "auto",
                 mipmaps: list[np.ndarray] | None = None) -> dict:
    ext = os.path.splitext(path)[1].lower()
    levels = mipmaps or [image.rgba]
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    if ext == ".dds":
        info = dds_write.write_dds(path, levels, choose_format(image, fmt))
        if choose_format(image, fmt).lower() in ("dxt1", "bc1") and image.has_alpha:
            info["warning"] = "DXT1/BC1 drops alpha"
        return info
    pil = Image.fromarray(levels[0], "RGBA")
    if ext == ".tga":
        pil.save(path, format="TGA")
    elif ext in (".png", ""):
        pil.save(path, format="PNG")
    else:
        raise TextureError(f"unsupported output extension {ext!r}")
    return {"path": path, "width": image.width, "height": image.height,
            "format": ext.lstrip("."), "mipmaps": 1,
            "bytes": os.path.getsize(path)}


def save_preview(image: TextureImage, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    Image.fromarray(image.rgba, "RGBA").save(path)
    return path


def alpha_mask(image: TextureImage) -> np.ndarray:
    return image.rgba[..., 3] > 8
