#!/usr/bin/env python3
"""Convert Fallout: New Vegas DDS textures into 3DS ``.t3x`` textures.

Pipeline per texture:

    BSA entry (or loose file) -> DDS decode -> RGB dilation into alpha=0 gaps
    -> area downscale to fit --max-size (aspect preserved) -> uncompressed
    TGA -> tex3ds -> .t3x

tex3ds pads to a power of two and stores the used sub-rectangle, so the
converter never distorts an image to make its dimensions a power of two.

The output tree mirrors the game's ``Data`` layout (lower-case paths) and a
``manifest.json`` records every conversion.  Original game files are never
modified; they are only read from the game directory.

Examples:

    # one folder, 256 px maximum, into a scratch directory
    python tools/assets/convert_textures.py \
        --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
        --out  D:/fnv-assets-test \
        --filter "*clutter/snowglobes/*_d.dds"

    # everything smaller than 512 px, including loose file overrides
    python tools/assets/convert_textures.py --game ... --out ... \
        --max-size 512

Requires ``tex3ds`` (shipped with devkitPro).  Set ``TEX3DS`` to override the
path, otherwise it is searched on PATH and in ``C:/devkitPro/tools/bin``.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from array import array
from dataclasses import dataclass
from typing import Iterator

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import bsa as bsa_mod
import dds


MIN_SIDE = 8  # kept for the CLI lower bound; tex3ds pads internally

# Gamma applied to a record colour before it is baked into a texture.  The
# ``HCLR`` hair colours are authored for a shader with specular and a normal
# map; this pipeline has neither, so the darkest of them (19, 13, 6) would read
# as black.  Lifting at 0.6 keeps the hue, turns that colour into a dark brown
# with visible strand highlights, and leaves pale colours nearly untouched.
TINT_GAMMA = 0.6


@dataclass
class Source:
    path: str          # "textures\\clutter\\x.dds"
    size: int
    archive: str | None
    entry: bsa_mod.Entry | None
    loose: str | None  # host path when the file is loose on disk
    bsa_obj: bsa_mod.Bsa | None = None

    def read(self) -> bytes:
        if self.loose:
            with open(self.loose, "rb") as f:
                return f.read()
        assert self.entry is not None and self.bsa_obj is not None
        return self.bsa_obj.read(self.entry)


def find_tex3ds() -> str:
    env = os.environ.get("TEX3DS")
    if env:
        return env
    found = shutil.which("tex3ds") or shutil.which("tex3ds.exe")
    if found:
        return found
    for cand in ("C:/devkitPro/tools/bin/tex3ds.exe",
                 "/c/devkitPro/tools/bin/tex3ds.exe",
                 "/opt/devkitpro/tools/bin/tex3ds",
                 "/opt/devkitpro/tools/bin/tex3ds.exe"):
        if os.path.isfile(cand):
            return cand
    raise SystemExit("error: tex3ds not found; set TEX3DS=<path to tex3ds>")


def target_size(w: int, h: int, max_size: int) -> tuple[int, int]:
    """Downscale to fit max_size while preserving the aspect ratio.

    tex3ds pads the result to a power of two and records the used
    sub-rectangle, so the converter must not round dimensions itself.
    """
    if max(w, h) <= max_size:
        return w, h
    scale = max_size / max(w, h)
    return max(1, round(w * scale)), max(1, round(h * scale))


def _weights(src_n: int, dst_n: int) -> list[list[tuple[int, int]]]:
    """Integer source weights per destination pixel (sum = 4096)."""
    scale = src_n / dst_n
    result: list[list[tuple[int, int]]] = []
    for d in range(dst_n):
        if scale <= 1.0:
            result.append([(min(int(d * scale), src_n - 1), 4096)])
            continue
        a = d * scale
        b = (d + 1) * scale
        first = int(a)
        last = min(src_n, int(b) + 1)
        ws: list[tuple[int, int]] = []
        total = 0
        for s in range(first, last):
            cov = min(b, s + 1) - max(a, s)
            if cov > 1e-9:
                q = max(1, round(cov / scale * 4096))
                ws.append((s, q))
                total += q
        result.append([(s, q * 4096 // total) for s, q in ws])
    return result


def resize_rgba(src: bytearray, w: int, h: int,
                dw: int, dh: int) -> bytearray:
    if (w, h) == (dw, dh):
        return src
    wx = _weights(w, dw)
    wy = _weights(h, dh)

    tmp = bytearray(dw * h * 4)
    for y in range(h):
        srow = y * w * 4
        drow = y * dw * 4
        for x, ws in enumerate(wx):
            r = g = b = a = 0
            for sx, q in ws:
                o = srow + sx * 4
                r += src[o] * q
                g += src[o + 1] * q
                b += src[o + 2] * q
                a += src[o + 3] * q
            o = drow + x * 4
            tmp[o] = r >> 12
            tmp[o + 1] = g >> 12
            tmp[o + 2] = b >> 12
            tmp[o + 3] = a >> 12

    out = bytearray(dw * dh * 4)
    for y, ws in enumerate(wy):
        acc = [0] * (dw * 4)
        for sy, q in ws:
            srow = sy * dw * 4
            for k in range(dw * 4):
                acc[k] += tmp[srow + k] * q
        drow = y * dw * 4
        for k, v in enumerate(acc):
            out[drow + k] = v >> 12
    return out


def dilate_rgb(rgba: bytearray, width: int, height: int,
               visible: bytearray | None = None,
               fill_black: bool = False) -> int:
    """Give unused texels the colour of their nearest visible one.

    Texture atlases keep arbitrary (often dark) RGB in the gaps between UV
    islands; cut-outs have black or unrelated RGB behind their alpha mask.
    Bilinear filtering and mipmap generation average that RGB into the visible
    texels, which shows up as dark seams and single dark specks on walls.

    DXT1 atlases have no alpha channel, so their padding is pure black
    instead (``fill_black``).  A texture that is mostly black is left alone:
    it is a genuine black texture, not an atlas with padding.  Alpha is never
    changed, so the silhouette of cut-outs stays the same.

    Returns the number of filled texels (0 when the image has no gaps).
    """
    n = width * height
    if n == 0:
        return 0
    if visible is None:
        has_alpha = image_has_alpha(rgba)
        if has_alpha:
            visible = bytearray(1 if rgba[i * 4 + 3] else 0 for i in range(n))
        elif fill_black:
            visible = bytearray(n)
            black = 0
            for i in range(n):
                o = i * 4
                if (rgba[o] < 8 and rgba[o + 1] < 8 and rgba[o + 2] < 8):
                    black += 1
                else:
                    visible[i] = 1
            # >35% black: a dark texture, not an atlas with padding.
            if black == 0 or black * 20 > n * 7:
                return 0
        else:
            return 0
    filled_state = bytearray(n)
    queue = array("i")
    for i in range(n):
        if visible[i]:
            filled_state[i] = 1
            queue.append(i)
    if not queue or len(queue) == n:
        return 0

    head = 0
    filled = 0
    while head < len(queue):
        i = queue[head]
        head += 1
        o = i * 4
        r, g, b = rgba[o], rgba[o + 1], rgba[o + 2]
        x = i % width
        if x > 0 and not filled_state[i - 1]:
            filled_state[i - 1] = 1
            rgba[(i - 1) * 4:(i - 1) * 4 + 3] = bytes((r, g, b))
            queue.append(i - 1)
            filled += 1
        if x + 1 < width and not filled_state[i + 1]:
            filled_state[i + 1] = 1
            rgba[(i + 1) * 4:(i + 1) * 4 + 3] = bytes((r, g, b))
            queue.append(i + 1)
            filled += 1
        if i >= width and not filled_state[i - width]:
            filled_state[i - width] = 1
            rgba[(i - width) * 4:(i - width) * 4 + 3] = bytes((r, g, b))
            queue.append(i - width)
            filled += 1
        if i + width < n and not filled_state[i + width]:
            filled_state[i + width] = 1
            rgba[(i + width) * 4:(i + width) * 4 + 3] = bytes((r, g, b))
            queue.append(i + width)
            filled += 1
    return filled


def image_has_alpha(rgba: bytes) -> bool:
    return any(rgba[i] < 255 for i in range(3, len(rgba), 4))


def select_format(fmt: str, has_alpha: bool) -> str:
    """Resolve tex3ds ``auto-etc1`` explicitly.

    ``auto-etc1`` looks at the TGA's channel layout, not at the values: a
    32-bit TGA is encoded as ETC1A4 (8 bpp) even when every alpha byte is
    255.  Opaque textures therefore need ``etc1`` (4 bpp), which halves the
    VRAM they occupy on the 3DS.
    """
    if (fmt or "").lower() == "auto-etc1":
        return "etc1a4" if has_alpha else "etc1"
    return fmt


def write_tga(path: str, rgba: bytes, w: int, h: int) -> None:
    header = bytearray(18)
    header[2] = 2                     # uncompressed true colour
    header[12:14] = w.to_bytes(2, "little")
    header[14:16] = h.to_bytes(2, "little")
    header[16] = 32                   # BGRA
    header[17] = 0x28                 # 8 alpha bits, top-left origin
    body = bytearray(len(rgba))
    for i in range(0, len(rgba), 4):
        body[i] = rgba[i + 2]
        body[i + 1] = rgba[i + 1]
        body[i + 2] = rgba[i]
        body[i + 3] = rgba[i + 3]
    with open(path, "wb") as f:
        f.write(header)
        f.write(body)


def collect(game: str, pattern: str) -> tuple[list[Source], list[str]]:
    data_dir = os.path.join(game, "Data")
    if not os.path.isdir(data_dir):
        data_dir = game

    pat = pattern.replace("\\", "/").lower()
    sources: list[Source] = []
    seen: set[str] = set()
    duplicates: list[str] = []

    # Loose files win over archives, exactly like the engine's file system.
    textures_dir = os.path.join(data_dir, "textures")
    if os.path.isdir(textures_dir):
        for root, _dirs, files in os.walk(textures_dir):
            for name in files:
                if not name.lower().endswith(".dds"):
                    continue
                host = os.path.join(root, name)
                rel = os.path.relpath(host, data_dir).replace("\\", "/").lower()
                if not fnmatch.fnmatchcase(rel, pat):
                    continue
                sources.append(Source(rel, os.path.getsize(host), None, None, host))
                seen.add(rel)

    archives = sorted(
        os.path.join(data_dir, n) for n in os.listdir(data_dir)
        if n.lower().endswith(".bsa")
    )
    for apath in archives:
        b = bsa_mod.Bsa(apath)
        for e in b.entries:
            if not e.path.lower().endswith(".dds"):
                continue
            rel = bsa_mod.normalize(e.path)
            if not fnmatch.fnmatchcase(rel, pat):
                continue
            if rel in seen:
                duplicates.append(f"{rel} ({os.path.basename(apath)})")
                continue
            seen.add(rel)
            sources.append(Source(rel, e.size, apath, e, None, b))
    return sources, duplicates


def is_normal_map(path: str) -> bool:
    stem = os.path.splitext(os.path.basename(path))[0].lower()
    return stem.endswith("_n") or stem.endswith("_nrm")


def apply_tint(pixels, tint: tuple[int, int, int]) -> None:
    """Bake a record colour into ``pixels`` (RGBA bytes, modified in place).

    Hair and skin textures are authored neutral and coloured by the record that
    references them (``HCLR`` for hair).  Baking the colour in is the only way
    to show it: the runtime has no per-mesh tint and the texture is shared by
    every actor.

    A straight multiply is wrong here.  The hair sheets are already dark
    (``HairMessy01`` averages 57/255), so multiplying by a dark brown record
    colour crushes them to black and the strands disappear.  Normalising the
    luminance first maps the sheet's *mean* onto the record colour and keeps
    the per-strand shading, which is what the game's hair shader does.

    The record colours are also far darker than anything that survives this
    pipeline: dark brown hair is ``0x00060D13``, i.e. (19, 13, 6), which is
    indistinguishable from black once the texture is multiplied by it and the
    result is lit by a single directional light with no specular.  A gamma lift
    raises the colour to a visible brown while keeping its hue, and leaves the
    pale blonde (255, 255, 215) alone.
    """
    tr, tg, tb = (min(255, round(255.0 * (c / 255.0) ** TINT_GAMMA))
                  for c in tint)
    total = 0.0
    count = 0
    for i in range(0, len(pixels), 4):
        if pixels[i + 3] < 128:
            continue
        total += (0.299 * pixels[i] + 0.587 * pixels[i + 1]
                  + 0.114 * pixels[i + 2])
        count += 1
    gain = 255.0 / max(total / count, 1.0) if count else 1.0
    for i in range(0, len(pixels), 4):
        # No clamp to 1.0: the sheet's bright strands are the only shading left
        # after the tint, so they must be allowed to exceed the mean.
        level = (0.299 * pixels[i] + 0.587 * pixels[i + 1]
                 + 0.114 * pixels[i + 2]) * gain / 255.0
        pixels[i] = min(255, int(level * tr))
        pixels[i + 1] = min(255, int(level * tg))
        pixels[i + 2] = min(255, int(level * tb))


def convert_one(src: Source, out_root: str, max_size: int, fmt: str,
                mipmaps: bool, keep_tga: bool, tex3ds: str,
                extra_args: list[str], force_opaque: bool = False,
                dilate: bool = True, fill_padding: bool = False,
                tint: tuple[int, int, int] | None = None) -> dict:
    raw = src.read()
    img = dds.decode_bytes(raw, src.path)
    pixels = img.rgba
    if tint is not None:
        apply_tint(pixels, tint)
    if dilate:
        # Do this before downscaling: the resize already averages RGBA, so
        # gap colours must be gone by then (otherwise they darken the whole
        # mip chain, not just its top levels).  DXT1 atlases have no alpha,
        # so their padding has to be recognised as pure black.
        dilate_rgb(pixels, img.width, img.height, fill_black=fill_padding)
    tw, th = target_size(img.width, img.height, max_size)
    if (tw, th) != (img.width, img.height):
        pixels = resize_rgba(pixels, img.width, img.height, tw, th)
    if force_opaque:
        # Materials without alpha test/blend ignore the alpha channel.  The
        # texture atlases still carry alpha=0 in the gaps between UV islands,
        # and the ETC1 encoder/GPU turns those texels black; bilinear
        # filtering at island edges then draws black seams.  Flattening the
        # alpha keeps the RGB the model is supposed to sample.
        for i in range(3, len(pixels), 4):
            pixels[i] = 255

    has_alpha = image_has_alpha(pixels)
    fmt = select_format(fmt, has_alpha)

    out_rel = os.path.splitext(src.path.replace("\\", "/"))[0] + ".t3x"
    out_path = os.path.join(out_root, *out_rel.split("/"))
    os.makedirs(os.path.dirname(out_path), exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="fnvtex-") as td:
        tga = os.path.join(td, "tex.tga")
        write_tga(tga, pixels, tw, th)
        cmd = [tex3ds, "-f", fmt]
        if mipmaps:
            cmd += ["-m", "box"]
        cmd += ["-z", "auto", "-o", out_path, tga] + extra_args
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError(
                f"tex3ds failed for {src.path}:\n{proc.stdout}\n{proc.stderr}")
        if keep_tga:
            shutil.copyfile(tga, os.path.splitext(out_path)[0] + ".tga")

    return {
        "source": src.path,
        "archive": os.path.basename(src.archive) if src.archive else None,
        "loose": src.loose is not None,
        "source_size": len(raw),
        "source_format": img.src_format,
        "source_width": img.width,
        "source_height": img.height,
        "width": tw,
        "height": th,
        "output": out_rel,
        "output_size": os.path.getsize(out_path),
        "format": fmt,
        "has_alpha": has_alpha,
        "fill_padding": fill_padding,
        "gpu_bytes": _gpu_size(tw, th, fmt, mipmaps, has_alpha=has_alpha),
    }


def _gpu_size(width: int, height: int, fmt: str, mipmaps: bool,
              has_alpha: bool = True) -> int:
    """Approximate uncompressed size of the imported .t3x texture."""
    def pow2(v: int) -> int:
        return 1 << (v - 1).bit_length() if v > 1 else 1

    fmt = (fmt or "").lower()
    if fmt in ("rgb", "rgb8", "rgb888"):
        bpp = 3.0
    elif fmt in ("rgba", "rgba8", "rgba8888"):
        bpp = 4.0
    elif fmt in ("rgba5551", "rgb565", "rgba4", "rgba444", "la", "la8", "la88",
                 "hilo", "hilo8", "hilo88"):
        bpp = 2.0
    elif fmt in ("auto-etc1", "etc1", "etc1a4"):
        # auto-etc1 was already resolved by select_format(); an unresolved
        # auto-etc1 still follows tex3ds and picks ETC1A4 for alpha input.
        if fmt == "etc1":
            bpp = 0.5
        elif fmt == "etc1a4":
            bpp = 1.0
        else:
            bpp = 1.0 if has_alpha else 0.5
    else:
        bpp = 1.0
    size = pow2(width) * pow2(height) * bpp
    return int(size * (4 / 3)) if mipmaps else int(size)


def host_path(value: str) -> str:
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Convert FNV DDS textures to 3DS .t3x")
    ap.add_argument("--game", required=True,
                    help="game root (contains Data/) or the Data folder itself")
    ap.add_argument("--out", required=True, help="output directory")
    ap.add_argument("--filter", default="textures/*.dds",
                    help="fnmatch pattern over lower-case paths "
                         "(default: textures/*.dds; * also matches '/')")
    ap.add_argument("--max-size", type=int, default=512,
                    help="largest output side in pixels (default: 512)")
    ap.add_argument("--format", default="auto-etc1",
                    help="tex3ds -f value (default: auto-etc1)")
    ap.add_argument("--no-mipmaps", action="store_true")
    ap.add_argument("--no-dilate", action="store_true",
                    help="keep the RGB stored behind alpha=0 texels "
                         "(mipmaps then bleed the atlas gap colour)")
    ap.add_argument("--include-normals", action="store_true",
                    help="also convert *_n.dds (block compression damages them)")
    ap.add_argument("--keep-tga", action="store_true",
                    help="keep the intermediate TGA next to each .t3x")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--tex3ds-args", default="",
                    help="extra arguments passed to tex3ds")
    args = ap.parse_args(argv)
    args.game = host_path(args.game)
    args.out = host_path(args.out)

    if args.max_size < 8:
        ap.error("--max-size must be >= 8")

    tex3ds = find_tex3ds()
    t0 = time.time()
    sources, duplicates = collect(args.game, args.filter)
    sources.sort(key=lambda s: s.path.lower())
    if args.limit:
        sources = sources[: args.limit]

    skipped: list[dict] = []
    work: list[Source] = []
    for s in sources:
        if is_normal_map(s.path) and not args.include_normals:
            skipped.append({"source": s.path, "reason": "normal map"})
        else:
            work.append(s)

    print(f"{len(work)} textures to convert, {len(skipped)} skipped, "
          f"{len(duplicates)} duplicate archive copies")
    if args.dry_run:
        for s in work:
            print(f"  {s.size:>10}  {s.path}")
        return 0

    entries = list(skipped)
    failures = 0
    for i, s in enumerate(work, 1):
        try:
            info = convert_one(
                s, args.out, args.max_size, args.format,
                not args.no_mipmaps, args.keep_tga, tex3ds,
                args.tex3ds_args.split() if args.tex3ds_args else [],
                dilate=not args.no_dilate)
            entries.append(info)
            print(f"[{i}/{len(work)}] {s.path}  "
                  f"{info['source_width']}x{info['source_height']} -> "
                  f"{info['width']}x{info['height']}  "
                  f"{info['source_size']} -> {info['output_size']} bytes")
        except Exception as exc:  # keep going; the manifest records failures
            failures += 1
            entries.append({"source": s.path, "error": str(exc)})
            print(f"[{i}/{len(work)}] FAILED {s.path}: {exc}", file=sys.stderr)

    manifest = {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "game": os.path.abspath(args.game),
        "max_size": args.max_size,
        "format": args.format,
        "mipmaps": not args.no_mipmaps,
        "count": len(work) - failures,
        "failures": failures,
        "duplicates": duplicates,
        "entries": entries,
    }
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)

    total_out = sum(e.get("output_size", 0) for e in entries)
    print(f"done: {manifest['count']} converted, {failures} failed, "
          f"{total_out / (1 << 20):.1f} MiB, {time.time() - t0:.1f}s")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
