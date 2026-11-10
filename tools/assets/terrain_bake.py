#!/usr/bin/env python3
"""Bake the multi-layer LAND textures of one exterior cell into a .t3x.

Gamebryo draws terrain from four base textures (``BTXT``, one per cell
quadrant) plus up to six alpha layers per quadrant.  A layer is a normal
tiled ground texture; the alpha layer carries a 17x17 opacity grid.  The 3DS
has no cheap multi-texture terrain shader in the fixed pipeline (normal maps
already occupy texture unit 1), so the whole cell is composited offline into
one texture that the ordinary F3M renderer can draw:

    base quadrant texture, tiled
      -> alpha layer 0 (if any) over it
      -> ... alpha layers in record order
      -> vertex colour (VCLR) modulation

The result is a single ``textures/terrain/<gx>_<gy>.t3x`` per cell.  At the
default 512x512 this is about 170 KiB with mipmaps, which fits the near-cell
ring budget far better than four tiled quadrant textures and keeps roads,
sand and dirt exactly where the original puts them.

The raster is top-down and follows the cell's world axes: image row 0 is the
southern edge (low Y), column 0 the western edge.  ``F3M`` UVs are stored as
``(x / 32, y / 32)`` so the existing V flip in ``f3m.write_f3m`` maps them to
the same texels.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import convert_textures
import dds
import esm as esm_mod

DEFAULT_SIZE = 512
DEFAULT_TILING = 2.0          # textures per quadrant (Fallout.ini: 2.0)
DEFAULT_TEXTURE_SIZE = 128    # source tiles do not need more at 512 output
ALPHA_GRID = 17
TERRAIN_DIR = "textures/terrain"


class TerrainTile:
    """A decoded, downscaled, repeatable terrain texture."""

    __slots__ = ("path", "width", "height", "rgba", "source_format")

    def __init__(self, path: str, width: int, height: int, rgba: bytearray,
                 source_format: str = ""):
        self.path = path
        self.width = width
        self.height = height
        self.rgba = rgba
        self.source_format = source_format


class TileCache:
    """Decode each LTEX texture once for a whole world conversion."""

    def __init__(self, game, max_side: int = DEFAULT_TEXTURE_SIZE):
        self.game = game
        self.max_side = max_side
        self.tiles: dict[str, TerrainTile | None] = {}
        self.failed: list[str] = []

    def xml_key(self, path: str | None) -> str:
        return (path or "").replace("\\", "/").lower()

    def tile(self, path: str | None) -> TerrainTile | None:
        key = self.xml_key(path)
        if not key:
            return None
        if key in self.tiles:
            return self.tiles[key]
        tile = None
        try:
            source = self.game.read_texture_source(path)
            if source is not None:
                image = dds.decode_bytes(source.read(), source.path)
                width, height = convert_textures.target_size(
                    image.width, image.height, self.max_side)
                rgba = convert_textures.resize_rgba(
                    image.rgba, image.width, image.height, width, height)
                tile = TerrainTile(key, width, height, rgba,
                                   image.src_format)
        except Exception as exc:  # keep the bake usable with partial assets
            self.failed.append(f"{key}: {type(exc).__name__}: {exc}")
        if tile is None and key not in self.failed:
            self.failed.append(f"{key}: not found")
        self.tiles[key] = tile
        return tile


def _quadrant(u: float, v: float) -> tuple[int, float, float]:
    """Return (quadrant, local u, local v) for cell-local 0..1 coordinates."""
    qx = 0 if u < 0.5 else 1
    qy = 0 if v < 0.5 else 1
    return qx + qy * 2, u * 2.0 - qx, v * 2.0 - qy


def _sample_repeat(tile: TerrainTile, u: float, v: float):
    """Bilinear sample with wrapping (u/v may exceed 1)."""
    w = tile.width
    h = tile.height
    fx = (u - int(u)) * w - 0.5
    fy = (v - int(v)) * h - 0.5
    x0 = int(fx)
    y0 = int(fy)
    tx = fx - x0
    ty = fy - y0
    x0 %= w
    x1 = (x0 + 1) % w
    y0 %= h
    y1 = (y0 + 1) % h
    data = tile.rgba
    o00 = (y0 * w + x0) * 4
    o10 = (y0 * w + x1) * 4
    o01 = (y1 * w + x0) * 4
    o11 = (y1 * w + x1) * 4
    w00 = (1.0 - tx) * (1.0 - ty)
    w10 = tx * (1.0 - ty)
    w01 = (1.0 - tx) * ty
    w11 = tx * ty
    r = data[o00] * w00 + data[o10] * w10 + data[o01] * w01 + data[o11] * w11
    g = (data[o00 + 1] * w00 + data[o10 + 1] * w10 +
         data[o01 + 1] * w01 + data[o11 + 1] * w11)
    b = (data[o00 + 2] * w00 + data[o10 + 2] * w10 +
         data[o01 + 2] * w01 + data[o11 + 2] * w11)
    return r, g, b


def _alpha_grid(points) -> list[float]:
    """17x17 opacity grid from VTXT (x, y, opacity) entries."""
    grid = [0.0] * (ALPHA_GRID * ALPHA_GRID)
    for x, y, opacity in points or ():
        if 0 <= x < ALPHA_GRID and 0 <= y < ALPHA_GRID:
            # Clamp, but keep the engine's 0..1 range; values above one show
            # up in hand-edited mods and should not over-brighten.
            grid[y * ALPHA_GRID + x] = max(0.0, min(1.0, float(opacity)))
    return grid


def _bilinear_grid(grid: list[float], x: float, y: float) -> float:
    """Clamped bilinear sample of a 17x17 scalar grid at 0..16 coordinates."""
    if x < 0.0:
        x = 0.0
    elif x > 16.0:
        x = 16.0
    if y < 0.0:
        y = 0.0
    elif y > 16.0:
        y = 16.0
    x0 = int(x)
    y0 = int(y)
    x1 = min(16, x0 + 1)
    y1 = min(16, y0 + 1)
    tx = x - x0
    ty = y - y0
    a = grid[y0 * ALPHA_GRID + x0]
    b = grid[y0 * ALPHA_GRID + x1]
    c = grid[y1 * ALPHA_GRID + x0]
    d = grid[y1 * ALPHA_GRID + x1]
    return (a * (1.0 - tx) + b * tx) * (1.0 - ty) + \
           (c * (1.0 - tx) + d * tx) * ty


def _bilinear_color(colors, x: float, y: float):
    """Clamped bilinear VCLR sample at 0..32 grid coordinates."""
    x = max(0.0, min(32.0, x))
    y = max(0.0, min(32.0, y))
    x0 = int(x)
    y0 = int(y)
    x1 = min(32, x0 + 1)
    y1 = min(32, y0 + 1)
    tx = x - x0
    ty = y - y0
    def at(ix, iy):
        return colors[iy * 33 + ix]
    a = at(x0, y0)
    b = at(x1, y0)
    c = at(x0, y1)
    d = at(x1, y1)
    return tuple(
        (a[k] * (1.0 - tx) + b[k] * tx) * (1.0 - ty) +
        (c[k] * (1.0 - tx) + d[k] * tx) * ty
        for k in range(3))


def composite(land, cache: TileCache, size: int = DEFAULT_SIZE,
              tiling: float = DEFAULT_TILING,
              use_vertex_colors: bool = True) -> dict:
    """Composite the cell's LAND layers into an RGBA8 top-down raster."""
    size = max(16, int(size))
    tiling = max(0.01, float(tiling))

    base: list[TerrainTile | None] = [None, None, None, None]
    for layer in land.base_layers:
        if base[layer.quadrant] is None:
            base[layer.quadrant] = cache.tile(layer.texture)
    # A record without BTXT for some quadrant (hand-edited files) uses the
    # first available base texture instead of a hard black hole.
    fallback = next((tile for tile in base if tile is not None), None)

    alpha: list[list[tuple[TerrainTile, list[float]]]] = \
        [[], [], [], []]
    for layer in land.alpha_layers:
        tile = cache.tile(layer.texture)
        if tile is None:
            continue
        grid = _alpha_grid(layer.points)
        if not any(grid):
            continue
        alpha[layer.quadrant].append((tile, grid))

    colors = land.colors if (use_vertex_colors and land.colors) else None
    out = bytearray(size * size * 4)
    missing = 0
    for py in range(size):
        v = (py + 0.5) / size
        for px in range(size):
            u = (px + 0.5) / size
            quadrant, lu, lv = _quadrant(u, v)
            tile = base[quadrant] or fallback
            if tile is None:
                r = g = b = 128.0
                missing += 1
            else:
                r, g, b = _sample_repeat(tile, lu * tiling, lv * tiling)
            layers = alpha[quadrant]
            if layers:
                gu = lu * 16.0
                gv = lv * 16.0
                for layer_tile, grid in layers:
                    opacity = _bilinear_grid(grid, gu, gv)
                    if opacity <= 0.0:
                        continue
                    if opacity > 1.0:
                        opacity = 1.0
                    lr, lg, lb = _sample_repeat(
                        layer_tile, lu * tiling, lv * tiling)
                    inv = 1.0 - opacity
                    r = r * inv + lr * opacity
                    g = g * inv + lg * opacity
                    b = b * inv + lb * opacity
            if colors is not None:
                cr, cg, cb = _bilinear_color(colors, u * 32.0, v * 32.0)
                r = r * cr / 255.0
                g = g * cg / 255.0
                b = b * cb / 255.0
            o = (py * size + px) * 4
            out[o] = int(max(0.0, min(255.0, r + 0.5)))
            out[o + 1] = int(max(0.0, min(255.0, g + 0.5)))
            out[o + 2] = int(max(0.0, min(255.0, b + 0.5)))
            out[o + 3] = 255

    return {
        "width": size,
        "height": size,
        "rgba": out,
        "base_layers": sum(1 for tile in base if tile is not None),
        "alpha_layers": sum(len(layers) for layers in alpha),
        "vertex_colors": colors is not None,
        "missing_base_pixels": missing,
    }


