"""Semantic-aware resize and mipmap generation.

Normal maps are averaged as vectors and renormalized at every level; colour
maps are resized in premultiplied-alpha space; masks keep hard values; text
regions get a sharper filter after the background resize.
"""

from __future__ import annotations

import numpy as np
from PIL import Image

from .image import TextureImage

RESAMPLE = {
    "nearest": Image.Resampling.NEAREST,
    "box": Image.Resampling.BOX,
    "bilinear": Image.Resampling.BILINEAR,
    "bicubic": Image.Resampling.BICUBIC,
    "lanczos": Image.Resampling.LANCZOS,
}


def _resize_channel(channel: np.ndarray, w: int, h: int,
                    resample=Image.Resampling.LANCZOS) -> np.ndarray:
    pil = Image.fromarray(np.ascontiguousarray(channel, dtype=np.uint8), "L")
    return np.asarray(pil.resize((w, h), resample), dtype=np.uint8)


def _premultiply(rgba: np.ndarray) -> np.ndarray:
    out = rgba.astype(np.float32)
    a = out[..., 3:4] / 255.0
    out[..., :3] *= a
    return out


def _unpremultiply(rgba: np.ndarray) -> np.ndarray:
    out = rgba.astype(np.float32)
    a = out[..., 3:4] / 255.0
    rgb = np.divide(out[..., :3], np.maximum(a, 1e-4))
    out[..., :3] = np.clip(rgb, 0, 255)
    return np.clip(out, 0, 255).astype(np.uint8)


def _resize_alpha(img: np.ndarray, w: int, h: int, resample) -> np.ndarray:
    return _resize_channel(np.ascontiguousarray(img[..., 3]), w, h, resample)


def _premultiplied_resize(rgba: np.ndarray, w: int, h: int, resample) -> np.ndarray:
    pm = _premultiply(rgba)
    out = np.empty((h, w, 4), dtype=np.float32)
    for c in range(3):
        out[..., c] = _resize_channel(pm[..., c], w, h, resample)
    out[..., 3] = _resize_alpha(rgba, w, h, resample)
    return _unpremultiply(out)


