"""Static HTML comparison viewer for original vs optimized NIF.

No external JS/CSS and no OpenGL context: every view is rendered by the same
software renderer used for metrics, then packed into one portable HTML page with
side-by-side, slider, difference, wireframe, normals, UV, material-ID and
silhouette modes. This makes the result easy to inspect on any machine.
"""

from __future__ import annotations

import html
import json
import os
import webbrowser

from .importer import import_nif
from .model import Model, sha256_file
from .metrics import metrics_report, render_metrics
from .renderer import (DEFAULT_VIEWS, TextureProvider, difference, render,
                       render_views, save_png)
from .validator import ValidationLimits, nif_health, validate, validate_exported

MODES = ("shaded", "wireframe", "normals", "uv", "material_ids", "silhouette")


def _load_model(path: str, game: str = "") -> Model:
    if path.lower().endswith(".npz"):
        model = Model.load_npz(path)
        if game:
            model.game = game
        return model
    return import_nif(path, game=game)


def _safe(text: str) -> str:
    return html.escape(str(text), quote=True)


def _metric_rows(metrics: dict) -> list[tuple[str, str, str]]:
    def fmt(value, digits=4):
        if isinstance(value, float):
            return f"{value:.{digits}f}"
        return str(value)

    keys = [
        ("triangles_before", "Triangles before"),
        ("triangles_after", "Triangles after"),
        ("triangle_reduction", "Triangle reduction"),
        ("vertices_before", "Vertices before"),
        ("vertices_after", "Vertices after"),
        ("silhouette_error", "Silhouette error"),
        ("normal_error", "Normal error"),
        ("uv_error", "UV error"),
        ("bounding_box_error", "Bounding box error"),
        ("material_changes", "Material changes"),
        ("texture_changes", "Texture changes"),
        ("hole_edges_delta", "New hole edges"),
        ("new_uv_seams", "New UV seams"),
        ("draw_calls_estimate", "Draw calls estimate"),
        ("vertex_buffer_bytes_before", "Vertex buffer before"),
        ("vertex_buffer_bytes_after", "Vertex buffer after"),
    ]
    rows = []
    for key, label in keys:
        if key not in metrics:
            continue
        value = metrics[key]
        if key == "triangle_reduction" and isinstance(value, float):
            value = f"{value * 100:.1f}%"
        elif key.endswith("_bytes") and isinstance(value, int):
            value = f"{value:,} B"
        rows.append((label, fmt(value), key))
    return rows


