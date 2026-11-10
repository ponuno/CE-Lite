#!/usr/bin/env python3
"""Convert a Fallout: New Vegas static NIF into the 3DS viewer's mesh format.

    python tools/assets/convert_model.py \
        --game "D:/.../Fallout New Vegas enplczru" \
        --nif "meshes/clutter/snowglobes/snowglobedisplay.nif" \
        --out D:/fnv-viewer

Output:

    <out>/scene.f3m                     binary mesh (positions, UVs, normals)
    <out>/textures/.../<name>.t3x       diffuse textures via tex3ds
    <out>/model.json                    manifest

F3M1 layout (little-endian):

    char magic[4] = "F3M1"
    u32 version = 1
    u32 mesh_count
    f32 bounds_min[3], bounds_max[3]
    per mesh:
        u32 vertex_count, u32 index_count
        f32 color[4]
        u32 texture_length
        char texture[texture_length]         UTF-8, "/" separators, lower case
        f32 vertex[vertex_count][8]          x y z | u v | nx ny nz
        u16 index[index_count]
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import bsa as bsa_mod
import convert_textures
import f3m
import nif as nif_mod


def load_nif(game: str, inner: str) -> tuple[bytes, str | None]:
    """Return the NIF bytes and the archive it came from, if any.

    A loose file under Data/ wins over the archives, matching the engine.
    """
    data_dir = os.path.join(game, "Data")
    if not os.path.isdir(data_dir):
        data_dir = game
    loose = os.path.join(data_dir, *inner.replace("\\", "/").split("/"))
    if os.path.isfile(loose):
        with open(loose, "rb") as f:
            return f.read(), None
    for name in sorted(os.listdir(data_dir)):
        if not name.lower().endswith(".bsa"):
            continue
        b = bsa_mod.Bsa(os.path.join(data_dir, name))
        entry = b.find(inner)
        if entry:
            return b.read(entry), os.path.join(data_dir, name)
    raise SystemExit(f"error: {inner!r} not found as a loose file or in Data/*.bsa")


def host_path(value: str) -> str:
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Convert a static FNV NIF for the 3DS viewer.")
    ap.add_argument("--game", required=True,
                    help="game root (contains Data/) or the Data folder")
    ap.add_argument("--nif", required=True,
                    help="mesh path inside Data, e.g. meshes/clutter/.../x.nif")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-texture", type=int, default=512)
    ap.add_argument("--max-normal", type=int, default=256,
                    help="largest normal-map side (default 256; RGB8)")
    ap.add_argument("--format", default="auto-etc1")
    ap.add_argument("--no-mipmaps", action="store_true")
    ap.add_argument("--no-normal-maps", action="store_true")
    ap.add_argument("--no-textures", action="store_true",
                    help="write the mesh only (untextured)")
    ap.add_argument("--no-flip-v", action="store_true",
                    help="keep NIF texture V coordinates (debugging; V is "
                         "flipped by default)")
    ap.add_argument("--flip-v", action="store_true",
                    help="deprecated no-op; V is flipped by default")
    args = ap.parse_args(argv)
    args.game = host_path(args.game)
    args.out = host_path(args.out)

    nif_bytes, archive = load_nif(args.game, args.nif)
    nif = nif_mod.NifFile(nif_bytes)
    scene = nif.scene()
    print(f"NIF: {args.nif} ({len(nif.blocks)} blocks, {len(scene.meshes)} meshes)")

    def convert_set(paths, max_side: int, fmt: str,
                    label: str) -> dict[str, str | None]:
        result: dict[str, str | None] = {}
        tex3ds = convert_textures.find_tex3ds()
        for raw in paths:
            key = raw.replace("\\", "/").lower()
            if key in result:
                continue
            if not key.lower().endswith(".dds"):
                print(f"  {label} {key}: not a DDS, skipped")
                result[key] = None
                continue
            sources, _dups = convert_textures.collect(args.game, key)
            source = next((s for s in sources if s.path.lower() == key), None)
            if not source:
                print(f"  {label} {key}: not found in Data")
                result[key] = None
                continue
            print(f"  {label} {key}: {source.size} bytes "
                  f"({'loose' if source.loose else os.path.basename(source.archive)})")
            info = convert_textures.convert_one(
                source, args.out, max_side, fmt,
                not args.no_mipmaps, False, tex3ds, [])
            result[key] = info["output"]
            print(f"    -> {info['output']} ({info['width']}x{info['height']}, "
                  f"{info['output_size']} bytes)")
        return result

    textures: dict[str, str | None] = {}
    normal_maps: dict[str, str | None] = {}
    if not args.no_textures:
        textures = convert_set(scene.textures, args.max_texture,
                               args.format, "texture")
        if scene.normal_textures and not args.no_normal_maps:
            # RGB8: block compression corrupts normal vectors.
            normal_maps = convert_set(scene.normal_textures,
                                      args.max_normal, "rgb", "normal")

    # every mesh stores the path of its .t3x (or nothing)
    for mesh in scene.meshes:
        if mesh.texture:
            key = mesh.texture.replace("\\", "/").lower()
            mesh.texture = textures.get(key)
        if mesh.normal_texture:
            key = mesh.normal_texture.replace("\\", "/").lower()
            mesh.normal_texture = normal_maps.get(key)
        if (mesh.unlit and not mesh.texture
                and "marker" not in (mesh.name or "").lower()
                and max(mesh.material_emissive) >= 0.01):
            # Solid emissive pane (window glow), not an editor marker.
            mesh.material_color = mesh.material_emissive

    os.makedirs(args.out, exist_ok=True)
    out_path = os.path.join(args.out, "scene.f3m")
    lo, hi = f3m.write_f3m(out_path, scene.meshes,
                           flip_v=not args.no_flip_v)
    manifest = {
        "source": args.nif,
        "archive": os.path.basename(archive) if archive else None,
        "mesh_file": "scene.f3m",
        "bounds_min": lo,
        "bounds_max": hi,
        "textures": textures,
        "normal_maps": normal_maps,
        "meshes": [
            {
                "name": m.name,
                "vertices": len(m.vertices),
                "triangles": len(m.indices) // 3,
                "texture": m.texture,
                "normal_texture": m.normal_texture,
                "alpha": m.material_alpha,
                "alpha_test": m.alpha_test,
                "alpha_threshold": m.alpha_threshold,
                "alpha_func": m.alpha_func,
                "blend_src": m.blend_src,
                "blend_dst": m.blend_dst,
                "unlit": m.unlit,
                "two_sided": m.two_sided,
            }
            for m in scene.meshes if m.vertices and m.indices
        ],
    }
    with open(os.path.join(args.out, "model.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)
    print(f"wrote {out_path}: bounds {lo} .. {hi}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
