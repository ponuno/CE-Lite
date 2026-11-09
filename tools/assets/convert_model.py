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
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import bsa as bsa_mod
import convert_textures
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


def write_f3m(path: str, scene: nif_mod.Scene, textures: dict[str, str | None],
              flip_v: bool = True):
    meshes = []
    lo = [1e30, 1e30, 1e30]
    hi = [-1e30, -1e30, -1e30]

    for mesh in scene.meshes:
        if not mesh.vertices or not mesh.indices:
            continue
        if max(mesh.indices) > 0xFFFF:
            raise SystemExit(f"{mesh.name}: more than 65535 vertices")
        tex = None
        if mesh.texture:
            key = mesh.texture.replace("\\", "/").lower()
            tex = textures.get(key)
        meshes.append((mesh, tex))
        for v in mesh.vertices:
            for i in range(3):
                lo[i] = min(lo[i], v[i])
                hi[i] = max(hi[i], v[i])

    if not meshes:
        raise SystemExit("error: the NIF has no renderable geometry")

    with open(path, "wb") as f:
        f.write(b"F3M1")
        f.write(struct.pack("<II", 1, len(meshes)))
        f.write(struct.pack("<6f", *lo, *hi))
        for mesh, tex in meshes:
            data = bytearray()
            for i, p in enumerate(mesh.vertices):
                u, v = mesh.uvs[i] if i < len(mesh.uvs) else (0.0, 0.0)
                # NIF UVs use the OpenGL origin (V=0 at the bottom); the 3DS
                # texture origin is top-left, so flip V here.
                if flip_v:
                    v = 1.0 - v
                nx, ny, nz = mesh.normals[i] if i < len(mesh.normals) else (0.0, 0.0, 1.0)
                data += struct.pack("<8f", p[0], p[1], p[2], u, v, nx, ny, nz)
            for index in mesh.indices:
                data += struct.pack("<H", index)
            name = (tex or "").encode("utf-8")
            r, g, b = mesh.material_color
            f.write(struct.pack("<II4fI", len(mesh.vertices), len(mesh.indices),
                                r, g, b, mesh.material_alpha, len(name)))
            f.write(name)
            f.write(data)
    return lo, hi


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Convert a static FNV NIF for the 3DS viewer.")
    ap.add_argument("--game", required=True,
                    help="game root (contains Data/) or the Data folder")
    ap.add_argument("--nif", required=True,
                    help="mesh path inside Data, e.g. meshes/clutter/.../x.nif")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-texture", type=int, default=512)
    ap.add_argument("--format", default="auto-etc1")
    ap.add_argument("--no-mipmaps", action="store_true")
    ap.add_argument("--no-textures", action="store_true",
                    help="write the mesh only (untextured)")
    ap.add_argument("--no-flip-v", action="store_true",
                    help="keep NIF V coordinates (debugging texture orientation)")
    args = ap.parse_args(argv)

    nif_bytes, archive = load_nif(args.game, args.nif)
    nif = nif_mod.NifFile(nif_bytes)
    scene = nif.scene()
    print(f"NIF: {args.nif} ({len(nif.blocks)} blocks, {len(scene.meshes)} meshes)")

    textures: dict[str, str | None] = {}
    if not args.no_textures:
        tex3ds = convert_textures.find_tex3ds()
        for raw in scene.textures:
            key = raw.replace("\\", "/").lower()
            if key in textures:
                continue
            if not key.lower().endswith(".dds"):
                print(f"  texture {key}: not a DDS, skipped")
                textures[key] = None
                continue
            sources, _dups = convert_textures.collect(args.game, key)
            source = next((s for s in sources if s.path.lower() == key), None)
            if not source:
                print(f"  texture {key}: not found in Data")
                textures[key] = None
                continue
            print(f"  texture {key}: {source.size} bytes ({'loose' if source.loose else os.path.basename(source.archive)})")
            info = convert_textures.convert_one(
                source, args.out, args.max_texture, args.format,
                not args.no_mipmaps, False, tex3ds, [])
            textures[key] = info["output"]
            print(f"    -> {info['output']} ({info['width']}x{info['height']}, "
                  f"{info['output_size']} bytes)")

    # every mesh stores the path of its .t3x (or nothing)
    for mesh in scene.meshes:
        if mesh.texture:
            key = mesh.texture.replace("\\", "/").lower()
            mesh.texture = textures.get(key)

    os.makedirs(args.out, exist_ok=True)
    out_path = os.path.join(args.out, "scene.f3m")
    lo, hi = write_f3m(out_path, scene, {m.texture: m.texture for m in scene.meshes if m.texture},
                       flip_v=not args.no_flip_v)
    manifest = {
        "source": args.nif,
        "archive": os.path.basename(archive) if archive else None,
        "mesh_file": "scene.f3m",
        "bounds_min": lo,
        "bounds_max": hi,
        "textures": textures,
        "meshes": [
            {
                "name": m.name,
                "vertices": len(m.vertices),
                "triangles": len(m.indices) // 3,
                "texture": m.texture,
                "alpha": m.material_alpha,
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
