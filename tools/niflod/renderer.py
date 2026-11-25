"""Small dependency-light software renderer for comparison views.

It is not a game-accurate renderer: it exists so the agent and the user can
judge silhouette, normals, UVs and material boundaries without Blender. Fixed
cameras match the spec (front/back/left/right/top/3-4 and three gameplay
distances). DDS textures are read from loose files or BSA archives when a game
folder is available; otherwise flat material colours are used.
"""

from __future__ import annotations

import math
import os
import sys

import numpy as np
from PIL import Image, ImageDraw

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import dds as dds_mod  # noqa: E402
import gamefs  # noqa: E402

from .model import Model  # noqa: E402

VIEWS = {
    "front": {"kind": "ortho", "dir": (0.0, -1.0, 0.0)},
    "back": {"kind": "ortho", "dir": (0.0, 1.0, 0.0)},
    "left": {"kind": "ortho", "dir": (-1.0, 0.0, 0.0)},
    "right": {"kind": "ortho", "dir": (1.0, 0.0, 0.0)},
    "top": {"kind": "ortho", "dir": (0.0, 0.0, 1.0)},
    "three_quarter": {"kind": "ortho", "dir": (-1.0, -1.0, 0.55)},
    "gameplay_close": {"kind": "persp", "dir": (-0.55, -1.0, 0.28), "distance": 1.35},
    "gameplay_medium": {"kind": "persp", "dir": (-0.55, -1.0, 0.20), "distance": 2.8},
    "gameplay_distant": {"kind": "persp", "dir": (-0.55, -1.0, 0.12), "distance": 6.5},
}

DEFAULT_VIEWS = ("front", "back", "left", "right", "top", "three_quarter",
                 "gameplay_close", "gameplay_medium", "gameplay_distant")


def _normalize(v):
    v = np.asarray(v, dtype=np.float64)
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-20 else v


class TextureProvider:
    def __init__(self, game: str = "", quiet: bool = True):
        self.game = game
        self.quiet = quiet
        self._fs = None
        self._cache: dict[str, np.ndarray | None] = {}

    def _files(self):
        if self._fs is None and self.game and os.path.isdir(self.game):
            self._fs = gamefs.GameFiles(self.game, quiet=self.quiet)
        return self._fs

    def get(self, path: str | None):
        if not path:
            return None
        key = path.replace("\\", "/").lower()
        if key in self._cache:
            return self._cache[key]
        image = None
        fs = self._files()
        if fs is not None:
            try:
                src = fs.read_texture_source(key)
                if src is not None:
                    img = dds_mod.decode_bytes(src.read(), key)
                    image = np.frombuffer(bytes(img.rgba), dtype=np.uint8)
                    image = image.reshape(img.height, img.width, 4).copy()
            except Exception:  # noqa: BLE001 - a missing texture must not stop render
                image = None
        self._cache[key] = image
        return image