def _normal_resize(rgba: np.ndarray, w: int, h: int, resample) -> np.ndarray:
    rgb = rgba[..., :3].astype(np.float32) / 127.5 - 1.0
    # BC5 normal maps store X/Y in R/G and leave B at zero.
    if float(np.mean(rgb[..., 2])) < -0.5:
        rgb[..., 2] = 1.0
    norm = np.linalg.norm(rgb, axis=2, keepdims=True)
    rgb = rgb / np.maximum(norm, 1e-6)
    out_rgb = np.empty((h, w, 3), dtype=np.float32)
    for c in range(3):
        ch = np.clip((rgb[..., c] * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)
        out_rgb[..., c] = _resize_channel(ch, w, h, resample).astype(np.float32)
    vec = out_rgb / 127.5 - 1.0
    norm = np.linalg.norm(vec, axis=2, keepdims=True)
    vec = vec / np.maximum(norm, 1e-6)
    rgb8 = np.clip((vec * 0.5 + 0.5) * 255.0 + 0.5, 0, 255).astype(np.uint8)
    alpha = _resize_alpha(rgba, w, h, resample)
    return np.dstack([rgb8, alpha])


def _channel_resize(rgba: np.ndarray, w: int, h: int, resample) -> np.ndarray:
    out = np.empty((h, w, 4), dtype=np.uint8)
    for c in range(4):
        out[..., c] = _resize_channel(np.ascontiguousarray(rgba[..., c]),
                                      w, h, resample)
    return out


def _paste_text_regions(source: np.ndarray, base: np.ndarray,
                        text_regions: list[dict] | None,
                        target_w: int, target_h: int) -> tuple[np.ndarray, list]:
    if not text_regions:
        return base, []
    sh, sw = source.shape[:2]
    out = base.copy()
    warnings = []
    for region in text_regions:
        bbox = region.get("bbox") or [0, 0, sw, sh]
        x0, y0, x1, y1 = [int(round(v)) for v in bbox]
        x0 = max(0, min(sw, x0)); x1 = max(x0 + 1, min(sw, x1))
        y0 = max(0, min(sh, y0)); y1 = max(y0 + 1, min(sh, y1))
        crop = source[y0:y1, x0:x1]
        tx0 = int(round(x0 * target_w / sw))
        tx1 = int(round(x1 * target_w / sw))
        ty0 = int(round(y0 * target_h / sh))
        ty1 = int(round(y1 * target_h / sh))
        tx1 = max(tx0 + 1, min(target_w, tx1))
        ty1 = max(ty0 + 1, min(target_h, ty1))
        # A sharper filter in the text rectangle keeps letter edges legible.
        text_scale = region.get("text_lod") or "edge_preserving"
        resample = (RESAMPLE["nearest"] if text_scale == "sharp"
                    else Image.Resampling.LANCZOS)
        scaled = _channel_resize(crop, tx1 - tx0, ty1 - ty0, resample)
        out[ty0:ty1, tx0:tx1] = scaled
        minimum = region.get("minimum_resolution")
        if minimum and (target_w < minimum[0] or target_h < minimum[1]):
            warnings.append(
                f"text region {region.get('text', bbox)} is below its minimum "
                f"resolution {minimum}")
    return out, warnings


def resize(image: TextureImage, width: int, height: int,
           semantic: str = "diffuse", text_regions: list[dict] | None = None,
           filter_name: str = "auto") -> tuple[np.ndarray, list[str]]:
    width = max(1, int(width))
    height = max(1, int(height))
    if (width, height) == (image.width, image.height):
        return image.rgba.copy(), []
    resample_name = (filter_name or "auto").lower()
    if resample_name == "auto":
        resample_name = {
            "normal": "lanczos",
            "alpha_mask": "box",
            "ui": "lanczos",
            "sign_text": "lanczos",
        }.get(semantic, "lanczos")
    resample = RESAMPLE.get(resample_name, Image.Resampling.LANCZOS)
    if semantic == "normal":
        out = _normal_resize(image.rgba, width, height, resample)
    elif semantic in ("diffuse", "foliage", "sign_text", "ui", "glow"):
        out = _premultiplied_resize(image.rgba, width, height, resample)
    elif semantic in ("alpha_mask", "specular", "gloss", "environment"):
        out = _channel_resize(image.rgba, width, height, resample)
    else:
        out = _premultiplied_resize(image.rgba, width, height, resample)
    out, warnings = _paste_text_regions(image.rgba, out, text_regions,
                                        width, height)
    return out, warnings


def _half(rgba: np.ndarray, semantic: str) -> np.ndarray:
    h, w = rgba.shape[:2]
    nw, nh = max(1, w // 2), max(1, h // 2)
    if semantic == "normal":
        return _normal_resize(rgba, nw, nh, Image.Resampling.LANCZOS)
    if semantic in ("diffuse", "foliage", "sign_text", "ui", "glow"):
        return _premultiplied_resize(rgba, nw, nh, Image.Resampling.LANCZOS)
    return _channel_resize(rgba, nw, nh, Image.Resampling.BOX)


def alpha_coverage(rgba: np.ndarray) -> float:
    return float(np.mean(rgba[..., 3] > 8))


def normal_length(rgba: np.ndarray) -> float:
    rgb = rgba[..., :3].astype(np.float32) / 127.5 - 1.0
    return float(np.linalg.norm(rgb, axis=2).mean())


def generate_mipmaps(rgba: np.ndarray, semantic: str = "diffuse",
                     min_size: int = 4) -> tuple[list[np.ndarray], list[dict]]:
    levels = [rgba]
    stats = []
    current = rgba
    while min(current.shape[0], current.shape[1]) > min_size:
        current = _half(current, semantic)
        levels.append(current)
        stats.append({
            "width": int(current.shape[1]),
            "height": int(current.shape[0]),
            "alpha_coverage": alpha_coverage(current),
            "mean_luminance": float(np.mean(current[..., :3]) / 255.0),
            "normal_length": (normal_length(current)
                              if semantic == "normal" else None),
            "bytes_rgba": int(current.nbytes),
        })
    return levels, stats


def fit_dimensions(width: int, height: int, ratio: float,
                   align: int = 4) -> tuple[int, int]:
    w = max(1, int(round(width * ratio)))
    h = max(1, int(round(height * ratio)))
    if align > 1:
        w = max(align, (w // align) * align)
        h = max(align, (h // align) * align)
    return w, h


def vram_bytes(levels: list[np.ndarray], bpp: int = 4) -> int:
    return sum(int(img.shape[0] * img.shape[1] * bpp) for img in levels)