def write_t3x(rgba: bytes, width: int, height: int, path: str,
              fmt: str = "auto-etc1", mipmaps: bool = True,
              keep_tga: bool = False, tex3ds: str | None = None) -> dict:
    """TGA -> tex3ds for an in-memory RGBA image."""
    if tex3ds is None:
        tex3ds = convert_textures.find_tex3ds()
    has_alpha = convert_textures.image_has_alpha(rgba)
    fmt = convert_textures.select_format(fmt, has_alpha)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="fnvland-") as td:
        tga = os.path.join(td, "land.tga")
        convert_textures.write_tga(tga, rgba, width, height)
        cmd = [tex3ds, "-f", fmt]
        if mipmaps:
            cmd += ["-m", "box"]
        cmd += ["-z", "auto", "-o", path, tga]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"tex3ds failed for {path}:\n{proc.stdout}\n{proc.stderr}")
        if keep_tga:
            import shutil
            shutil.copyfile(
                tga, os.path.splitext(path)[0] + ".tga")
    return {
        "output": path.replace("\\", "/"),
        "output_size": os.path.getsize(path),
        "format": fmt,
        "has_alpha": has_alpha,
        "gpu_bytes": convert_textures._gpu_size(
            width, height, fmt, mipmaps, has_alpha=has_alpha),
        "width": width,
        "height": height,
    }


