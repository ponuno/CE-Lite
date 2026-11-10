"""Static HTML texture comparison viewer (original vs optimized)."""

from __future__ import annotations

import html
import json
import os
import webbrowser

import numpy as np
from PIL import Image

from . import metrics as tex_metrics
from . import text as tex_text
from .classify import classify
from .image import (TextureImage, load_texture, load_texture_from_game,
                    load_texture_mips, save_preview)


def _load(path: str, game: str) -> TextureImage:
    return load_texture(path) if os.path.isfile(path) else \
        load_texture_from_game(path, game)


def _upscale(rgba: np.ndarray, width: int, height: int) -> np.ndarray:
    if rgba.shape[1] == width and rgba.shape[0] == height:
        return rgba
    return np.asarray(Image.fromarray(rgba, "RGBA").resize(
        (width, height), Image.Resampling.BILINEAR), dtype=np.uint8)


def _save(rgba: np.ndarray, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    Image.fromarray(rgba, "RGBA").save(path)
    return path


def _alpha_viz(rgba: np.ndarray) -> np.ndarray:
    a = rgba[..., 3]
    out = np.empty_like(rgba)
    out[..., 0] = out[..., 1] = out[..., 2] = a
    out[..., 3] = 255
    return out


def _normal_viz(rgba: np.ndarray) -> np.ndarray:
    vec = rgba[..., :3].astype(np.float32) / 127.5 - 1.0
    if float(np.mean(vec[..., 2])) < -0.5:
        vec[..., 2] = 1.0
    vec /= np.maximum(np.linalg.norm(vec, axis=2, keepdims=True), 1e-6)
    out = np.empty_like(rgba)
    out[..., :3] = np.clip((vec * 0.5 + 0.5) * 255, 0, 255).astype(np.uint8)
    out[..., 3] = 255
    return out


def _difference(original: np.ndarray, optimized: np.ndarray):
    opt = _upscale(optimized, original.shape[1], original.shape[0])
    diff = np.abs(original[..., :3].astype(np.int16)
                  - opt[..., :3].astype(np.int16))
    colour = np.zeros_like(original)
    colour[..., 0] = np.clip(diff.max(axis=2) * 4, 0, 255)
    colour[..., 3] = 255
    alpha = np.abs(original[..., 3].astype(np.int16)
                   - opt[..., 3].astype(np.int16)).astype(np.uint8)
    alpha_img = np.zeros_like(original)
    alpha_img[..., 1] = np.clip(alpha * 4, 0, 255)
    alpha_img[..., 3] = 255
    return colour, alpha_img


def _metric_rows(metrics: dict) -> list[tuple[str, str]]:
    keys = [
        ("source_resolution", "Source resolution"),
        ("output_resolution", "Output resolution"),
        ("source_size", "Source bytes"),
        ("optimized_size", "Optimized bytes"),
        ("size_saving", "Size saving"),
        ("pixel_error", "Pixel error"),
        ("psnr", "PSNR"),
        ("ssim", "SSIM"),
        ("alpha_error", "Alpha error"),
        ("alpha_coverage_source", "Alpha coverage source"),
        ("alpha_coverage_optimized", "Alpha coverage optimized"),
        ("normal_angular_error", "Normal angular error"),
        ("mean_luminance_error", "Mean luminance error"),
        ("max_luminance_error", "Max luminance error"),
        ("estimated_vram_source", "Estimated VRAM source"),
        ("estimated_vram_optimized", "Estimated VRAM optimized"),
        ("estimated_vram_saving", "Estimated VRAM saving"),
    ]
    rows = []
    for key, label in keys:
        if key not in metrics:
            continue
        value = metrics[key]
        if isinstance(value, float):
            if key == "size_saving" or key.endswith("_saving"):
                value = f"{value * 100:.1f}%"
            else:
                value = f"{value:.5f}"
        elif isinstance(value, int) and key.endswith(("size", "vram_source",
                                                     "vram_optimized")):
            value = f"{value:,}"
        elif isinstance(value, list):
            value = " × ".join(str(v) for v in value)
        rows.append((label, str(value)))
    return rows


def build_texture_viewer(original_path: str, optimized_path: str, out_dir: str,
                         game: str = "", semantic: str | None = None,
                         text_regions: list[dict] | None = None,
                         open_browser: bool = False) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    original = _load(original_path, game)
    optimized = _load(optimized_path, game)
    semantic = semantic or classify(original)["semantic"]
    original_mips = load_texture_mips(original_path, game)
    optimized_mips = load_texture_mips(optimized_path, game)
    text_regions = text_regions or []
    text_report = (tex_text.compare_regions(original.rgba, optimized.rgba,
                                            text_regions)
                   if text_regions else None)
    metrics = tex_metrics.compare(
        original.rgba, optimized.rgba, semantic, text_regions,
        original.source_bytes, optimized.source_bytes,
        len(original_mips), len(optimized_mips), text_report)
    acceptance = tex_metrics.acceptance(metrics)
    metrics["status"] = acceptance["status"]
    metrics["acceptance"] = acceptance

    img_dir = os.path.join(out_dir, "images")
    original_png = _save(original.rgba, os.path.join(img_dir, "original.png"))
    optimized_native_png = _save(optimized.rgba,
                                 os.path.join(img_dir, "optimized_native.png"))
    optimized_png = _save(_upscale(optimized.rgba, original.width, original.height),
                          os.path.join(img_dir, "optimized_upscaled.png"))
    diff_png, alpha_diff_png = _difference(original.rgba, optimized.rgba)
    diff_png = _save(diff_png, os.path.join(img_dir, "difference.png"))
    alpha_diff_png = _save(alpha_diff_png,
                           os.path.join(img_dir, "alpha_difference.png"))
    alpha_original = _save(_alpha_viz(original.rgba),
                           os.path.join(img_dir, "alpha_original.png"))
    alpha_optimized = _save(_alpha_viz(_upscale(optimized.rgba, original.width,
                                                original.height)),
                            os.path.join(img_dir, "alpha_optimized.png"))
    normal_original = _save(_normal_viz(original.rgba),
                            os.path.join(img_dir, "normal_original.png"))
    normal_optimized = _save(_normal_viz(_upscale(optimized.rgba, original.width,
                                                  original.height)),
                             os.path.join(img_dir, "normal_optimized.png"))

    mip_original = []
    mip_optimized = []
    mip_dir = os.path.join(img_dir, "mips")
    for i, level in enumerate(original_mips):
        mip_original.append({
            "level": i, "width": level.width, "height": level.height,
            "path": os.path.relpath(
                _save(level.rgba, os.path.join(mip_dir, f"original_{i}.png")),
                out_dir).replace("\\", "/"),
        })
    for i, level in enumerate(optimized_mips):
        mip_optimized.append({
            "level": i, "width": level.width, "height": level.height,
            "path": os.path.relpath(
                _save(level.rgba, os.path.join(mip_dir, f"optimized_{i}.png")),
                out_dir).replace("\\", "/"),
        })

    text_cards = []
    if text_regions:
        text_dir = os.path.join(img_dir, "text")
        width, height = original.width, original.height
        opt_up = _upscale(optimized.rgba, width, height)
        for i, region in enumerate(text_regions):
            bbox = [int(round(v)) for v in region.get("bbox", [])]
            if len(bbox) != 4:
                continue
            x0, y0, x1, y1 = bbox
            x0 = max(0, min(width, x0)); x1 = max(x0 + 1, min(width, x1))
            y0 = max(0, min(height, y0)); y1 = max(y0 + 1, min(height, y1))
            src = original.rgba[y0:y1, x0:x1]
            opt = opt_up[y0:y1, x0:x1]
            src_png = _save(src, os.path.join(text_dir, f"region_{i}_source.png"))
            opt_png = _save(opt, os.path.join(text_dir, f"region_{i}_optimized.png"))
            info = next((r for r in (text_report or {}).get("regions", [])
                         if r.get("bbox") == region.get("bbox")), {})
            text_cards.append({
                "index": i,
                "text": region.get("text") or "",
                "bbox": [x0, y0, x1, y1],
                "source": os.path.relpath(src_png, out_dir).replace("\\", "/"),
                "optimized": os.path.relpath(opt_png, out_dir).replace("\\", "/"),
                "pixel_error": info.get("pixel_error"),
                "status": info.get("status", "unverified"),
                "source_text": info.get("source_text"),
                "optimized_text": info.get("optimized_text"),
            })

    payload = {
        "source": os.path.basename(original_path),
        "optimized": os.path.basename(optimized_path),
        "semantic": semantic,
        "source_info": original.to_dict(),
        "optimized_info": optimized.to_dict(),
        "metrics": metrics,
        "images": {
            "original": os.path.relpath(original_png, out_dir).replace("\\", "/"),
            "optimized": os.path.relpath(optimized_png, out_dir).replace("\\", "/"),
            "optimized_native": os.path.relpath(
                optimized_native_png, out_dir).replace("\\", "/"),
            "difference": os.path.relpath(diff_png, out_dir).replace("\\", "/"),
            "alpha_difference": os.path.relpath(
                alpha_diff_png, out_dir).replace("\\", "/"),
            "alpha_original": os.path.relpath(
                alpha_original, out_dir).replace("\\", "/"),
            "alpha_optimized": os.path.relpath(
                alpha_optimized, out_dir).replace("\\", "/"),
            "normal_original": os.path.relpath(
                normal_original, out_dir).replace("\\", "/"),
            "normal_optimized": os.path.relpath(
                normal_optimized, out_dir).replace("\\", "/"),
        },
        "mips": {"original": mip_original, "optimized": mip_optimized},
        "text": text_report,
        "text_cards": text_cards,
    }
    with open(os.path.join(out_dir, "texture_comparison.json"), "w",
              encoding="utf-8") as f:
        json.dump(payload, f, indent=2)
    index = os.path.join(out_dir, "index.html")
    with open(index, "w", encoding="utf-8") as f:
        f.write(_html(payload))
    result = {"viewer": os.path.abspath(index),
              "comparison": os.path.abspath(os.path.join(
                  out_dir, "texture_comparison.json")),
              "metrics": metrics, "semantic": semantic}
    if open_browser:
        webbrowser.open("file:///" + os.path.abspath(index).replace("\\", "/"))
    return result


def _safe(text: str) -> str:
    return html.escape(str(text), quote=True)


def _html(payload: dict) -> str:
    metrics = payload["metrics"]
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    rows = _metric_rows(metrics)
    metric_html = "\n".join(
        f"<tr><th>{_safe(label)}</th><td>{_safe(value)}</td></tr>"
        for label, value in rows)
    status = metrics.get("status", "unknown")
    cards = payload["text_cards"]
    text_html = "\n".join(
        f"<div class=\"text-card\"><h3>{_safe(card.get('text') or 'region')}</h3>"
        f"<div class=\"muted\">bbox {_safe(card['bbox'])} · "
        f"pixel error {_safe(card.get('pixel_error'))} · "
        f"status {_safe(card.get('status'))}</div>"
        f"<div class=\"side\"><figure><img src=\"{_safe(card['source'])}\">"
        f"<figcaption>Original</figcaption></figure>"
        f"<figure><img src=\"{_safe(card['optimized'])}\">"
        f"<figcaption>Optimized</figcaption></figure></div>"
        f"<div class=\"muted\">OCR: {_safe(card.get('source_text') or '—')} → "
        f"{_safe(card.get('optimized_text') or '—')}</div></div>"
        for card in cards)
    title = (f"Texture comparison — {os.path.basename(payload['source'])}")
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_safe(title)}</title>
<style>
:root {{ color-scheme: dark; --bg:#121417; --panel:#1a1e23; --line:#2c343d;
  --text:#e7edf3; --muted:#94a3b2; --accent:#63b3ed; --ok:#68d391; --bad:#fc8181; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text);
  font:14px/1.45 system-ui,Segoe UI,Roboto,sans-serif; }}