def _build_single(original_path: str, optimized_path: str, out_dir: str,
                  game: str = "", views=DEFAULT_VIEWS, size: int = 512,
                  modes=MODES, open_browser: bool = False) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    original = _load_model(original_path, game)
    optimized = _load_model(optimized_path, game)
    game_root = game or optimized.game or original.game
    textures = TextureProvider(game_root)

    original_renders = render_views(
        original, os.path.join(out_dir, "images", "original"), views,
        size=size, mode="shaded", textures=textures)
    optimized_renders = render_views(
        optimized, os.path.join(out_dir, "images", "optimized"), views,
        size=size, mode="shaded", textures=textures)

    metrics = metrics_report(original, optimized)
    metrics.update(render_metrics(original_renders, optimized_renders))

    images: dict[str, dict[str, dict]] = {}
    for view in views:
        images[view] = {}
        # Shaded is already rendered.
        images[view]["shaded"] = {
            "original": original_renders[view]["path"],
            "optimized": optimized_renders[view]["path"],
            "difference": None,
        }
        diff = difference(original_renders[view]["render"],
                          optimized_renders[view]["render"])
        diff_path = os.path.join(out_dir, "images", "difference",
                                 f"{view}_difference.png")
        save_png(diff, diff_path)
        images[view]["shaded"]["difference"] = diff_path
        for mode in modes:
            if mode == "shaded":
                continue
            o = render(original, view, size=size, mode=mode, textures=textures)
            n = render(optimized, view, size=size, mode=mode, textures=textures)
            o_path = os.path.join(out_dir, "images", "original",
                                  f"{view}_{mode}.png")
            n_path = os.path.join(out_dir, "images", "optimized",
                                  f"{view}_{mode}.png")
            save_png(o, o_path)
            save_png(n, n_path)
            images[view][mode] = {"original": o_path, "optimized": n_path,
                                  "difference": None}

    limits = ValidationLimits()
    validation = validate(original, optimized, metrics, limits=limits,
                          exported_path=(None if optimized_path.lower().endswith(".npz")
                                         else optimized_path),
                          source_path=original_path)
    health_original = nif_health(original_path)
    health_optimized = (nif_health(optimized_path)
                        if optimized_path.lower().endswith(".nif") else None)

    for view in images:
        for mode in images[view]:
            for key in ("original", "optimized", "difference"):
                value = images[view][mode][key]
                if value:
                    images[view][mode][key] = os.path.relpath(
                        value, out_dir).replace("\\", "/")

    payload = {
        "asset": os.path.basename(original_path),
        "optimized": os.path.basename(optimized_path),
        "source_sha256": sha256_file(original_path),
        "output_sha256": (sha256_file(optimized_path)
                          if os.path.isfile(optimized_path) else ""),
        "views": list(views),
        "modes": list(modes),
        "images": images,
        "metrics": metrics,
        "validation": validation,
        "health_original": health_original,
        "health_optimized": health_optimized,
    }
    with open(os.path.join(out_dir, "comparison.json"), "w",
              encoding="utf-8") as f:
        json.dump(payload, f, indent=2)

    index = os.path.join(out_dir, "index.html")
    with open(index, "w", encoding="utf-8") as f:
        f.write(_html(payload, images, metrics, validation,
                      original_path, optimized_path))
    result = {"viewer": os.path.abspath(index), "comparison": os.path.abspath(
        os.path.join(out_dir, "comparison.json")), "metrics": metrics,
        "validation": validation}
    if open_browser:
        webbrowser.open("file:///" + os.path.abspath(index).replace("\\", "/"))
    return result


def _slug(text: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "_"
                   for ch in str(text).lower())
    return safe.strip("_") or "model"


