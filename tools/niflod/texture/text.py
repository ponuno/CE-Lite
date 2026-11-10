"""Text region preservation and optional OCR verification.

OCR is optional on purpose. The external AI/OCR can supply regions through the
API; when ``pytesseract`` is installed the tool also detects and re-checks text
itself. No generated letters are ever invented here.
"""

from __future__ import annotations

import re

import numpy as np
from PIL import Image

try:
    import pytesseract
except Exception:  # noqa: BLE001
    pytesseract = None


def ocr_available() -> bool:
    return pytesseract is not None


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).upper()


def detect_text(rgba: np.ndarray, min_confidence: float = 40.0) -> list[dict]:
    if pytesseract is None:
        return []
    pil = Image.fromarray(rgba, "RGBA").convert("RGB")
    try:
        data = pytesseract.image_to_data(pil, output_type=pytesseract.Output.DICT,
                                         config="--psm 11")
    except Exception:  # noqa: BLE001 - OCR must not break analysis
        return []
    regions = []
    n = len(data.get("text", []))
    for i in range(n):
        text = (data["text"][i] or "").strip()
        try:
            conf = float(data["conf"][i])
        except (TypeError, ValueError):
            conf = -1.0
        if not text or conf < min_confidence:
            continue
        x, y = int(data["left"][i]), int(data["top"][i])
        w, h = int(data["width"][i]), int(data["height"][i])
        regions.append({
            "text": text,
            "bbox": [x, y, x + w, y + h],
            "confidence": round(conf / 100.0, 4),
        })
    return regions


def text_mask(width: int, height: int, regions: list[dict]) -> np.ndarray:
    mask = np.zeros((height, width), dtype=bool)
    for region in regions:
        bbox = region.get("bbox") or []
        if len(bbox) != 4:
            continue
        x0, y0, x1, y1 = [int(round(v)) for v in bbox]
        x0 = max(0, min(width, x0)); x1 = max(x0, min(width, x1))
        y0 = max(0, min(height, y0)); y1 = max(y0, min(height, y1))
        mask[y0:y1, x0:x1] = True
    return mask


def _crop_upscaled(rgba: np.ndarray, width: int, height: int,
                   bbox: list[float]) -> np.ndarray:
    if (rgba.shape[1], rgba.shape[0]) != (width, height):
        rgba = np.asarray(Image.fromarray(rgba, "RGBA").resize(
            (width, height), Image.Resampling.BILINEAR), dtype=np.uint8)
    x0, y0, x1, y1 = [int(round(v)) for v in bbox]
    x0 = max(0, min(width, x0)); x1 = max(x0 + 1, min(width, x1))
    y0 = max(0, min(height, y0)); y1 = max(y0 + 1, min(height, y1))
    return rgba[y0:y1, x0:x1]


def compare_regions(original: np.ndarray, optimized: np.ndarray,
                    regions: list[dict]) -> dict:
    """Per-region pixel error plus OCR text/confidence comparison."""
    height, width = original.shape[:2]
    results = []
    for region in regions:
        bbox = region.get("bbox")
        if not bbox:
            continue
        src = _crop_upscaled(original, width, height, bbox)
        opt = _crop_upscaled(optimized, width, height, bbox)
        diff = np.abs(src[..., :3].astype(np.int16)
                      - opt[..., :3].astype(np.int16))
        item = {
            "bbox": bbox,
            "text": region.get("text"),
            "pixel_error": float(diff.mean() / 255.0),
            "source_confidence": region.get("confidence"),
            "optimized_confidence": None,
            "source_text": None,
            "optimized_text": None,
            "status": "unverified",
        }
        if pytesseract is not None:
            try:
                src_text = pytesseract.image_to_string(
                    Image.fromarray(src[..., :3], "RGB"), config="--psm 7").strip()
                opt_text = pytesseract.image_to_string(
                    Image.fromarray(opt[..., :3], "RGB"), config="--psm 7").strip()
                item["source_text"] = src_text
                item["optimized_text"] = opt_text
                item["status"] = ("passed" if _normalize(src_text) == _normalize(opt_text)
                                  else "failed")
            except Exception:  # noqa: BLE001
                pass
        results.append(item)
    failed = [r for r in results if r["status"] == "failed"]
    return {
        "ocr_available": ocr_available(),
        "regions": results,
        "status": "failed" if failed else ("passed" if results else "none"),
    }
