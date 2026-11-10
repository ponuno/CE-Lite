"""Texture quality metrics: pixel/SSIM/PSNR, alpha, normals, luminance, VRAM."""

from __future__ import annotations

import math

import numpy as np
from PIL import Image

try:
    from skimage.metrics import structural_similarity
except Exception:  # noqa: BLE001
    structural_similarity = None


def _upscale(rgba: np.ndarray, width: int, height: int) -> np.ndarray:
    if rgba.shape[1] == width and rgba.shape[0] == height:
        return rgba
    pil = Image.fromarray(rgba, "RGBA").resize((width, height),
                                               Image.Resampling.BILINEAR)
    return np.asarray(pil, dtype=np.uint8)


def _normal_vec(rgba: np.ndarray) -> np.ndarray:
    vec = rgba[..., :3].astype(np.float32) / 127.5 - 1.0
    if float(np.mean(vec[..., 2])) < -0.5:
        vec[..., 2] = 1.0
    return vec / np.maximum(np.linalg.norm(vec, axis=2, keepdims=True), 1e-6)


def _luma(rgba: np.ndarray) -> np.ndarray:
    rgb = rgba[..., :3].astype(np.float32)
    return 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]


def compare(original: np.ndarray, optimized: np.ndarray,
            semantic: str = "diffuse", text_regions: list[dict] | None = None,
            source_bytes: int = 0, output_bytes: int = 0,
            source_mips: int = 1, output_mips: int = 1,
            text_report: dict | None = None) -> dict:
    src = original
    opt = _upscale(optimized, original.shape[1], original.shape[0])
    rgb_diff = np.abs(src[..., :3].astype(np.int16) - opt[..., :3].astype(np.int16))
    pixel_error = float(rgb_diff.mean() / 255.0)
    mse = float(np.mean((rgb_diff.astype(np.float32) / 255.0) ** 2))
    psnr = 99.0 if mse <= 1e-12 else float(20.0 * math.log10(1.0 / math.sqrt(mse)))
    ssim = None
    if structural_similarity is not None:
        try:
            ssim = float(structural_similarity(_luma(src), _luma(opt),
                                               data_range=255.0))
        except Exception:  # noqa: BLE001 - tiny images
            ssim = None
    alpha_diff = np.abs(src[..., 3].astype(np.int16) - opt[..., 3].astype(np.int16))
    alpha_error = float(alpha_diff.mean() / 255.0)
    coverage_src = float(np.mean(src[..., 3] > 8))
    coverage_opt = float(np.mean(opt[..., 3] > 8))
    lum_src = _luma(src)
    lum_opt = _luma(opt)
    lum_diff = np.abs(lum_src - lum_opt)
    normal_error = None
    if semantic == "normal":
        a = _normal_vec(opt)
        b = _normal_vec(src)
        dot = np.clip((a * b).sum(axis=2), -1.0, 1.0)
        normal_error = float(np.degrees(np.arccos(dot)).mean() / 90.0)
    region_errors = []
    for region in text_regions or []:
        bbox = [int(round(v)) for v in region.get("bbox", [])]
        if len(bbox) != 4:
            continue
        x0, y0, x1, y1 = bbox
        x1 = min(x1, src.shape[1]); y1 = min(y1, src.shape[0])
        if x1 <= x0 or y1 <= y0:
            continue
        diff = np.abs(src[y0:y1, x0:x1, :3].astype(np.int16)
                      - opt[y0:y1, x0:x1, :3].astype(np.int16))
        region_errors.append({
            "bbox": [x0, y0, x1, y1],
            "text": region.get("text"),
            "pixel_error": float(diff.mean() / 255.0),
        })
    source_vram = _vram_for(source_mips, src.shape[1], src.shape[0])
    output_vram = _vram_for(output_mips, optimized.shape[1], optimized.shape[0])
    result = {
        "pixel_error": pixel_error,
        "psnr": psnr,
        "ssim": ssim,
        "alpha_error": alpha_error,
        "alpha_coverage_source": coverage_src,
        "alpha_coverage_optimized": coverage_opt,
        "alpha_coverage_error": abs(coverage_src - coverage_opt),
        "normal_angular_error": normal_error,
        "mean_luminance_source": float(lum_src.mean() / 255.0),
        "mean_luminance_optimized": float(lum_opt.mean() / 255.0),
        "mean_luminance_error": float(abs(lum_src.mean() - lum_opt.mean()) / 255.0),
        "max_luminance_error": float(lum_diff.max() / 255.0),
        "source_size": int(source_bytes),
        "optimized_size": int(output_bytes),
        "size_saving": (1.0 - output_bytes / source_bytes) if source_bytes else 0.0,
        "estimated_vram_source": source_vram,
        "estimated_vram_optimized": output_vram,
        "estimated_vram_saving": ((1.0 - output_vram / source_vram)
                                  if source_vram else 0.0),
        "source_resolution": [int(src.shape[1]), int(src.shape[0])],
        "output_resolution": [int(optimized.shape[1]), int(optimized.shape[0])],
        "text_regions": region_errors,
    }
    if text_report is not None:
        result["text"] = text_report
    return result


def _vram_for(mips: int, width: int, height: int, bpp: int = 4) -> int:
    total = 0
    w, h = width, height
    for _ in range(max(1, mips)):
        total += w * h * bpp
        w = max(1, w // 2)
        h = max(1, h // 2)
    return total


def acceptance(metrics: dict, limits: dict | None = None) -> dict:
    limits = limits or {
        "max_pixel_error": 0.04,
        "max_alpha_error": 0.01,
        "max_normal_error": 0.08,
        "min_ssim": 0.85,
        "min_ocr_confidence": 0.85,
        "max_vram_increase": 0,
    }
    checks = []

    def check(name, ok, value=None, limit=None):
        checks.append({"name": name, "ok": bool(ok), "value": value,
                       "limit": limit})

    check("pixel_error", metrics["pixel_error"] <= limits.get(
        "max_pixel_error", 0.04), metrics["pixel_error"],
        limits.get("max_pixel_error"))
    check("alpha_error", metrics["alpha_error"] <= limits.get(
        "max_alpha_error", 0.01), metrics["alpha_error"],
        limits.get("max_alpha_error"))
    if metrics.get("normal_angular_error") is not None:
        check("normal_error",
              metrics["normal_angular_error"] <= limits.get("max_normal_error", 0.08),
              metrics["normal_angular_error"], limits.get("max_normal_error"))
    if metrics.get("ssim") is not None:
        check("ssim", metrics["ssim"] >= limits.get("min_ssim", 0.85),
              metrics["ssim"], limits.get("min_ssim"))
    if metrics.get("estimated_vram_saving") is not None:
        check("vram_increase",
              metrics["estimated_vram_saving"] >= -limits.get("max_vram_increase", 0),
              metrics["estimated_vram_saving"], limits.get("max_vram_increase"))
    text = metrics.get("text") or {}
    for region in text.get("regions", []):
        conf = region.get("optimized_confidence")
        if conf is not None:
            check(f"ocr:{region.get('text') or region.get('bbox')}",
                  conf >= limits.get("min_ocr_confidence", 0.85), conf,
                  limits.get("min_ocr_confidence"))
    failed = [c["name"] for c in checks if not c["ok"]]
    errors = []
    by_name = {c["name"]: c for c in checks}
    for name in failed:
        check = by_name[name]
        errors.append(
            f"{name}: value={check.get('value')!r}, "
            f"limit={check.get('limit')!r}")
    return {"status": "passed" if not failed else "failed",
            "failed": failed, "errors": errors, "checks": checks}