def build_viewer(original_path: str, optimized_path: str, out_dir: str,
                 game: str = "", views=DEFAULT_VIEWS, size: int = 512,
                 modes=MODES, open_browser: bool = False,
                 variants=None) -> dict:
    """Build one comparison page, or a multi-model gallery when variants exist.

    ``variants`` is a list of ``(label, path)`` pairs or
    ``{"label": ..., "path": ...}`` dicts. The first optimized model is always
    included, so the selector shows every LOD/candidate plus "optimized".
    """
    normalized = []
    if variants:
        for item in variants:
            if isinstance(item, dict):
                label = item.get("label") or item.get("name") or "variant"
                path = item.get("path") or item.get("model")
            else:
                label, path = item
            if path:
                normalized.append((str(label), str(path)))
    if not normalized:
        return _build_single(original_path, optimized_path, out_dir, game,
                             views, size, modes, open_browser)

    entries = [("optimized", optimized_path)] + normalized
    results = []
    used = set()
    for label, path in entries:
        slug = _slug(label)
        base = slug
        n = 2
        while slug in used:
            slug = f"{base}_{n}"
            n += 1
        used.add(slug)
        sub_dir = os.path.join(out_dir, "models", slug)
        result = _build_single(original_path, path, sub_dir, game, views,
                               size, modes, open_browser=False)
        results.append({"label": label, "slug": slug, "path": path,
                        "dir": sub_dir, "viewer": result["viewer"],
                        "comparison": result["comparison"],
                        "metrics": result["metrics"],
                        "validation": result["validation"]})
    summary = {
        "asset": os.path.basename(original_path),
        "source": os.path.abspath(original_path),
        "variants": [{
            "label": item["label"], "slug": item["slug"],
            "path": os.path.abspath(item["path"]),
            "viewer": os.path.relpath(item["viewer"], out_dir).replace("\\", "/"),
            "metrics": item["metrics"],
            "validation": item["validation"],
        } for item in results],
        "views": list(views), "modes": list(modes),
    }
    with open(os.path.join(out_dir, "comparison.json"), "w",
              encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    index = os.path.join(out_dir, "index.html")
    with open(index, "w", encoding="utf-8") as f:
        f.write(_gallery_html(summary, results, out_dir))
    if open_browser:
        webbrowser.open("file:///" + os.path.abspath(index).replace("\\", "/"))
    return {"viewer": os.path.abspath(index),
            "comparison": os.path.abspath(os.path.join(out_dir,
                                                       "comparison.json")),
            "variants": summary["variants"],
            "metrics": results[0]["metrics"],
            "validation": results[0]["validation"]}


def _gallery_html(summary: dict, results: list[dict], out_dir: str) -> str:
    first_view = summary["views"][0] if summary["views"] else "three_quarter"
    cards = []
    for i, item in enumerate(results):
        metrics = item["metrics"]
        status = item["validation"].get("status", "unknown")
        thumb = os.path.join(item["dir"], "images", "optimized",
                             f"{first_view}_shaded.png")
        if not os.path.isfile(thumb):
            thumb = os.path.join(item["dir"], "images", "original",
                                 f"{first_view}_shaded.png")
        thumb_rel = os.path.relpath(thumb, out_dir).replace("\\", "/")
        viewer_rel = os.path.relpath(item["viewer"], out_dir).replace("\\", "/")
        reduction = metrics.get("triangle_reduction", 0.0)
        reduction_text = (f"{reduction * 100:.1f}%"
                          if isinstance(reduction, float) else "—")
        cards.append({
            "index": i,
            "label": item["label"],
            "viewer": viewer_rel,
            "thumb": thumb_rel,
            "triangles": metrics.get("triangles_after", "—"),
            "triangles_before": metrics.get("triangles_before", "—"),
            "reduction": reduction_text,
            "silhouette": metrics.get("silhouette_error", "—"),
            "normal": metrics.get("normal_error", "—"),
            "uv": metrics.get("uv_error", "—"),
            "status": status,
        })
    cards_json = json.dumps(cards, ensure_ascii=False).replace("</", "<\\/")
    # Use the first variant as the initial iframe.
    first = cards[0]["viewer"] if cards else ""
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>NIF model gallery — {_safe(os.path.basename(summary['asset']))}</title>
<style>
:root {{ color-scheme:dark; --bg:#121417; --panel:#1a1e23; --line:#2c343d;
  --text:#e7edf3; --muted:#94a3b2; --accent:#63b3ed; --ok:#68d391; --bad:#fc8181; }}
* {{ box-sizing:border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text);
  font:14px/1.45 system-ui,Segoe UI,Roboto,sans-serif; display:flex;
  flex-direction:column; height:100vh; }}
header {{ padding:14px 20px; border-bottom:1px solid var(--line);
  background:linear-gradient(180deg,#1a2027,#121417); }}
h1 {{ margin:0 0 4px; font-size:18px; }}
.muted {{ color:var(--muted); font-size:12px; }}
main {{ display:grid; grid-template-columns:300px 1fr; flex:1; min-height:0; }}
aside {{ border-right:1px solid var(--line); padding:12px; overflow:auto;
  background:#15191e; }}
.card {{ border:1px solid var(--line); border-radius:10px; padding:8px;
  margin-bottom:10px; cursor:pointer; background:var(--panel); }}
.card:hover {{ border-color:#4a5765; }}
.card.active {{ border-color:var(--accent); box-shadow:0 0 0 1px var(--accent); }}
.card img {{ width:100%; border-radius:6px; display:block; background:#0b0d0f; }}
.card .title {{ font-weight:600; margin-top:6px; }}
.card .row {{ display:flex; justify-content:space-between; gap:6px;
  color:var(--muted); font-size:12px; }}
.badge {{ border:1px solid var(--line); border-radius:999px; padding:1px 7px;
  font-size:11px; }}
.badge.ok {{ color:var(--ok); border-color:#2f6f4e; }}
.badge.bad {{ color:var(--bad); border-color:#7a3b3b; }}
iframe {{ width:100%; height:100%; border:0; background:#0b0d0f; }}
.toolbar {{ display:flex; gap:8px; align-items:center; padding:10px 20px;
  border-bottom:1px solid var(--line); background:#15191e; }}
button {{ background:#232a32; color:var(--text); border:1px solid var(--line);
  border-radius:7px; padding:6px 10px; cursor:pointer; }}
a {{ color:var(--accent); }}
</style>
</head>
<body>
<header>
  <h1>NIF model gallery — {_safe(os.path.basename(summary['asset']))}</h1>
  <div class="muted">Choose a model on the left. Each card compares the source
    against that LOD/candidate; views and modes are inside the selected viewer.</div>
</header>
<div class="toolbar">
  <button id="openButton">Open selected in new tab</button>
  <span class="muted" id="currentLabel"></span>
</div>
<main>
  <aside id="list"></aside>
  <iframe id="frame" src="{_safe(first)}"></iframe>
</main>
<script>
const CARDS = {cards_json};
let current = 0;
function el(id) {{ return document.getElementById(id); }}
function select(i) {{
  current = i;
  const card = CARDS[i];
  el("frame").src = card.viewer;
  el("currentLabel").textContent = card.label + " · "
    + card.triangles_before + " → " + card.triangles + " tris · "
    + card.reduction + " reduction · " + card.status;
  document.querySelectorAll(".card").forEach((node, j) =>
    node.classList.toggle("active", j === i));
}}
function build() {{
  const list = el("list");
  CARDS.forEach((card, i) => {{
    const node = document.createElement("div");
    node.className = "card";
    const ok = card.status === "passed";
    node.innerHTML = `<img src="${{card.thumb}}" alt="${{card.label}}">
      <div class="title">${{card.label}}</div>
      <div class="row"><span>${{card.triangles_before}} → ${{card.triangles}} tris</span>
        <span class="badge ${{ok ? "ok" : "bad"}}">${{card.status}}</span></div>
      <div class="row"><span>red ${{card.reduction}}</span><span>sil ${{card.silhouette}}</span></div>
      <div class="row"><span>nrm ${{card.normal}}</span><span>UV ${{card.uv}}</span></div>`;
    node.onclick = () => select(i);
    list.appendChild(node);
  }});
  el("openButton").onclick = () => window.open(CARDS[current].viewer, "_blank");
  select(0);
}}
build();
</script>
</body>
</html>
"""


def _html(payload: dict, images: dict, metrics: dict, validation: dict,
          original_path: str, optimized_path: str) -> str:
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    rows = _metric_rows(metrics)
    metric_html = "\n".join(
        f"<tr><th>{_safe(label)}</th><td>{_safe(value)}</td></tr>"
        for label, value, _key in rows)
    checks_html = "\n".join(
        f"<tr class=\"{'ok' if c.get('ok') else 'fail'}\">"
        f"<td>{_safe(c.get('name', ''))}</td>"
        f"<td>{_safe(c.get('value', ''))}</td>"
        f"<td>{_safe(c.get('limit', ''))}</td></tr>"
        for c in validation.get("checks", []))
    errors = validation.get("errors") or []
    if not errors and validation.get("status") == "failed":
        errors = [f"{name}: failed check"
                  for name in (validation.get("failed") or [])]
    errors_html = ("<ul>" + "".join(f"<li>{_safe(e)}</li>" for e in errors)
                   + "</ul>" if errors else
                   "<p class=\"muted\">No errors.</p>")
    warnings = validation.get("warnings") or []
    warnings_html = ("<ul>" + "".join(f"<li>{_safe(w)}</li>"
                                      for w in warnings) + "</ul>"
                     if warnings else
                     ("<p class=\"muted\">No warnings.</p>"
                      if validation.get("status") != "failed" else
                      "<p class=\"muted\">No warnings; validation failed "
                      "(see errors).</p>"))
    status = validation.get("status", "unknown")
    triangles = (f"{metrics.get('triangles_before', '?')} → "
                 f"{metrics.get('triangles_after', '?')}")
    reduction = metrics.get("triangle_reduction", 0.0)
    reduction_text = f"{reduction * 100:.1f}%" if isinstance(reduction, float) else "?"
    title = f"NIF comparison — {os.path.basename(original_path)}"
    return f"""<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_safe(title)}</title>
<style>
:root {{ color-scheme: dark; --bg:#121417; --panel:#1a1e23; --line:#2c343d;
  --text:#e7edf3; --muted:#94a3b2; --accent:#63b3ed; --ok:#68d391; --bad:#fc8181; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; background:var(--bg); color:var(--text);
  font:14px/1.45 system-ui,Segoe UI,Roboto,sans-serif; }}
header {{ padding:18px 24px; border-bottom:1px solid var(--line);
  background:linear-gradient(180deg,#1a2027,#121417); }}
h1 {{ margin:0 0 8px; font-size:20px; }}
h2 {{ margin:0 0 10px; font-size:16px; }}
.muted {{ color:var(--muted); }}
.badges {{ display:flex; flex-wrap:wrap; gap:8px; margin-top:8px; }}
.badge {{ border:1px solid var(--line); background:var(--panel);
  border-radius:999px; padding:4px 10px; font-size:12px; }}
.badge.ok {{ border-color:#2f6f4e; color:var(--ok); }}
.badge.bad {{ border-color:#7a3b3b; color:var(--bad); }}
main {{ padding:18px 24px 40px; max-width:1500px; margin:0 auto; }}
.toolbar {{ display:flex; flex-wrap:wrap; gap:18px; margin-bottom:14px; }}
.group {{ background:var(--panel); border:1px solid var(--line);
  border-radius:10px; padding:8px 10px; }}
.group .label {{ color:var(--muted); font-size:11px; text-transform:uppercase;
  letter-spacing:.08em; margin-bottom:6px; }}
button {{ background:#232a32; color:var(--text); border:1px solid var(--line);
  border-radius:7px; padding:6px 10px; cursor:pointer; font:inherit; }}
button:hover {{ border-color:#4a5765; }}
button.active {{ background:#1d4f77; border-color:var(--accent); }}
.stage {{ background:#0b0d0f; border:1px solid var(--line); border-radius:12px;
  padding:12px; min-height:360px; }}
.side {{ display:grid; grid-template-columns:1fr 1fr; gap:12px; }}
figure {{ margin:0; }}
figure img {{ width:100%; display:block; background:#0b0d0f;
  border-radius:8px; image-rendering:auto; }}
figcaption {{ color:var(--muted); font-size:12px; margin-top:6px; }}
.slider-wrap {{ position:relative; max-width:100%; margin:0 auto;
  user-select:none; touch-action:none; }}
.slider-wrap img {{ width:100%; display:block; border-radius:8px; }}
.slider-clip {{ position:absolute; inset:0; overflow:hidden;
  clip-path:inset(0 50% 0 0); border-right:2px solid var(--accent); }}
.slider-clip img {{ width:100%; height:100%; object-fit:contain; }}
input[type=range] {{ width:100%; margin-top:10px; accent-color:var(--accent); }}
.hidden {{ display:none !important; }}
.stats {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr));
  gap:12px; margin:18px 0; }}
.card {{ background:var(--panel); border:1px solid var(--line);
  border-radius:10px; padding:12px; }}
.card .big {{ font-size:22px; font-weight:650; }}
.card .muted {{ font-size:12px; }}
.grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:18px; }}
table {{ width:100%; border-collapse:collapse; }}
th,td {{ text-align:left; padding:5px 8px; border-bottom:1px solid var(--line);
  font-size:13px; }}
th {{ color:var(--muted); font-weight:500; }}
tr.ok td:first-child {{ color:var(--ok); }}
tr.fail td:first-child {{ color:var(--bad); }}
code {{ background:#0d1116; padding:2px 5px; border-radius:4px; }}
a {{ color:var(--accent); }}
@media (max-width:820px) {{ .side,.grid2 {{ grid-template-columns:1fr; }} }}
</style>
</head>
<body>
<header>
  <h1>{_safe(title)}</h1>
  <div class="muted">{_safe(original_path)} → {_safe(optimized_path)}</div>
  <div class="badges">
    <span class="badge">triangles {_safe(triangles)}</span>
    <span class="badge">reduction {_safe(reduction_text)}</span>
    <span class="badge {'ok' if status == 'passed' else 'bad'}">validation {_safe(status)}</span>
    <span class="badge">silhouette {_safe(metrics.get('silhouette_error', '—'))}</span>
    <span class="badge">normal {_safe(metrics.get('normal_error', '—'))}</span>
    <span class="badge">UV {_safe(metrics.get('uv_error', '—'))}</span>
  </div>
</header>
<main>
  <div class="toolbar">
    <div class="group"><div class="label">View</div><div id="views"></div></div>
    <div class="group"><div class="label">Mode</div><div id="modes"></div></div>
  </div>
  <div class="stage">
    <div id="sidePanel" class="side">
      <figure><img id="origSide" alt="original"><figcaption id="origCap"></figcaption></figure>
      <figure><img id="optSide" alt="optimized"><figcaption id="optCap"></figcaption></figure>
    </div>
    <div id="sliderPanel" class="hidden">
      <div class="slider-wrap">
        <img id="sliderOpt" alt="optimized">
        <div class="slider-clip" id="sliderClip"><img id="sliderOrig" alt="original"></div>
      </div>
      <input id="slider" type="range" min="0" max="100" value="50">
      <div class="muted" style="text-align:center">Original ←→ Optimized</div>
    </div>
    <div id="diffPanel" class="hidden">
      <figure><img id="diffImg" alt="difference">
        <figcaption>Difference: red = silhouette XOR, brightness = colour difference</figcaption></figure>
    </div>
  </div>

  <div class="stats">
    <div class="card"><div class="muted">Triangles</div><div class="big">{_safe(triangles)}</div></div>
    <div class="card"><div class="muted">Reduction</div><div class="big">{_safe(reduction_text)}</div></div>
    <div class="card"><div class="muted">Silhouette error</div><div class="big">{_safe(metrics.get('silhouette_error', '—'))}</div></div>
    <div class="card"><div class="muted">Normal error</div><div class="big">{_safe(metrics.get('normal_error', '—'))}</div></div>
    <div class="card"><div class="muted">UV error</div><div class="big">{_safe(metrics.get('uv_error', '—'))}</div></div>
    <div class="card"><div class="muted">BBox error</div><div class="big">{_safe(metrics.get('bounding_box_error', '—'))}</div></div>
  </div>

  <div class="grid2">
    <section class="card">
      <h2>Metrics</h2>
      <table>{metric_html}</table>
    </section>
    <section class="card">
      <h2>Validation</h2>
      <table><tr><th>Check</th><th>Value</th><th>Limit</th></tr>{checks_html}</table>
      <h2 style="margin-top:16px">Errors</h2>
      {errors_html}
      <h2 style="margin-top:16px">Warnings</h2>
      {warnings_html}
    </section>
  </div>

  <section class="card" style="margin-top:18px">
    <h2>Files</h2>
    <p><a href="comparison.json">comparison.json</a></p>
    <p class="muted">Source SHA256: <code>{_safe(payload.get('source_sha256', ''))}</code></p>
    <p class="muted">Output SHA256: <code>{_safe(payload.get('output_sha256', ''))}</code></p>
    <p class="muted">Use ←/→ to switch views, 1–8 to switch modes.</p>
  </section>
</main>
<script>
const DATA = {data};
const MODE_LABELS = {{
  shaded: "Shaded", wireframe: "Wireframe", normals: "Normals",
  uv: "UV", material_ids: "Material IDs", silhouette: "Silhouette",
  slider: "Slider", difference: "Difference"
}};
let currentView = DATA.views.includes("three_quarter")
  ? "three_quarter" : DATA.views[0];
let currentMode = "shaded";

function el(id) {{ return document.getElementById(id); }}
function modeLabel(mode) {{ return MODE_LABELS[mode] || mode; }}

function buildButtons() {{
  const views = el("views");
  DATA.views.forEach((view, i) => {{
    const b = document.createElement("button");
    b.textContent = view;
    b.dataset.view = view;
    b.onclick = () => {{ currentView = view; render(); }};
    views.appendChild(b);
    if (view === currentView) b.classList.add("active");
  }});
  const modes = el("modes");
  const list = [...DATA.modes, "slider", "difference"];
  list.forEach((mode, i) => {{
    const b = document.createElement("button");
    b.textContent = modeLabel(mode);
    b.dataset.mode = mode;
    b.onclick = () => {{ currentMode = mode; render(); }};
    modes.appendChild(b);
    if (mode === "shaded") b.classList.add("active");
  }});
}}

function updateSlider() {{
  const slider = el("slider");
  el("sliderClip").style.clipPath =
    "inset(0 " + (100 - Number(slider.value)) + "% 0 0)";
}}

function render() {{
  document.querySelectorAll("[data-view]").forEach(b =>
    b.classList.toggle("active", b.dataset.view === currentView));
  document.querySelectorAll("[data-mode]").forEach(b =>
    b.classList.toggle("active", b.dataset.mode === currentMode));

  const view = DATA.images[currentView] || {{}};
  const modeKey = (currentMode === "difference" || currentMode === "slider")
    ? "shaded" : currentMode;
  const entry = view[modeKey] || view["shaded"];
  if (!entry) return;

  el("sidePanel").classList.add("hidden");
  el("sliderPanel").classList.add("hidden");
  el("diffPanel").classList.add("hidden");

  const label = currentView + " / " + modeLabel(currentMode);
  if (currentMode === "difference") {{
    el("diffImg").src = entry.difference;
    el("diffPanel").classList.remove("hidden");
  }} else if (currentMode === "slider") {{
    el("sliderOrig").src = entry.original;
    el("sliderOpt").src = entry.optimized;
    el("sliderPanel").classList.remove("hidden");
    updateSlider();
  }} else {{
    el("origSide").src = entry.original;
    el("optSide").src = entry.optimized;
    el("origCap").textContent = "Original — " + label;
    el("optCap").textContent = "Optimized — " + label;
    el("sidePanel").classList.remove("hidden");
  }}
}}

document.addEventListener("keydown", (e) => {{
  if (e.key === "ArrowRight" || e.key === "ArrowLeft") {{
    const i = DATA.views.indexOf(currentView);
    const n = DATA.views.length;
    currentView = DATA.views[(i + (e.key === "ArrowRight" ? 1 : n - 1)) % n];
    render();
  }}
  const n = Number(e.key);
  const list = [...DATA.modes, "slider", "difference"];
  if (n >= 1 && n <= list.length) {{
    currentMode = list[n - 1];
    render();
  }}
}});

el("slider").addEventListener("input", updateSlider);
buildButtons();
render();
</script>
</body>
</html>
"""
