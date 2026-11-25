"""Re-bake only the terrain atlases of an already-converted world.

Cell geometry, collision and LOD blocks are untouched: this rewrites
``textures/terrain/<gx>_<gy>.t3x`` at a new size.  Use it to trade terrain
sharpness for VRAM without a full re-convert.

The atlas is the largest single consumer of texture memory: 512x512 ETC1 with
mipmaps is 170.7 KiB per cell, and the near ring plus the LRU holds a dozen of
them.  At 256 it is 42.7 KiB, four times less.

Usage:
    py -3 tools/assets/rebake_terrain.py <world_dir> --game "D:/FNV" --size 256
    py -3 tools/assets/rebake_terrain.py <world_dir> --size 256 --dry-run
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import esm as esm_mod  # noqa: E402
import gamefs  # noqa: E402
import terrain_bake  # noqa: E402


def existing_keys(world_dir: str) -> list[tuple[int, int]]:
    """Cells that already have an atlas, taken from the files on disk."""
    tex_dir = os.path.join(world_dir, "textures", "terrain")
    if not os.path.isdir(tex_dir):
        raise SystemExit(f"{tex_dir} is not a directory")
    keys = []
    for name in sorted(os.listdir(tex_dir)):
        if not name.endswith(".t3x"):
            continue
        stem = name[:-4]
        try:
            gx, gy = stem.split("_")
            keys.append((int(gx), int(gy)))
        except ValueError:
            continue
    return keys


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("world_dir")
    ap.add_argument("--game", required=True,
                    help="Fallout New Vegas install directory")
    ap.add_argument("--esm", default=None)
    ap.add_argument("--world", default="WastelandNV",
                    help="worldspace EDID (default WastelandNV).  Grid "
                         "coordinates are only unique inside one worldspace, "
                         "so this must match the world that was converted")
    ap.add_argument("--size", type=int, default=128,
                    help="baked terrain texture side in pixels (default 128, "
                         "matching the converter default)")
    ap.add_argument("--tiling", type=float, default=terrain_bake.DEFAULT_TILING)
    ap.add_argument("--texture-size", type=int,
                    default=terrain_bake.DEFAULT_TEXTURE_SIZE)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    world_dir = os.path.abspath(args.world_dir)
    keys = existing_keys(world_dir)
    if not keys:
        raise SystemExit(f"no terrain atlases under {world_dir}")
    print(f"{len(keys)} terrain atlases in {world_dir}")

    esm_path = args.esm or os.path.join(args.game, "Data", "FalloutNV.esm")
    if not os.path.isfile(esm_path):
        raise SystemExit(f"ESM not found: {esm_path}")
    esm = esm_mod.EsmFile(esm_path)
    game = gamefs.GameFiles(args.game, quiet=True)

    by_grid = {}
    world_id = esm.world_by_edid(args.world) if args.world else None
    if args.world and world_id is None:
        raise SystemExit(f"worldspace {args.world!r} not found")
    for cell in esm.exterior_cells(world_id):
        if getattr(cell, "has_grid", False):
            by_grid[(cell.grid_x, cell.grid_y)] = cell
    print(f"worldspace {args.world}: {len(by_grid)} exterior cells")

    cache = terrain_bake.TileCache(game, args.texture_size)
    before = after = 0
    baked = skipped = 0
    for gx, gy in keys:
        path = os.path.join(world_dir, "textures", "terrain",
                            f"{gx}_{gy}.t3x")
        old = os.path.getsize(path) if os.path.isfile(path) else 0
        cell = by_grid.get((gx, gy))
        if cell is None:
            print(f"  {gx},{gy}: no cell in the ESM, left alone")
            skipped += 1
            before += old
            after += old
            continue
        land = esm.land(cell)
        if land is None or not land.base_layers:
            print(f"  {gx},{gy}: no LAND base layers, left alone")
            skipped += 1
            before += old
            after += old
            continue
        if args.dry_run:
            print(f"  {gx},{gy}: {old} bytes -> would rebake at {args.size}")
            before += old
            after += old
            continue
        info = terrain_bake.bake_land_texture(
            esm, game, land, cell, world_dir,
            size=args.size, tiling=args.tiling,
            texture_size=args.texture_size, cache=cache, rebuild=True)
        new = info.get("output_size") or 0
        before += old
        after += new
        baked += 1
        print(f"  {gx},{gy}: {old} -> {new} bytes")

    print(f"\nbaked {baked}, skipped {skipped}")
    if before and after:
        print(f"total {before} -> {after} bytes "
              f"({after / before:.2f}x, {(before - after) / 1024:.0f} KiB less)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
