#!/usr/bin/env python3
"""Inventory the cells of a TES4/ESM master file.

This is the first step of the cell pipeline: it reads ``FalloutNV.esm``, finds
a cell, lists its REFR placements and the object base forms behind them, and
optionally parses the referenced NIFs to estimate geometry.

Examples::

    python tools/assets/cell_probe.py \
        --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
        --list --min-refs 10 --max-refs 60

    python tools/assets/cell_probe.py \
        --game "D:/SteamLibrary/steamapps/common/Fallout New Vegas enplczru" \
        --cell RanchHouseInterior03 --details --json D:/fnv-cell/probe.json

No game file is modified; the report is the only output.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import esm as esm_mod
import nif as nif_mod
from gamefs import GameFiles


def default_esm(game: str) -> str:
    data = os.path.join(game, "Data")
    if not os.path.isdir(data):
        data = game
    return os.path.join(data, "FalloutNV.esm")


def host_path(value: str) -> str:
    """Accept Windows-style paths under MSYS2 Python (os.sep == '/')."""
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


def is_marker(form) -> bool:
    if form is None:
        return False
    edid = (form.edid or "").lower()
    return edid.startswith("marker") or "audiomarker" in edid


def resolve_model(game: GameFiles, form) -> tuple[str | None, str | None, str | None]:
    """Return (model_path, resolved_path, error)."""
    if form is None or not form.model:
        return None, None, None
    try:
        _data, archive, resolved = game.read_model(form.model)
        return form.model, resolved, None
    except FileNotFoundError as exc:
        return form.model, None, str(exc)


def probe_cell(esm: esm_mod.EsmFile, cell, game: GameFiles | None = None,
               details: bool = False) -> dict:
    refs = esm.refs(cell)
    by_base: dict[int, list] = {}
    for ref in refs:
        by_base.setdefault(ref.base_id, []).append(ref)

    entries = []
    missing_forms = 0
    no_model = 0
    markers = 0
    actors = 0
    missing_masters = 0
    model_cache: dict[str, dict] = {}

    for base_id in sorted(by_base, key=lambda v: (v >> 24, v & 0xFFFFFF)):
        form = esm.form(base_id)
        count = len(by_base[base_id])
        item = {
            "base_id": f"0x{base_id:08X}",
            "base_id_int": base_id,
            "refs": count,
            "edid": form.edid if form else None,
            "signature": form.signature if form else None,
            "model": form.model if form else None,
            "marker": is_marker(form),
        }
        if form is None:
            missing_forms += 1
            if (base_id >> 24) != 0:
                missing_masters += 1
                item["note"] = "form from a master file that is not loaded"
            else:
                item["note"] = "base form not present in this ESM"
        elif form.is_actor:
            actors += 1
            item["note"] = "actor, not rendered as static geometry"
        elif is_marker(form):
            markers += 1
            item["note"] = "marker, skipped"
        elif not form.model:
            no_model += 1
            item["note"] = "no MODL"
        else:
            resolved, resolved_path, error = resolve_model(game, form) if game else (
                form.model, None, None)
            item["resolved_as"] = resolved_path
            if error:
                item["note"] = f"model not found: {error}"
            if details and game:
                key = form.model.replace("\\", "/").lower()
                if key not in model_cache:
                    info = {"model": form.model, "meshes": 0, "vertices": 0,
                            "triangles": 0, "textures": [], "nodes": {},
                            "error": None}
                    try:
                        data, _archive, _resolved = game.read_model(form.model)
                        scene = nif_mod.NifFile(data).scene()
                        info["meshes"] = len(scene.meshes)
                        info["vertices"] = sum(len(m.vertices) for m in scene.meshes)
                        info["triangles"] = sum(len(m.indices) // 3
                                                for m in scene.meshes)
                        info["textures"] = scene.textures
                        model_cache[key] = info
                    except Exception as exc:  # report, do not abort the inventory
                        info["error"] = f"{type(exc).__name__}: {exc}"
                        model_cache[key] = info
                item["geometry"] = model_cache[key]
        entries.append(item)

    total_triangles = 0
    total_vertices = 0
    models: dict[str, dict] = {}
    for item in entries:
        geom = item.get("geometry")
        if not geom or geom.get("error"):
            continue
        total_triangles += geom["triangles"] * item["refs"]
        total_vertices += geom["vertices"] * item["refs"]
        key = (item.get("model") or "").replace("\\", "/").lower()
        if key:
            models.setdefault(key, {
                "model": item.get("model"),
                "refs": 0,
                "triangles": geom["triangles"],
                "vertices": geom["vertices"],
                "textures": geom["textures"],
            })
            models[key]["refs"] += item["refs"]

    return {
        "cell": cell.edid,
        "form_id": f"0x{cell.form_id:08X}",
        "form_id_int": cell.form_id,
        "interior": cell.is_interior,
        "refs": len(refs),
        "achr": cell.achr_count,
        "unique_base_forms": len(by_base),
        "unique_models": len({(i.get("model") or "").replace("\\", "/").lower()
                              for i in entries if i.get("model")}),
        "missing_forms": missing_forms,
        "missing_masters": missing_masters,
        "no_model": no_model,
        "markers": markers,
        "actors": actors,
        "total_triangles_estimate": total_triangles,
        "total_vertices_estimate": total_vertices,
        "models": sorted(models.values(), key=lambda m: m["model"].lower()),
        "base_forms": entries,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Inventory Fallout: NV cells.")
    ap.add_argument("--game", required=True,
                    help="game root (contains Data/) or the Data folder")
    ap.add_argument("--esm", default=None,
                    help="master file (default: <game>/Data/FalloutNV.esm)")
    ap.add_argument("--list", action="store_true", help="list candidate cells")
    ap.add_argument("--cell", help="cell EDID or form ID (0x...)")
    ap.add_argument("--min-refs", type=int, default=0)
    ap.add_argument("--max-refs", type=int, default=0)
    ap.add_argument("--interior", action="store_true",
                    help="list interior cells only")
    ap.add_argument("--details", action="store_true",
                    help="parse NIFs and estimate geometry (slow)")
    ap.add_argument("--limit", type=int, default=0,
                    help="limit the number of cells printed by --list")
    ap.add_argument("--json", help="write the report as JSON")
    args = ap.parse_args(argv)

    esm_path = host_path(args.esm or default_esm(args.game))
    args.game = host_path(args.game)
    args.json = host_path(args.json) if args.json else None
    if not os.path.isfile(esm_path):
        ap.error(f"ESM not found: {esm_path}")
    esm = esm_mod.EsmFile(esm_path)
    print(f"ESM: {esm_path}")
    print(f"cells: {len(esm.cells_by_id)}, refs: {sum(len(esm.refs(c)) for c in esm.cells())}")

    game = GameFiles(args.game) if args.details else None

    if args.list:
        rows = []
        for cell in esm.cells():
            refs = len(esm.refs(cell))
            if args.min_refs and refs < args.min_refs:
                continue
            if args.max_refs and refs > args.max_refs:
                continue
            if args.interior and not cell.is_interior:
                continue
            if not cell.edid:
                continue
            rows.append((refs, cell))
        rows.sort(key=lambda r: (-r[0], r[1].edid.lower()))
        print(f"{'refs':>5} {'achr':>5} {'uniq':>5} {'interior':>8}  formID     edid")
        for i, (refs, cell) in enumerate(rows):
            if args.limit and i >= args.limit:
                print(f"... ({len(rows) - i} more)")
                break
            bases = {r.base_id for r in esm.refs(cell)}
            print(f"{refs:5} {cell.achr_count:5} {len(bases):5} "
                  f"{'yes' if cell.is_interior else 'no':>8}  0x{cell.form_id:08X} "
                  f"{cell.edid}")

    if args.cell:
        cell = esm.find_cell(args.cell)
        if cell is None:
            print(f"error: cell {args.cell!r} not found", file=sys.stderr)
            return 1
        report = probe_cell(esm, cell, game, args.details)
        print()
        print(f"cell: {report['cell']} ({report['form_id']})")
        print(f"  interior: {report['interior']}, REFR: {report['refs']}, "
              f"ACHR: {report['achr']}")
        print(f"  unique base forms: {report['unique_base_forms']}, "
              f"unique models: {report['unique_models']}")
        print(f"  missing forms: {report['missing_forms']} "
              f"(from unloaded masters: {report['missing_masters']}), "
              f"no MODL: {report['no_model']}, markers: {report['markers']}, "
              f"actors: {report['actors']}")
        if args.details:
            print(f"  geometry estimate: {report['total_vertices_estimate']} "
                  f"vertices, {report['total_triangles_estimate']} triangles")
        for item in report["base_forms"]:
            print(f"  0x{item['base_id_int']:08X} x{item['refs']:<2} "
                  f"{str(item['signature']):<5} {str(item['edid']):<28} "
                  f"{item['model'] or '-'}")
            if item.get("note"):
                print(f"      {item['note']}")
            if item.get("geometry"):
                g = item["geometry"]
                if g.get("error"):
                    print(f"      geometry error: {g['error']}")
                else:
                    print(f"      geometry: {g['vertices']} v, {g['triangles']} t, "
                          f"{len(g['textures'])} textures")
        if args.json:
            parent = os.path.dirname(os.path.abspath(args.json))
            if parent:
                os.makedirs(parent, exist_ok=True)
            with open(args.json, "w", encoding="utf-8") as f:
                json.dump(report, f, indent=1, sort_keys=True)
            print(f"wrote {args.json}")

    if not args.list and not args.cell:
        ap.error("use --list and/or --cell")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
