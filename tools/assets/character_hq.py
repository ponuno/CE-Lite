#!/usr/bin/env python3
"""Build the dialogue-tier (HQ) character set and its manifest.

The world tier and the dialogue tier share the same C3M body keys, but the
dialogue variant is converted with a larger texture budget (and, when the
caller opts into ``experimental-cluster``, a larger triangle budget).  This
tool writes it to a separate root so the normal world assets are never
overwritten:

    <out>/characters/<key>.c3m
    <out>/characters/... textures ...
    <out>/characters_hq.idx          # CHQ1, read by character_detail.c

The manifest carries the base FormID, the key, and the appearance/outfit
hashes the variant was built from.  A future runtime outfit change can use
those hashes to invalidate the variant instead of drawing stale clothes.

Usage (from the repository root):

    python tools/assets/character_hq.py \
        --esm "D:/.../Data/FalloutNV.esm" \
        --game "D:/.../Fallout New Vegas enplczru" \
        --index "C:/.../fnvviewer/characters.idx" \
        --out build/hq-characters --max-texture 512

The output contains derived assets only; never commit it.
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import zlib

import character
import character_index
import esm as esm_mod
from gamefs import GameFiles

CHQ_MAGIC = b"CHQ1"
CHQ_VERSION = 1
CHQ_HEADER = struct.Struct("<4sHH")
CHQ_ROW = struct.Struct(f"<I{character_index.KEY_MAX}sIIHH")
HQ_FLAG_HUMANOID = 0x0001


def _hash(text: str) -> int:
    return zlib.crc32(text.encode("utf-8")) & 0xFFFFFFFF


def _write_manifest(path: str, rows) -> None:
    with open(path, "wb") as f:
        f.write(CHQ_HEADER.pack(CHQ_MAGIC, CHQ_VERSION, len(rows)))
        for base_id, key, appearance, outfit, max_texture, flags in rows:
            raw = key.encode("utf-8")[: character_index.KEY_MAX - 1]
            f.write(CHQ_ROW.pack(base_id, raw.ljust(character_index.KEY_MAX, b"\0"),
                                 appearance, outfit, max_texture, flags))


def _actor_rows(esm, links, max_texture: int):
    rows = []
    for base_id, key in links:
        form = esm.form(base_id)
        if form is None:
            continue
        humanoid = form.signature == "NPC_"
        appearance = _hash(character.appearance_key(form) if humanoid else "")
        body, _skeleton = character.body_model(esm, form)
        outfit = _hash((body or "").replace("\\", "/").lower())
        rows.append((base_id, key, appearance, outfit, max_texture,
                     HQ_FLAG_HUMANOID if humanoid else 0))
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build HQ dialogue character assets.")
    ap.add_argument("--esm", required=True, help="FalloutNV.esm")
    ap.add_argument("--game", required=True,
                    help="game directory (contains Data/) or the Data directory")
    ap.add_argument("--index", required=True,
                    help="the world characters.idx whose actors to re-convert")
    ap.add_argument("--out", required=True, help="new HQ asset root")
    ap.add_argument("--max-texture", type=int, default=512,
                    help="largest texture side for the HQ variant (default 512)")
    ap.add_argument("--triangles", type=int,
                    default=character.DEFAULT_TRIANGLE_BUDGET,
                    help="triangle budget; only used by experimental-cluster")
    ap.add_argument("--mode", choices=character.BUILD_MODES,
                    default=character.BUILD_MODE_PRESERVE)
    ap.add_argument("--tex3ds", default=None, help="path to tex3ds")
    ap.add_argument("--limit", type=int, default=0,
                    help="only convert the first N actors (diagnostics)")
    ap.add_argument("--force", action="store_true",
                    help="allow writing into a non-empty output directory")
    args = ap.parse_args(argv)

    if os.path.isdir(args.out) and os.listdir(args.out) and not args.force:
        print(f"error: {args.out} is not empty (use --force)", file=sys.stderr)
        return 2

    esm = esm_mod.EsmFile(args.esm)
    game = GameFiles(args.game)
    links = character_index.read(args.index)
    # The world index also contains creatures.  They have no dialogue-tier
    # head/outfit variant worth the memory, so only humanoids are converted by
    # default; --all keeps them for diagnostics.
    keep = []
    for base_id, key in links:
        form = esm.form(base_id)
        if form is None or not form.is_actor:
            continue
        if form.signature != "NPC_":
            continue
        keep.append((base_id, key))
    if args.limit:
        keep = keep[: args.limit]
    if not keep:
        print("error: no humanoid actors in the index", file=sys.stderr)
        return 1

    os.makedirs(args.out, exist_ok=True)
    stats: dict = {}
    built_links = character.build_all(
        esm, game, args.out, [base_id for base_id, _key in keep],
        max_texture=args.max_texture, triangle_budget=args.triangles,
        tex3ds=args.tex3ds, stats=stats, mode=args.mode)
    rows = _actor_rows(esm, built_links, args.max_texture)
    manifest = os.path.join(args.out, "characters_hq.idx")
    _write_manifest(manifest, rows)

    report = {
        "esm": os.path.basename(args.esm),
        "index": os.path.basename(args.index),
        "out": os.path.abspath(args.out),
        "manifest": manifest,
        "version": CHQ_VERSION,
        "max_texture": args.max_texture,
        "mode": stats.get("mode"),
        "actors_requested": len(keep),
        "actors_indexed": len(rows),
        "assets": stats.get("assets", 0),
        "triangles": stats.get("triangles", 0),
        "vertices": stats.get("vertices", 0),
        "validated": stats.get("validated", 0),
        "errors": stats.get("errors", []),
        "warnings": stats.get("warnings", []),
    }
    with open(os.path.join(args.out, "characters_hq.json"), "w",
              encoding="utf-8") as f:
        json.dump(report, f, indent=2)
    print(f"HQ manifest: {manifest} ({len(rows)} actors, "
          f"{report['assets']} assets, {report['triangles']} triangles)")
    if report["errors"]:
        for error in report["errors"][:20]:
            print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
