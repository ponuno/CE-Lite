#!/usr/bin/env python3
"""Build the small runtime UI atlases from Fallout: New Vegas data.

The 3DS UI needs two things that the procedural placeholder font cannot
provide: the real Pip-Boy / HUD typefaces and the original HUD sprites.  Both
ship inside ``Fallout - Textures2.bsa`` as bitmap fonts (``.fnt`` + a 4-bit
DDS atlas) and DXT3/DXT5 textures.

This tool is deliberately offline and deterministic:

    py -3.13 tools/ui/build_ui_assets.py \
        --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru"

It writes two generated C files next to ``platform/fnvload``:

    ui_font_data.c   Monofonto + Fixedsys glyph metrics and 8-bit alpha atlases
    ui_icon_data.c   8-bit alpha atlas with the HUD / Pip-Boy icon rectangles

The generated files are committed because the normal build must not depend on
the retail game being present.  ``--check`` regenerates in memory and compares
against the committed files, so CI can catch drift.

Font record layout (``.fnt`` v1, 256 records at 0x118, 56 bytes each)::

    float width;                 // +0  hitbox width (unused here)
    float kerning_left;          // +4
    float kerning_right;         // +8
    float ascent;                // +12
    float u1;                    // +16 unused
    float tl_u, tl_v;            // +20
    float tr_u, tr_v;            // +28
    float bl_u, bl_v;            // +36
    float br_u, br_v;            // +44
    float advance;               // +52

Only the UV rectangle and advance are needed once the atlas is pre-scaled.
Vertical placement is derived from the atlas rectangle, with a descender
allowance for the handful of glyphs that dip below the baseline.
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import sys
import tempfile

from pathlib import Path

try:
    import numpy as np
except Exception as exc:  # pragma: no cover - build tooling requires numpy
    raise SystemExit(f"error: numpy is required ({exc})")

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "assets"))

import bsa  # noqa: E402
import dds  # noqa: E402

FNT_HEADER = 0x118
FNT_GLYPH_SIZE = 56
FIRST_CHAR = 32
LAST_CHAR = 126
GLYPH_COUNT = LAST_CHAR - FIRST_CHAR + 1

FONT_SCALE = 0.5          # fonts are authored for a 960px-high UI
HUD_FONT = "monofonto_large"
PIP_FONT = "fixedsys_comp_uniform_width"
DESCENDERS = set("gjpqy,;()[]{}")

ICON_ATLAS_SIZE = 256
ICON_PAD = 1


# ---------------------------------------------------------------------------
# Source access


def game_data_dir(game: str) -> Path:
    p = Path(game)
    if p.name.lower() == "data":
        return p
    data = p / "Data"
    if data.is_dir():
        return data
    raise SystemExit(f"error: {p} does not look like a Fallout: New Vegas install")


def open_textures(data_dir: Path) -> bsa.Bsa:
    path = data_dir / "Fallout - Textures2.bsa"
    if not path.is_file():
        raise SystemExit(f"error: missing {path}")
    return bsa.open_cached(str(path))


# ---------------------------------------------------------------------------
# Font conversion


def decode_font_dds(data: bytes) -> np.ndarray:
    """Decode the A4R4G4B4 font atlas to a uint8 alpha image."""
    if len(data) < 128 or data[:4] != b"DDS ":
        raise ValueError("font atlas is not a DDS file")
    height, width = struct.unpack_from("<II", data, 12)
    bits = struct.unpack_from("<I", data, 88)[0]
    if bits != 16:
        raise ValueError(f"unsupported font atlas depth {bits}")
    a_mask = struct.unpack_from("<I", data, 104)[0]
    if a_mask != 0xF000:
        raise ValueError(f"unexpected font atlas alpha mask {a_mask:#x}")
    payload = np.frombuffer(data, dtype="<u2", offset=128,
                            count=width * height).reshape(height, width)
    alpha = ((payload >> 12) & 0x0F).astype(np.uint16) * 17
    return alpha.astype(np.uint8)


def area_downsample(image: np.ndarray, scale: float) -> np.ndarray:
    """Area-average a uint8 image.  The source is already antialiased, so a
    box filter keeps the stroke weight instead of ringing like a bilinear
    resize."""
    if scale >= 0.999:
        return image.copy()
    h, w = image.shape
    out_w = max(1, int(round(w * scale)))
    out_h = max(1, int(round(h * scale)))
    src = image.astype(np.float32)
    # Integrate exactly over each destination pixel's source footprint.
    ys = np.linspace(0, h, out_h + 1)
    xs = np.linspace(0, w, out_w + 1)
    out = np.empty((out_h, out_w), np.float32)
    for oy in range(out_h):
        y0, y1 = ys[oy], ys[oy + 1]
        for ox in range(out_w):
            x0, x1 = xs[ox], xs[ox + 1]
            xa, xb = int(np.floor(x0)), int(np.ceil(x1))
            ya, yb = int(np.floor(y0)), int(np.ceil(y1))
            block = src[ya:yb, xa:xb]
            if block.size == 0:
                out[oy, ox] = 0
                continue
            wy = np.clip(np.minimum(y1, np.arange(ya, yb) + 1) -
                         np.maximum(y0, np.arange(ya, yb)), 0, None)
            wx = np.clip(np.minimum(x1, np.arange(xa, xb) + 1) -
                         np.maximum(x0, np.arange(xa, xb)), 0, None)
            weight = wy[:, None] * wx[None, :]
            total = weight.sum()
            out[oy, ox] = (block * weight).sum() / total if total else 0
    return np.clip(out + 0.5, 0, 255).astype(np.uint8)


class Glyph:
    __slots__ = ("x", "y", "w", "h", "advance", "bearing")

    def __init__(self, x, y, w, h, advance, bearing):
        self.x, self.y, self.w, self.h = x, y, w, h
        self.advance, self.bearing = advance, bearing


def load_font(archive: bsa.Bsa, stem: str) -> tuple[np.ndarray, list[Glyph], int, int]:
    entry = archive.find(f"textures\\fonts\\{stem}.fnt")
    tex_entry = archive.find(f"textures\\fonts\\{stem}_0_lod_a.dds")
    if not entry or not tex_entry:
        raise SystemExit(f"error: {stem} not found in archive")
    raw = archive.read(entry)
    atlas = decode_font_dds(archive.read(tex_entry))
    scale = FONT_SCALE
    atlas = area_downsample(atlas, scale)
    aw, ah = atlas.shape[1], atlas.shape[0]

    glyphs: list[Glyph] = []
    baseline_native = 0
    for code in range(FIRST_CHAR, LAST_CHAR + 1):
        off = FNT_HEADER + code * FNT_GLYPH_SIZE
        if off + FNT_GLYPH_SIZE > len(raw):
            raise SystemExit(f"error: {stem} is truncated at glyph {code}")
        values = struct.unpack_from("<14f", raw, off)
        tl_u, tl_v = values[5], values[6]
        br_u, br_v = values[11], values[12]
        advance = max(1, int(round(values[13] * scale)) + 1)
        if code == 32:
            # Vanilla space records carry no advance; both UI faces use a
            # normal word gap in practice.
            advance = 7 if stem == HUD_FONT else 6
        if br_u <= tl_u or br_v <= tl_v or values[13] <= 0:
            glyphs.append(Glyph(0, 0, 0, 0, advance, 0))
            continue
        # UVs are normalized against the atlas; the fractions are unchanged
        # by the downscale.
        sx = int(round(tl_u * atlas.shape[1]))
        sy = int(round(tl_v * atlas.shape[0]))
        ex = int(round(br_u * atlas.shape[1]))
        ey = int(round(br_v * atlas.shape[0]))
        sx = max(0, min(aw - 1, sx))
        sy = max(0, min(ah - 1, sy))
        ex = max(sx + 1, min(aw, ex))
        ey = max(sy + 1, min(ah, ey))
        glyphs.append(Glyph(sx, sy, ex - sx, ey - sy, advance, 0))

    # Uppercase cap height gives a stable baseline for both fonts.
    cap = next((g for g in glyphs if g.h > 0), glyphs[0])
    baseline_native = 24 if stem.startswith("monofonto") else 20
    baseline = max(1, int(round(baseline_native * scale)))
    descender_px = max(2, int(round((7 if stem.startswith("monofonto") else 6) * scale)))
    line_native = 31 if stem.startswith("monofonto") else 25
    line_height = max(baseline + 2, int(round(line_native * scale)))

    for ch, g in zip((chr(c) for c in range(FIRST_CHAR, LAST_CHAR + 1)), glyphs):
        if g.h <= 0:
            g.bearing = 0
            continue
        descent = descender_px if ch in DESCENDERS else 0
        ascent = max(0, g.h - descent)
        g.bearing = -ascent

    del cap
    return atlas, glyphs, baseline, line_height


# ---------------------------------------------------------------------------
# Icon conversion


def icon_alpha(image: dds.Image) -> np.ndarray:
    rgba = np.frombuffer(bytes(image.rgba), dtype=np.uint8)
    rgba = rgba.reshape(image.height, image.width, 4)
    alpha = rgba[:, :, 3]
    if alpha.max() == 0:
        # RGB-only HUD bits: use luminance as coverage.
        rgb = rgba[:, :, :3].astype(np.uint16)
        lum = (rgb[:, :, 0] * 77 + rgb[:, :, 1] * 150 + rgb[:, :, 2] * 29) >> 8
        return lum.astype(np.uint8)
    return alpha


ICONS = [
    # (id, archive path, target width or 0 = native)
    ("CROSSHAIR", "textures\\interface\\hud\\crosshair.dds", 16),
    ("CROSSHAIR_FILLED", "textures\\interface\\hud\\crosshair_filled.dds", 16),
    ("COMPASS_MARK", "textures\\interface\\hud\\hud_compass_mark.dds", 0),
    ("COMPASS_ICON", "textures\\interface\\hud\\hud_compass_icon.dds", 16),
    ("TICK_MARK", "textures\\interface\\hud\\hud_tick_mark.dds", 0),
    ("TARGET_TOP", "textures\\interface\\hud\\target_top.dds", 0),
    ("TARGET_BOTTOM", "textures\\interface\\hud\\target_bottom.dds", 0),
    ("TARGET_LEFT", "textures\\interface\\hud\\target_left.dds", 0),
    ("TARGET_RIGHT", "textures\\interface\\hud\\target_right.dds", 0),
    ("STEALTH_EYE", "textures\\interface\\hud\\stealth_metre_seperator_icon_eye.dds", 12),
    ("LOCATION_DISCOVERED", "textures\\interface\\hud\\glow_hud_compass_landmark_discovered.dds", 20),
    ("XP_POINTER", "textures\\interface\\hud\\glow_xp_bar_pointer.dds", 12),
    ("PC_MARKER", "textures\\interface\\hud\\glow_hud_compass_pc_marker.dds", 12),
    ("OBJECTIVE_MARKER", "textures\\interface\\hud\\glow_hud_compass_objective_marker.dds", 12),
    ("VAULTBOY", "textures\\interface\\icons\\message icons\\glow_message_vaultboy_neutral.dds", 64),
    ("VAULTBOY_SAD", "textures\\interface\\icons\\message icons\\glow_message_vaultboy_sad.dds", 32),
    ("KEY", "textures\\interface\\icons\\message icons\\glow_message_key.dds", 24),
    ("LOCK", "textures\\interface\\icons\\message icons\\glow_message_padlock.dds", 24),
    ("PIP_HP", "textures\\interface\\icons\\pipboyimages_small\\derived statistics_small\\glow_hit_points.dds", 14),
    ("PIP_AP", "textures\\interface\\icons\\pipboyimages_small\\derived statistics_small\\glow_actions_points.dds", 14),
    ("PIP_RAD", "textures\\interface\\icons\\pipboyimages_small\\derived statistics_small\\glow_radiation_resistance.dds", 14),
    ("PIP_COND", "textures\\interface\\icons\\pipboyimages_small\\derived statistics_small\\glow_damage_resistance.dds", 14),
    ("PIP_CARRY", "textures\\interface\\icons\\pipboyimages_small\\derived statistics_small\\glow_carry_weight.dds", 14),
    ("PIP_WEAPON", "textures\\interface\\icons\\pipboyimages_small\\weapons_small\\glow_weapons_10mm_pistol.dds", 16),
    ("PIP_AID", "textures\\interface\\icons\\pipboyimages_small\\items_small\\glow_items_stimpack.dds", 16),
    ("PIP_AMMO", "textures\\interface\\icons\\pipboyimages_small\\items_small\\glow_items_10mm_rounds.dds", 16),
    ("PIP_APPAREL", "textures\\interface\\icons\\pipboyimages_small\\apparel_small\\glow_appearal_leather_armor.dds", 16),
    ("PIP_MISC", "textures\\interface\\icons\\pipboyimages_small\\items_small\\glow_items_junk.dds", 16),
    ("PIP_STRENGTH", "textures\\interface\\icons\\pipboyimages_small\\s.p.e.c.i.a.l_small\\glow_special_strength.dds", 14),
    ("PIP_PERCEPTION", "textures\\interface\\icons\\pipboyimages_small\\s.p.e.c.i.a.l_small\\glow_special_perception.dds", 14),
    ("PIP_ENDURANCE", "textures\\interface\\icons\\pipboyimages_small\\s.p.e.c.i.a.l_small\\glow_special_endurance.dds", 14),
    ("PIP_CHARISMA", "textures\\interface\\icons\\pipboyimages_small\\s.p.e.c.i.a.l_small\\glow_special_charisma.dds", 14),
    ("PIP_INTELLIGENCE", "textures\\interface\\icons\\pipboyimages_small\\s.p.e.c.i.a.l_small\\glow_special_intelligence.dds", 14),
    ("PIP_AGILITY", "textures\\interface\\icons\\pipboyimages_small\\s.p.e.c.i.a.l_small\\glow_special_agility.dds", 14),
    ("PIP_LUCK", "textures\\interface\\icons\\pipboyimages_small\\s.p.e.c.i.a.l_small\\glow_special_luck.dds", 14),
]


def resize_alpha(image: np.ndarray, target: int) -> np.ndarray:
    if target <= 0 or (image.shape[1] == target and image.shape[0] == target):
        return image
    scale = target / float(max(image.shape))
    return area_downsample(image, scale)


class Packer:
    def __init__(self, size):
        self.size = size
        self.x = ICON_PAD
        self.y = ICON_PAD
        self.row_h = 0
        self.rects = {}

    def add(self, name, image):
        h, w = image.shape
        if self.x + w + ICON_PAD > self.size:
            self.x = ICON_PAD
            self.y += self.row_h + ICON_PAD
            self.row_h = 0
        if self.y + h + ICON_PAD > self.size:
            raise SystemExit(f"error: icon atlas is full at {name}")
        self.rects[name] = (self.x, self.y, w, h)
        self.x += w + ICON_PAD
        self.row_h = max(self.row_h, h)


# ---------------------------------------------------------------------------
# C output


def c_array(name: str, data: np.ndarray, indent: str = "    ") -> str:
    flat = data.reshape(-1)
    lines = []
    for i in range(0, len(flat), 24):
        chunk = ", ".join(f"0x{int(v):02X}" for v in flat[i:i + 24])
        lines.append(indent + chunk + ",")
    return (f"const u8 {name}[{len(flat)}] = {{\n" + "\n".join(lines) +
            "\n};\n")


def write_fonts(atlas_m: np.ndarray, glyphs_m, baseline_m, line_m,
                atlas_f: np.ndarray, glyphs_f, baseline_f, line_f) -> str:
    out = ["/* Generated by tools/ui/build_ui_assets.py -- do not edit. */\n",
           '#include "ui_assets.h"\n\n',
           c_array("ui_font_monofonto_pixels", atlas_m), "\n",
           c_array("ui_font_fixedsys_pixels", atlas_f), "\n"]

    def table(name, glyphs):
        rows = ["static const UiGlyph %s[UI_FONT_GLYPH_COUNT] = {\n" % name]
        for g in glyphs:
            rows.append("    { %3d, %3d, %2d, %2d, %2d, %4d },\n" %
                        (g.x, g.y, g.w, g.h, g.advance, g.bearing))
        rows.append("};\n")
        return "".join(rows)

    out.append(table("s_monofonto_glyphs", glyphs_m))
    out.append("\n")
    out.append(table("s_fixedsys_glyphs", glyphs_f))
    out.append("\n")
    out.append(
        "const UiFont ui_font_monofonto = { ui_font_monofonto_pixels, %d, %d, "
        "%d, %d, s_monofonto_glyphs };\n" %
        (atlas_m.shape[1], atlas_m.shape[0], line_m, baseline_m))
    out.append(
        "const UiFont ui_font_fixedsys = { ui_font_fixedsys_pixels, %d, %d, "
        "%d, %d, s_fixedsys_glyphs };\n" %
        (atlas_f.shape[1], atlas_f.shape[0], line_f, baseline_f))
    return "".join(out)


def write_icons(packer: Packer, atlas: np.ndarray) -> str:
    out = ["/* Generated by tools/ui/build_ui_assets.py -- do not edit. */\n",
           '#include "ui_assets.h"\n\n',
           c_array("ui_icon_pixels", atlas), "\n",
           "const UiIconRect ui_icon_rects[UI_ICON_COUNT] = {\n"]
    for name, _, _ in ICONS:
        x, y, w, h = packer.rects[name]
        out.append("    [UI_ICON_%s] = { %3d, %3d, %2d, %2d },\n" %
                   (name, x, y, w, h))
    out.append("};\n")
    return "".join(out)


def find_tex3ds() -> str:
    env = os.environ.get("TEX3DS")
    if env and Path(env).is_file():
        return env
    found = shutil.which("tex3ds") or shutil.which("tex3ds.exe")
    if found:
        return found
    for cand in ("C:/devkitPro/tools/bin/tex3ds.exe",
                 "H:/devkitPro/tools/bin/tex3ds.exe",
                 "/opt/devkitpro/tools/bin/tex3ds"):
        if Path(cand).is_file():
            return cand
    raise SystemExit("error: tex3ds not found; set TEX3DS=<path to tex3ds>")


def write_t3x(path: Path, atlas: np.ndarray, tex3ds: str) -> None:
    """Bake the alpha atlas into a PICA-ready .t3x (LA8, white + alpha)."""
    h, w = atlas.shape
    rgba = np.empty((h, w, 4), np.uint8)
    rgba[:, :, 0] = atlas
    rgba[:, :, 1] = atlas
    rgba[:, :, 2] = atlas
    rgba[:, :, 3] = atlas
    from PIL import Image

    with tempfile.TemporaryDirectory() as td:
        png = Path(td) / "atlas.png"
        Image.fromarray(rgba, "RGBA").save(png)
        path.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([tex3ds, "-f", "la8", "-o", str(path), str(png)],
                       check=True, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT)


def build(game: str):
    data_dir = game_data_dir(game)
    archive = open_textures(data_dir)

    atlas_m, glyphs_m, baseline_m, line_m = load_font(archive, HUD_FONT)
    atlas_f, glyphs_f, baseline_f, line_f = load_font(archive, PIP_FONT)

    packer = Packer(ICON_ATLAS_SIZE)
    atlas = np.zeros((ICON_ATLAS_SIZE, ICON_ATLAS_SIZE), np.uint8)
    for name, path, target in ICONS:
        entry = archive.find(path)
        if not entry:
            raise SystemExit(f"error: UI asset missing: {path}")
        image = icon_alpha(dds.decode_bytes(archive.read(entry)))
        if name == "VAULTBOY" and image.shape[0] >= 112:
            # Crop the outer halo so the face reads at HUD size.
            image = image[16:112, 16:112]
        image = resize_alpha(image, target)
        packer.add(name, image)
        x, y, w, h = packer.rects[name]
        atlas[y:y + h, x:x + w] = image
    fonts = write_fonts(atlas_m, glyphs_m, baseline_m, line_m,
                        atlas_f, glyphs_f, baseline_f, line_f)
    icons = write_icons(packer, atlas)

    compass_entry = archive.find(
        "textures\\interface\\hud\\compass_cropped.dds")
    if not compass_entry:
        raise SystemExit("error: compass strip not found")
    compass = icon_alpha(dds.decode_bytes(archive.read(compass_entry)))
    icons += "\n" + c_array("ui_compass_pixels", compass)

    atlases = {
        "font_monofonto.t3x": atlas_m,
        "font_fixedsys.t3x": atlas_f,
        "icons.t3x": atlas,
        "compass.t3x": compass,
    }
    return (fonts, icons), atlases


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--game", default=os.environ.get("FNV_GAME", ""),
                    help="Fallout: New Vegas install (or its Data directory)")
    ap.add_argument("--out", default=str(ROOT / "platform" / "fnvload"),
                    help="output directory for the generated C files")
    ap.add_argument("--check", action="store_true",
                    help="compare generated files with the committed copies")
    args = ap.parse_args(argv)
    if not args.game:
        raise SystemExit("error: pass --game or set FNV_GAME")
    (fonts, icons), atlases = build(args.game)
    out_dir = Path(args.out)
    files = {"ui_font_data.c": fonts, "ui_icon_data.c": icons}
    changed = False
    for name, text in files.items():
        path = out_dir / name
        old = path.read_text(encoding="utf-8") if path.exists() else None
        if old != text:
            changed = True
            if args.check:
                print(f"out of date: {path}")
            else:
                path.write_text(text, encoding="utf-8", newline="\n")
                print(f"wrote {path} ({len(text)} bytes)")
        else:
            print(f"up to date: {path}")

    try:
        tex3ds = find_tex3ds()
    except SystemExit:
        if args.check:
            return 1
        raise
    for name, atlas in atlases.items():
        path = out_dir / "ui" / name
        if args.check:
            if not path.exists():
                print(f"out of date: {path}")
                changed = True
            continue
        write_t3x(path, atlas, tex3ds)
        print(f"wrote {path} ({path.stat().st_size} bytes)")
    return 1 if (args.check and changed) else 0


if __name__ == "__main__":
    raise SystemExit(main())