def terrain_key(cell) -> str:
    if getattr(cell, "has_grid", False):
        return f"{cell.grid_x}_{cell.grid_y}"
    return f"0x{cell.form_id:08X}"


def bake_land_texture(esm, game, land, cell, out_dir: str,
                      size: int = DEFAULT_SIZE,
                      tiling: float = DEFAULT_TILING,
                      texture_size: int = DEFAULT_TEXTURE_SIZE,
                      cache: TileCache | None = None,
                      rebuild: bool = False,
                      keep_tga: bool = False,
                      fmt: str = "auto-etc1") -> dict:
    """Bake ``land`` into ``<out>/textures/terrain/<cell>.t3x``.

    Returns a report dict with ``texture`` (relative path used by F3M),
    ``output_size``, ``gpu_bytes`` and layer counters.  ``texture`` is
    ``None`` if the record has no usable base texture.
    """
    if cache is None:
        cache = TileCache(game, texture_size)
    key = terrain_key(cell)
    rel = f"{TERRAIN_DIR}/{key}.t3x"
    full = os.path.join(out_dir, *rel.split("/"))
    base = composite(land, cache, size=size, tiling=tiling)
    info = {
        "texture": None,
        "path": full.replace("\\", "/"),
        "key": key,
        "size": size,
        "tiling": tiling,
        "base_layers": base["base_layers"],
        "alpha_layers": base["alpha_layers"],
        "vertex_colors": base["vertex_colors"],
        "missing_base_pixels": base["missing_base_pixels"],
        "layers": [
            {"quadrant": layer.quadrant, "texture_id": layer.texture_id,
             "texture": layer.texture, "kind": "base"}
            for layer in land.base_layers
        ] + [
            {"quadrant": layer.quadrant, "texture_id": layer.texture_id,
             "texture": layer.texture, "kind": "alpha",
             "points": len(layer.points or ())}
            for layer in land.alpha_layers
        ],
    }
    if base["base_layers"] == 0 or not land.base_layers:
        info["reason"] = "no base terrain textures"
        return info
    if not rebuild and os.path.isfile(full):
        info.update({
            "texture": rel,
            "output_size": os.path.getsize(full),
            "gpu_bytes": convert_textures._gpu_size(
                size, size, convert_textures.select_format(fmt, False), True,
                has_alpha=False),
            "cached": True,
        })
        return info
    written = write_t3x(base["rgba"], size, size, full, fmt=fmt,
                        keep_tga=keep_tga)
    info.update({
        "texture": rel,
        "output_size": written["output_size"],
        "gpu_bytes": written["gpu_bytes"],
        "cached": False,
    })
    return info