header {{ padding:18px 24px; border-bottom:1px solid var(--line);
  background:linear-gradient(180deg,#1a2027,#121417); }}
h1 {{ margin:0 0 8px; font-size:20px; }}
h2 {{ margin:0 0 10px; font-size:16px; }}
h3 {{ margin:0 0 6px; font-size:14px; }}
.muted {{ color:var(--muted); }}
.badges {{ display:flex; flex-wrap:wrap; gap:8px; margin-top:8px; }}
.badge {{ border:1px solid var(--line); background:var(--panel);
  border-radius:999px; padding:4px 10px; font-size:12px; }}
.badge.ok {{ border-color:#2f6f4e; color:var(--ok); }}
.badge.bad {{ border-color:#7a3b3b; color:var(--bad); }}
main {{ padding:18px 24px 40px; max-width:1500px; margin:0 auto; }}
.toolbar {{ display:flex; flex-wrap:wrap; gap:10px; margin-bottom:14px; }}
button {{ background:#232a32; color:var(--text); border:1px solid var(--line);
  border-radius:7px; padding:6px 10px; cursor:pointer; font:inherit; }}
button:hover {{ border-color:#4a5765; }}
button.active {{ background:#1d4f77; border-color:var(--accent); }}
.stage {{ background:#0b0d0f; border:1px solid var(--line); border-radius:12px;
  padding:12px; min-height:320px; }}
.side {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; }}
figure {{ margin:0; }}
figure img {{ width:100%; display:block; background:#0b0d0f;
  border-radius:8px; }}
figcaption {{ color:var(--muted); font-size:12px; margin-top:6px; }}
.slider-wrap {{ position:relative; max-width:100%; margin:0 auto; }}
.slider-wrap img {{ width:100%; display:block; border-radius:8px; }}
.slider-clip {{ position:absolute; inset:0; overflow:hidden;
  clip-path:inset(0 50% 0 0); border-right:2px solid var(--accent); }}
.slider-clip img {{ width:100%; height:100%; object-fit:contain; }}
input[type=range] {{ width:100%; margin-top:10px; accent-color:var(--accent); }}
.hidden {{ display:none !important; }}
.grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:18px;
  margin-top:18px; }}
.card {{ background:var(--panel); border:1px solid var(--line);
  border-radius:10px; padding:12px; }}
table {{ width:100%; border-collapse:collapse; }}
th,td {{ text-align:left; padding:5px 8px; border-bottom:1px solid var(--line);
  font-size:13px; }}
th {{ color:var(--muted); font-weight:500; }}
.text-card {{ border:1px solid var(--line); border-radius:10px;
  padding:10px; margin:10px 0; background:var(--panel); }}
.mip-toolbar {{ display:flex; flex-wrap:wrap; gap:8px; margin-bottom:12px; }}
@media (max-width:820px) {{ .side,.grid2 {{ grid-template-columns:1fr; }} }}
</style>
</head>
<body>
<header>
  <h1>{_safe(title)}</h1>
  <div class="muted">{_safe(payload['source'])} → {_safe(payload['optimized'])}
    · semantic: <b>{_safe(payload['semantic'])}</b></div>
  <div class="badges">
    <span class="badge">{payload['source_info']['width']}×{payload['source_info']['height']}
      → {payload['optimized_info']['width']}×{payload['optimized_info']['height']}</span>
    <span class="badge">pixel {_safe(metrics.get('pixel_error'))}</span>
    <span class="badge">SSIM {_safe(metrics.get('ssim'))}</span>
    <span class="badge">alpha {_safe(metrics.get('alpha_error'))}</span>
    <span class="badge">normal {_safe(metrics.get('normal_angular_error'))}</span>
    <span class="badge {'ok' if status == 'passed' else 'bad'}">status {_safe(status)}</span>
  </div>
</header>
<main>
  <div class="toolbar" id="modes"></div>
  <div class="stage">
    <div id="sidePanel" class="side">
      <figure><img id="origSide"><figcaption>Original</figcaption></figure>
      <figure><img id="optSide"><figcaption>Optimized (upscaled for comparison)</figcaption></figure>
    </div>
    <div id="sliderPanel" class="hidden">
      <div class="slider-wrap">
        <img id="sliderOpt">
        <div class="slider-clip" id="sliderClip"><img id="sliderOrig"></div>
      </div>
      <input id="slider" type="range" min="0" max="100" value="50">
      <div class="muted" style="text-align:center">Original ←→ Optimized</div>
    </div>
    <div id="diffPanel" class="hidden side">
      <figure><img id="diffImg"><figcaption id="diffCap"></figcaption></figure>
      <figure><img id="alphaDiffImg"><figcaption>Alpha difference (green)</figcaption></figure>
    </div>
    <div id="normalPanel" class="hidden side">
      <figure><img id="normalOrig"><figcaption>Original normals</figcaption></figure>
      <figure><img id="normalOpt"><figcaption>Optimized normals (upscaled)</figcaption></figure>
    </div>
    <div id="alphaPanel" class="hidden side">
      <figure><img id="alphaOrig"><figcaption>Original alpha</figcaption></figure>
      <figure><img id="alphaOpt"><figcaption>Optimized alpha (upscaled)</figcaption></figure>
    </div>
    <div id="mipPanel" class="hidden">
      <div class="mip-toolbar" id="mipButtons"></div>
      <div class="side">
        <figure><img id="mipOrig"><figcaption id="mipOrigCap"></figcaption></figure>
        <figure><img id="mipOpt"><figcaption id="mipOptCap"></figcaption></figure>
      </div>
    </div>
    <div id="textPanel" class="hidden">{text_html or '<p class="muted">No text regions supplied.</p>'}</div>
  </div>

  <div class="grid2">
    <section class="card"><h2>Metrics</h2><table>{metric_html}</table></section>
    <section class="card"><h2>Files</h2>
      <p><a href="texture_comparison.json">texture_comparison.json</a></p>
      <p class="muted">Source SHA256:
        <code>{_safe(payload['source_info'].get('source_sha256'))}</code></p>
      <p class="muted">Optimized SHA256:
        <code>{_safe(payload['optimized_info'].get('source_sha256'))}</code></p>
      <p class="muted">Difference: red = colour error, green = alpha error.</p>
    </section>
  </div>
</main>
<script>
const DATA = {data};
const MODES = ["side", "slider", "difference", "normal", "alpha", "mips", "text"];
let currentMode = "side";
let currentMip = 0;

function el(id) {{ return document.getElementById(id); }}
function hideAll() {{
  ["sidePanel","sliderPanel","diffPanel","normalPanel","alphaPanel",
   "mipPanel","textPanel"].forEach(id => el(id).classList.add("hidden"));
}}
function buildModes() {{
  const names = {{side:"Side by side", slider:"Slider", difference:"Difference",
    normal:"Normals", alpha:"Alpha", mips:"Mip levels", text:"Text regions"}};
  MODES.forEach(mode => {{
    const b = document.createElement("button");
    b.textContent = names[mode];
    b.dataset.mode = mode;
    b.onclick = () => {{ currentMode = mode; render(); }};
    el("modes").appendChild(b);
  }});
}}
function buildMips() {{
  const max = Math.max(DATA.mips.original.length, DATA.mips.optimized.length);
  for (let i = 0; i < max; i++) {{
    const b = document.createElement("button");
    b.textContent = "mip " + i;
    b.dataset.mip = i;
    b.onclick = () => {{ currentMip = i; render(); }};
    el("mipButtons").appendChild(b);
  }}
}}
function renderMips() {{
  const o = DATA.mips.original[currentMip];
  const p = DATA.mips.optimized[currentMip];
  el("mipOrig").src = o ? o.path : "";
  el("mipOpt").src = p ? p.path : "";
  el("mipOrigCap").textContent = o ? ("Original mip " + currentMip + " — "
    + o.width + "×" + o.height) : "Original mip " + currentMip + " not present";
  el("mipOptCap").textContent = p ? ("Optimized mip " + currentMip + " — "
    + p.width + "×" + p.height) : "Optimized mip " + currentMip + " not present";
  document.querySelectorAll("[data-mip]").forEach(b =>
    b.classList.toggle("active", Number(b.dataset.mip) === currentMip));
}}
function render() {{
  document.querySelectorAll("[data-mode]").forEach(b =>
    b.classList.toggle("active", b.dataset.mode === currentMode));
  hideAll();
  const img = DATA.images;
  if (currentMode === "side") {{
    el("origSide").src = img.original;
    el("optSide").src = img.optimized;
    el("sidePanel").classList.remove("hidden");
  }} else if (currentMode === "slider") {{
    el("sliderOrig").src = img.original;
    el("sliderOpt").src = img.optimized;
    el("sliderPanel").classList.remove("hidden");
    updateSlider();
  }} else if (currentMode === "difference") {{
    el("diffImg").src = img.difference;
    el("alphaDiffImg").src = img.alpha_difference;
    el("diffCap").textContent = "Colour difference (red); alpha difference on the right";
    el("diffPanel").classList.remove("hidden");
  }} else if (currentMode === "normal") {{
    el("normalOrig").src = img.normal_original;
    el("normalOpt").src = img.normal_optimized;
    el("normalPanel").classList.remove("hidden");
  }} else if (currentMode === "alpha") {{
    el("alphaOrig").src = img.alpha_original;
    el("alphaOpt").src = img.alpha_optimized;
    el("alphaPanel").classList.remove("hidden");
  }} else if (currentMode === "mips") {{
    renderMips();
    el("mipPanel").classList.remove("hidden");
  }} else if (currentMode === "text") {{
    el("textPanel").classList.remove("hidden");
  }}
}}
function updateSlider() {{
  const v = Number(el("slider").value);
  el("sliderClip").style.clipPath = "inset(0 " + (100 - v) + "% 0 0)";
}}
el("slider").addEventListener("input", updateSlider);
buildModes();
buildMips();
render();
</script>
</body>
</html>
"""
