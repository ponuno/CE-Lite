#!/usr/bin/env python3
"""Build several interior cells into one F3M2 container.

``convert_cell.py`` already produces a complete F3M1 scene per cell.  This
driver runs it for a list of cells, merges the texture trees and packs all
scenes into ``cells.f3m``.  The viewer/fnvload can switch cells with L/R.

Example::

    python tools/assets/convert_cells.py \
        --game "D:/.../Fallout New Vegas enplczru" \
        --cell RanchHouseInterior03 --cell NovacMotelRoomQueen1 \
        --cell QJMachineShop --out D:/fnv-cells --max-texture 256
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import f3m


def host_path(value: str) -> str:
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


def safe_name(name: str) -> str:
    out = "".join(c if c.isalnum() or c in "._-" else "_" for c in name)
    return out or "cell"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Convert several Fallout NV cells into one F3M2 scene.")
    ap.add_argument("--game", required=True)
    ap.add_argument("--esm", default=None)
    ap.add_argument("--cell", action="append", required=True,
                    help="cell EDID/FormID; repeat or use a comma list")
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-texture", type=int, default=256)
    ap.add_argument("--max-normal", type=int, default=64)
    ap.add_argument("--max-refs", type=int, default=0)
    ap.add_argument("--radius", type=float, default=0.0)
    ap.add_argument("--skip-transparent", action="store_true")
    ap.add_argument("--skip-unlit", action="store_true")
    ap.add_argument("--include-unlit", action="store_true",
                    help="deprecated no-op; unlit geometry is included by default")
    ap.add_argument("--no-normal-maps", action="store_true")
    ap.add_argument("--no-textures", action="store_true")
    ap.add_argument("--no-flip-v", action="store_true",
                    help="keep NIF texture V coordinates (debugging; V is "
                         "flipped by default)")
    ap.add_argument("--flip-v", action="store_true",
                    help="deprecated no-op; V is flipped by default")
    ap.add_argument("--keep-temp", action="store_true",
                    help="keep per-cell cell.f3m/cell.json in <out>/_build")
    args = ap.parse_args(argv)

    game = host_path(args.game)
    out = host_path(args.out)
    esm = host_path(args.esm) if args.esm else None
    cells = []
    for item in args.cell:
        cells.extend(c for c in item.split(",") if c.strip())
    if not cells:
        ap.error("no cells given")

    here = os.path.dirname(os.path.abspath(__file__))
    convert_cell = os.path.join(here, "convert_cell.py")
    build = os.path.join(out, "_build")
    os.makedirs(build, exist_ok=True)

    packed = []
    manifest_cells = []
    errors = []
    for index, cell in enumerate(cells):
        cell_dir = os.path.join(build, safe_name(cell))
        cmd = [sys.executable, convert_cell, "--game", game,
               "--cell", cell, "--out", cell_dir,
               "--max-texture", str(args.max_texture),
               "--max-normal", str(args.max_normal)]
        if esm:
            cmd += ["--esm", esm]
        if args.max_refs:
            cmd += ["--max-refs", str(args.max_refs)]
        if args.radius:
            cmd += ["--radius", str(args.radius)]
        if args.skip_transparent:
            cmd.append("--skip-transparent")
        if args.skip_unlit:
            cmd.append("--skip-unlit")
        if args.no_normal_maps:
            cmd.append("--no-normal-maps")
        if args.no_textures:
            cmd.append("--no-textures")
        # Intermediate per-cell F3M: raw NIF V; the packed cells flip once.
        cmd.append("--no-flip-v")
        print(f"[{index + 1}/{len(cells)}] {cell}")
        proc = subprocess.run(cmd)
        if proc.returncode != 0:
            errors.append(f"{cell}: convert_cell.py exited {proc.returncode}")
            continue

        scene_path = os.path.join(cell_dir, "cell.f3m")
        report_path = os.path.join(cell_dir, "cell.json")
        try:
            scene = f3m.read_f3m(scene_path)
            with open(report_path, encoding="utf-8") as f:
                report = json.load(f)
        except Exception as exc:
            errors.append(f"{cell}: {type(exc).__name__}: {exc}")
            continue
        cells_dir = os.path.join(out, "textures")
        src_tex = os.path.join(cell_dir, "textures")
        if os.path.isdir(src_tex):
            shutil.copytree(src_tex, cells_dir, dirs_exist_ok=True)
        name = report.get("cell") or cell
        packed.append({
            "name": name,
            "bounds_min": scene["bounds_min"],
            "bounds_max": scene["bounds_max"],
            "camera": report.get("camera", {}),
            "meshes": scene["meshes"],
        })
        manifest_cells.append({
            "name": name,
            "form_id": report.get("form_id"),
            "refs": report.get("refs_used"),
            "scene": report.get("scene"),
            "bounds_min": scene["bounds_min"],
            "bounds_max": scene["bounds_max"],
            "camera": report.get("camera", {}),
            "errors": report.get("errors", []),
            "missing_textures": report.get("missing_textures", []),
            "missing_normals": report.get("missing_normals", []),
            "source": os.path.relpath(scene_path, out),
        })

    if not packed:
        print("error: no cells converted", file=sys.stderr)
        return 1

    cells_path = os.path.join(out, "cells.f3m")
    f3m.write_f3m2(cells_path, packed, flip_v=not args.no_flip_v)
    manifest = {
        "cell_count": len(packed),
        "cells": manifest_cells,
        "errors": errors,
        "files": {"scene": "cells.f3m"},
    }
    with open(os.path.join(out, "cells.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=1, sort_keys=True)

    if not args.keep_temp:
        shutil.rmtree(build, ignore_errors=True)
    print(f"wrote {cells_path}: {os.path.getsize(cells_path)} bytes, "
          f"{len(packed)} cells")
    for cell in manifest_cells:
        print(f"  {cell['name']}: {cell['refs']} refs, "
              f"{cell['scene']['triangles']} tris, "
              f"{cell['scene']['textures']} textures")
    if errors:
        for error in errors:
            print(f"warning: {error}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