def _look_at(eye, target, up):
    eye = np.asarray(eye, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    up = np.asarray(up, dtype=np.float64)
    f = _normalize(target - eye)
    s = _normalize(np.cross(f, up))
    u = np.cross(s, f)
    view = np.eye(4)
    view[0, :3] = s
    view[1, :3] = u
    view[2, :3] = -f
    view[0, 3] = -float(np.dot(s, eye))
    view[1, 3] = -float(np.dot(u, eye))
    view[2, 3] = float(np.dot(f, eye))
    return view


def _camera(model: Model, view_name: str, size: int, spec: dict | None = None):
    spec = spec or VIEWS[view_name]
    lo, hi = model.bounds()
    center = (lo + hi) * 0.5
    diag = max(float(np.linalg.norm(hi - lo)), 1e-9)
    direction = _normalize(spec["dir"])
    up = (np.array((0.0, 0.0, 1.0)) if view_name != "top"
          else np.array((0.0, 1.0, 0.0)))
    if abs(direction[2]) > 0.98:
        up = np.array((0.0, 1.0, 0.0))
    distance = diag * (float(spec.get("distance", 3.0)))
    eye = center + direction * max(distance, diag * 0.5)
    view = _look_at(eye, center, up)

    # Fit the world bounding box in camera space.
    corners = np.array([[x, y, z, 1.0] for x in (lo[0], hi[0])
                        for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
    cam = (view @ corners.T).T[:, :3]
    if spec["kind"] == "ortho":
        extent_x = max(float(cam[:, 0].max() - cam[:, 0].min()), 1e-9)
        extent_y = max(float(cam[:, 1].max() - cam[:, 1].min()), 1e-9)
        scale = 0.92 * size / max(extent_x, extent_y)
        cx = (cam[:, 0].min() + cam[:, 0].max()) * 0.5
        cy = (cam[:, 1].min() + cam[:, 1].max()) * 0.5
        return {"kind": "ortho", "view": view, "scale": scale,
                "cx": cx, "cy": cy, "size": size, "eye": eye}
    # Perspective: auto-fit using the projected extent of the bbox.
    z = np.maximum(-cam[:, 2], diag * 1e-4)
    ratio = max(float(np.max(np.abs(cam[:, 0]) / z)),
                float(np.max(np.abs(cam[:, 1]) / z)), 1e-6)
    scale = 0.92 * (size * 0.5) / ratio
    return {"kind": "persp", "view": view, "scale": scale, "size": size,
            "eye": eye}


def _project(camera, world):
    world = np.asarray(world, dtype=np.float64)
    hom = np.concatenate([world, np.ones((world.shape[0], 1))], axis=1)
    cam = (camera["view"] @ hom.T).T[:, :3]
    depth = -cam[:, 2]
    size = camera["size"]
    if camera["kind"] == "ortho":
        sx = size * 0.5 + (cam[:, 0] - camera["cx"]) * camera["scale"]
        sy = size * 0.5 - (cam[:, 1] - camera["cy"]) * camera["scale"]
    else:
        safe = np.maximum(depth, 1e-9)
        sx = size * 0.5 + (cam[:, 0] / safe) * camera["scale"]
        sy = size * 0.5 - (cam[:, 1] / safe) * camera["scale"]
    return np.stack([sx, sy, depth], axis=1)


def _material_colour(material):
    c = material.color if material.color else (1.0, 1.0, 1.0)
    if material.unlit and not any(material.emissive):
        c = material.emissive or c
    return np.array((c[0], c[1], c[2], 1.0), dtype=np.float32)


def _tri_shade(mesh, ti, bary, uvs, normals, colors, material, texture):
    """Return RGBA for one triangle's covered pixels (flattened)."""
    if normals is not None:
        n = (normals[0] * bary[0, :, None] + normals[1] * bary[1, :, None]
             + normals[2] * bary[2, :, None])
        n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
    else:
        n = None
    if material.unlit:
        light = np.ones((bary.shape[1],), dtype=np.float32)
    else:
        if n is None:
            light = np.full((bary.shape[1],), 0.75, dtype=np.float32)
        else:
            light_dir = _normalize((-0.35, -0.55, 0.75))
            light = 0.42 + 0.58 * np.clip(n @ light_dir, 0.0, 1.0)
    base = _material_colour(material)
    if texture is not None and uvs is not None:
        u = uvs[0, 0] * bary[0] + uvs[1, 0] * bary[1] + uvs[2, 0] * bary[2]
        v = uvs[0, 1] * bary[0] + uvs[1, 1] * bary[1] + uvs[2, 1] * bary[2]
        h, w = texture.shape[:2]
        xi = np.clip((u % 1.0) * (w - 1), 0, w - 1).astype(np.int32)
        yi = np.clip((v % 1.0) * (h - 1), 0, h - 1).astype(np.int32)
        tex = texture[yi, xi].astype(np.float32) / 255.0
        rgb = tex[:, :3] * base[:3]
        alpha = tex[:, 3] * base[3] * float(material.alpha)
    else:
        rgb = np.broadcast_to(base[:3], (bary.shape[1], 3)).copy()
        if material.unlit:
            rgb[:] = np.array(material.emissive or material.color, dtype=np.float32)
        alpha = np.full((bary.shape[1],), base[3] * float(material.alpha),
                        dtype=np.float32)
    if colors is not None:
        col = (colors[0] * bary[0, :, None] + colors[1] * bary[1, :, None]
               + colors[2] * bary[2, :, None])
        rgb = rgb * col[:, :3]
        alpha = alpha * col[:, 3]
    rgb = rgb * light[:, None]
    return np.concatenate([np.clip(rgb, 0, 1), np.clip(alpha, 0, 1)[:, None]],
                          axis=1)


def camera_for(model: Model, view: str = "three_quarter", size: int = 512,
               view_spec: dict | None = None) -> dict:
    """Build a camera for ``model`` so a caller can reuse it for comparisons."""
    if view not in VIEWS and view_spec is None:
        raise ValueError(f"unknown view {view!r}")
    return _camera(model, view, size, spec=view_spec)


def render(model: Model, view: str = "three_quarter", size: int = 512,
           mode: str = "shaded", textures: TextureProvider | None = None,
           background=(0.10, 0.11, 0.13, 1.0), view_spec: dict | None = None,
           camera: dict | None = None):
    """Render one view. Returns dict with rgba/depth/coverage/normals.

    ``camera`` pins the exact camera of another render.  Before/after previews
    must pass the same camera; auto-fitting each variant independently moves
    the frame and invalidates visual comparison.
    """
    if view not in VIEWS and view_spec is None:
        raise ValueError(f"unknown view {view!r}")
    if camera is None:
        camera = _camera(model, view, size, spec=view_spec)
    image = np.empty((size, size, 4), dtype=np.float32)
    image[:] = np.asarray(background, dtype=np.float32)
    depth = np.full((size, size), np.inf, dtype=np.float32)
    normal_buf = np.zeros((size, size, 3), dtype=np.float32)
    coverage = np.zeros((size, size), dtype=bool)

    texture_cache: dict[str, np.ndarray | None] = {}
    transparent: list[tuple] = []
    base_mode = "shaded" if mode == "wireframe" else mode
    want_texture = base_mode == "shaded"
    draw_mode = base_mode

    for mesh in model.meshes:
        if mesh.triangle_count == 0:
            continue
        material = model.materials[mesh.material] if model.materials else None
        if material is None:
            continue
        pos_local = mesh.positions
        hom = np.concatenate([pos_local, np.ones((pos_local.shape[0], 1))], axis=1)
        world = (mesh.transform @ hom.T).T[:, :3]
        proj = _project(camera, world)
        tex = None
        if want_texture and textures is not None:
            key = (material.texture or "").lower()
            if key not in texture_cache:
                texture_cache[key] = textures.get(key)
            tex = texture_cache[key]
        uv = mesh.uvs
        nrm = mesh.normals
        col = mesh.colors
        blend = bool(material.alpha_blend)
        order = np.argsort(-proj[mesh.triangles, 2].mean(axis=1)) if blend else None
        triangles = mesh.triangles[order] if order is not None else mesh.triangles
        for ti in triangles:
            tri = np.asarray(ti, dtype=np.int64)
            points = proj[tri]
            if not np.isfinite(points).all():
                continue
            if points[:, 2].min() <= 1e-9:
                continue
            if blend:
                transparent.append((mesh, tri, points, material, tex, uv, nrm,
                                    col, camera))
            else:
                _draw_triangle(image, depth, normal_buf, coverage, points, mesh,
                               tri, material, tex, uv, nrm, col, draw_mode,
                               camera)

    # Back-to-front blended pass, no depth writes; still depth-tested against
    # opaque geometry.
    for mesh, tri, points, material, tex, uv, nrm, col, camera in sorted(
            transparent, key=lambda item: -float(item[2][:, 2].mean())):
        _draw_triangle(image, depth, normal_buf, coverage, points, mesh, tri,
                       material, tex, uv, nrm, col, draw_mode, camera,
                       blend=True, write_depth=False)

    rgba = (np.clip(image, 0, 1) * 255.0 + 0.5).astype(np.uint8)
    if mode == "silhouette":
        rgba[coverage] = (255, 255, 255, 255)
        rgba[~coverage] = (0, 0, 0, 255)
    elif mode == "wireframe":
        pil = Image.fromarray(rgba, "RGBA")
        draw = ImageDraw.Draw(pil, "RGBA")
        for mesh in model.meshes:
            if mesh.triangle_count == 0:
                continue
            hom = np.concatenate([mesh.positions,
                                  np.ones((mesh.vertex_count, 1))], axis=1)
            world = (mesh.transform @ hom.T).T[:, :3]
            proj = _project(camera, world)
            for tri in mesh.triangles:
                p = proj[tri]
                if not np.isfinite(p).all() or p[:, 2].min() <= 1e-9:
                    continue
                draw.line([(float(p[0, 0]), float(p[0, 1])),
                           (float(p[1, 0]), float(p[1, 1])),
                           (float(p[2, 0]), float(p[2, 1])),
                           (float(p[0, 0]), float(p[0, 1]))],
                          fill=(230, 235, 240, 58), width=1)
        rgba = np.asarray(pil)
    return {"rgba": rgba, "depth": depth, "coverage": coverage,
            "normals": normal_buf, "camera": camera}


def _draw_triangle(image, depth, normal_buf, coverage, points, mesh, tri,
                   material, tex, uv, nrm, col, mode, camera,
                   blend=False, write_depth=True):
    size = image.shape[0]
    x, y, z = points[:, 0], points[:, 1], points[:, 2]
    minx = max(int(math.floor(x.min())), 0)
    maxx = min(int(math.ceil(x.max())), size - 1)
    miny = max(int(math.floor(y.min())), 0)
    maxy = min(int(math.ceil(y.max())), size - 1)
    if minx > maxx or miny > maxy:
        return
    denom = ((y[1] - y[2]) * (x[0] - x[2])
             + (x[2] - x[1]) * (y[0] - y[2]))
    if abs(denom) < 1e-12:
        return
    if denom < 0:
        x = x[[0, 2, 1]]
        y = y[[0, 2, 1]]
        z = z[[0, 2, 1]]
        tri = tri[[0, 2, 1]]
        denom = -denom
    xs = np.arange(minx, maxx + 1, dtype=np.float64) + 0.5
    ys = np.arange(miny, maxy + 1, dtype=np.float64) + 0.5
    X, Y = np.meshgrid(xs, ys)
    w0 = ((y[1] - y[2]) * (X - x[2]) + (x[2] - x[1]) * (Y - y[2])) / denom
    w1 = ((y[2] - y[0]) * (X - x[2]) + (x[0] - x[2]) * (Y - y[2])) / denom
    w2 = 1.0 - w0 - w1
    inside = (w0 >= -1e-7) & (w1 >= -1e-7) & (w2 >= -1e-7)
    if not inside.any():
        return
    zz = w0 * z[0] + w1 * z[1] + w2 * z[2]
    local_d = depth[miny:maxy + 1, minx:maxx + 1]
    local_img = image[miny:maxy + 1, minx:maxx + 1]
    local_cov = coverage[miny:maxy + 1, minx:maxx + 1]
    local_n = normal_buf[miny:maxy + 1, minx:maxx + 1]
    mask = inside & (zz < local_d + 1e-7)
    if not mask.any():
        return
    flat_idx = np.flatnonzero(mask)
    bary = np.stack([w0[mask], w1[mask], w2[mask]], axis=0)
    uv3 = uv[tri] if uv is not None else None
    nrm3 = nrm[tri] if nrm is not None else None
    col3 = col[tri] if col is not None else None

    if mode == "silhouette":
        rgba = np.ones((flat_idx.size, 4), dtype=np.float32)
        alpha = np.ones(flat_idx.size, dtype=np.float32)
    elif mode == "normals":
        n = (nrm3[0] * bary[0, :, None] + nrm3[1] * bary[1, :, None]
             + nrm3[2] * bary[2, :, None]) if nrm3 is not None else np.tile(
                 (0.0, 0.0, 1.0), (flat_idx.size, 1))
        n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
        rgba = np.concatenate([n * 0.5 + 0.5,
                               np.ones((flat_idx.size, 1))], axis=1)
        alpha = np.ones(flat_idx.size, dtype=np.float32)
    elif mode == "uv":
        if uv3 is not None:
            u = uv3[0, 0] * bary[0] + uv3[1, 0] * bary[1] + uv3[2, 0] * bary[2]
            v = uv3[0, 1] * bary[0] + uv3[1, 1] * bary[1] + uv3[2, 1] * bary[2]
            rgba = np.stack([u % 1.0, v % 1.0, np.zeros_like(u),
                             np.ones_like(u)], axis=1)
        else:
            rgba = np.zeros((flat_idx.size, 4))
        alpha = np.ones(flat_idx.size, dtype=np.float32)
    elif mode == "material_ids":
        rng = np.random.default_rng(1234 + int(mesh.material))
        colour = rng.random(3) * 0.7 + 0.3
        rgba = np.concatenate([
            np.broadcast_to(colour, (flat_idx.size, 3)),
            np.ones((flat_idx.size, 1))], axis=1)
        alpha = np.ones(flat_idx.size, dtype=np.float32)
    else:
        rgba = _tri_shade(mesh, 0, bary, uv3, nrm3, col3, material, tex)
        alpha = rgba[:, 3]
        if material.alpha_test:
            alpha = np.where(alpha >= material.alpha_threshold / 255.0, 1.0, 0.0)

    # Cutout textures must also punch holes in normals/UV/material/silhouette
    # views, otherwise silhouette metrics over-count foliage and signs.
    if (material.alpha_test and mode != "shaded"
            and tex is not None and uv3 is not None):
        shade_alpha = _tri_shade(mesh, 0, bary, uv3, nrm3, col3,
                                 material, tex)[:, 3]
        alpha = np.where(shade_alpha >= material.alpha_threshold / 255.0,
                         1.0, 0.0)

    if material.alpha_test:
        # Alpha-test cutout: never depth-write transparent fragments.
        keep = alpha > 1e-4
        if not keep.any():
            return
        flat_idx = flat_idx[keep]
        rgba = rgba[keep]
        alpha = alpha[keep]
        bary = bary[:, keep]
        if not np.any(keep):
            return
    rows = flat_idx // (maxx - minx + 1)
    cols = flat_idx % (maxx - minx + 1)

    if blend:
        dst = local_img[rows, cols]
        src_a = alpha[:, None]
        local_img[rows, cols, :3] = (rgba[:, :3] * src_a
                                     + dst[:, :3] * (1.0 - src_a))
        local_img[rows, cols, 3] = src_a[:, 0] + dst[:, 3] * (1.0 - src_a[:, 0])
        usability = alpha > 0.02
        local_cov[rows[usability], cols[usability]] = True
        if nrm3 is not None and usability.any():
            n = (nrm3[0] * bary[0, :, None] + nrm3[1] * bary[1, :, None]
                 + nrm3[2] * bary[2, :, None])
            n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
            local_n[rows[usability], cols[usability]] = n[usability]
    else:
        local_img[rows, cols] = rgba
        local_cov[rows, cols] = alpha > 0.02
        if write_depth:
            local_d[rows, cols] = zz.reshape(-1)[flat_idx]
        if nrm3 is not None:
            n = (nrm3[0] * bary[0, :, None] + nrm3[1] * bary[1, :, None]
                 + nrm3[2] * bary[2, :, None])
            n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-9)
            local_n[rows, cols] = n


def save_png(render_result: dict, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    Image.fromarray(render_result["rgba"], "RGBA").save(path)
    return path


def difference(a: dict, b: dict) -> dict:
    """Original | optimized | difference, with silhouette XOR in red."""
    ga = a["rgba"].astype(np.int16)
    gb = b["rgba"].astype(np.int16)
    diff = np.abs(ga[..., :3] - gb[..., :3]).max(axis=2)
    rgb = np.full(diff.shape + (3,), 20, dtype=np.uint8)
    rgb[..., 0] = np.clip(20 + diff * 3, 0, 255)
    rgb[..., 1] = np.clip(20 + diff, 0, 255)
    rgb[..., 2] = np.clip(20 + diff, 0, 255)
    xor = a["coverage"] ^ b["coverage"]
    rgb[xor] = (255, 32, 32)
    alpha = np.full(diff.shape, 255, dtype=np.uint8)
    return {"rgba": np.concatenate([rgb, alpha[..., None]], axis=2),
            "coverage": xor, "diff": diff}


def contact_sheet(paths: list[str], labels: list[str], out_path: str,
                  cols: int = 3) -> str:
    images = [Image.open(p).convert("RGB") for p in paths]
    if not images:
        return out_path
    w, h = images[0].size
    rows = (len(images) + cols - 1) // cols
    sheet = Image.new("RGB", (w * cols, h * rows), (20, 22, 25))
    draw = ImageDraw.Draw(sheet)
    for i, (img, label) in enumerate(zip(images, labels)):
        x = (i % cols) * w
        y = (i // cols) * h
        sheet.paste(img, (x, y))
        draw.rectangle([x, y, x + w - 1, y + 18], fill=(0, 0, 0))
        draw.text((x + 4, y + 2), label, fill=(255, 255, 255))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    sheet.save(out_path)
    return out_path


def render_views(model: Model, out_dir: str, views=DEFAULT_VIEWS,
                 size: int = 384, mode: str = "shaded",
                 textures: TextureProvider | None = None,
                 cameras: dict | None = None) -> dict:
    os.makedirs(out_dir, exist_ok=True)
    result = {}
    for view in views:
        res = render(model, view, size=size, mode=mode, textures=textures,
                     camera=(cameras or {}).get(view))
        path = os.path.join(out_dir, f"{view}_{mode}.png")
        save_png(res, path)
        result[view] = {"path": path, "coverage": res["coverage"],
                        "render": res}
    return result
