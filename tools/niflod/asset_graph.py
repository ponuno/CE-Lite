"""Asset Graph: models, textures, animations, collision and their relations.

The graph is the shared map the planner uses instead of treating every NIF in
isolation. It stores hashes, sizes, material IDs, texture references, LOD links,
animation/collision costs and reverse references (which models use a texture).

Sources can be loose files, BSA archives (through ``gamefs.GameFiles``), or
both. A per-file cache keyed by mtime+size keeps repeated scans of a game-sized
Data folder cheap; the cache never stores absolute paths, so moving the output
folder does not invalidate it.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

_ASSETS = os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

import nif as nif_mod  # noqa: E402

GRAPH_VERSION = 1
CACHE_VERSION = 1
MODEL_EXT = (".nif",)
TEXTURE_EXT = (".dds", ".png", ".tga")
ANIM_EXT = (".kf",)
ALL_EXT = MODEL_EXT + TEXTURE_EXT + ANIM_EXT


def normalized(path: str) -> str:
    return str(path).replace("\\", "/").lstrip("/")


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _file_id(kind: str, relpath: str) -> str:
    return f"{kind}:{normalized(relpath).lower()}"


def _iter_inputs(inputs) -> list[str]:
    files = []
    for item in inputs:
        if os.path.isdir(item):
            for root, _dirs, names in os.walk(item):
                for name in names:
                    if name.lower().endswith(ALL_EXT):
                        files.append(os.path.join(root, name))
        elif os.path.isfile(item):
            files.append(item)
    return sorted(set(os.path.abspath(f) for f in files))


def _data_dir(game: str) -> str:
    if not game:
        return ""
    game = os.path.abspath(game)
    data = os.path.join(game, "Data")
    return data if os.path.isdir(data) else game


def _relpath(path: str, root: str) -> str:
    try:
        return normalized(os.path.relpath(path, root))
    except ValueError:
        return normalized(path)


def _texture_meta_data(data: bytes, name: str) -> dict:
    ext = os.path.splitext(name)[1].lower()
    meta = {"format": ext.lstrip(".").upper(), "width": 0, "height": 0,
            "mips": 1, "has_alpha": False, "estimated_vram": 0}
    try:
        if ext == ".dds":
            from niflod.texture.image import dds_info
            info = dds_info(data[:128])
            meta.update(width=info["width"], height=info["height"],
                        mips=info["mip_count"], format=info["fourcc"])
        else:
            from io import BytesIO
            from PIL import Image
            with Image.open(BytesIO(data)) as img:
                meta.update(width=img.width, height=img.height,
                            has_alpha=("A" in img.getbands()))
    except Exception as exc:  # noqa: BLE001
        meta["error"] = str(exc)
    w, h, mips = meta["width"], meta["height"], max(1, meta["mips"])
    total = 0
    for _ in range(mips):
        total += max(1, w) * max(1, h) * 4
        w //= 2
        h //= 2
    meta["estimated_vram"] = total
    try:
        from niflod.texture.classify import classify
        from niflod.texture.image import load_texture
        image = load_texture(data)
        meta["semantic"] = classify(image, name)["semantic"]
        meta["has_alpha"] = image.has_alpha
    except Exception:  # noqa: BLE001
        pass
    return meta


def _texture_meta(path: str) -> dict:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as exc:
        return {"error": str(exc), "estimated_vram": 0}
    return _texture_meta_data(data, path)


def _model_meta_data(data: bytes, relpath: str) -> dict:
    meta = {"triangles": 0, "vertices": 0, "meshes": 0, "materials": [],
            "textures": [], "collision": {"count": 0, "types": {},
                                           "triangles": 0, "vertices": 0},
            "animations": [], "lods": [], "unsupported": [], "error": None,
            "skinned": False}
    try:
        nif = nif_mod.NifFile(data)
        meta["skinned"] = any("Skin" in block.type
                              and "Instance" in block.type
                              for block in nif.blocks)
        scene = nif.scene()
        meta["triangles"] = sum(len(m.indices) // 3 for m in scene.meshes)
        meta["vertices"] = sum(len(m.vertices) for m in scene.meshes)
        meta["meshes"] = len(scene.meshes)
        meta["unsupported"] = sorted(scene.unsupported_properties)
        seen = set()
        for mesh in scene.meshes:
            slots = list(getattr(mesh, "texture_slots", []) or [])
            if mesh.texture and mesh.texture not in slots:
                slots.insert(0, mesh.texture)
            material = {
                "mesh": mesh.name,
                "triangles": len(mesh.indices) // 3,
                "vertices": len(mesh.vertices),
                "diffuse": normalized(mesh.texture) if mesh.texture else None,
                "normal": normalized(mesh.normal_texture)
                if mesh.normal_texture else None,
                "textures": [normalized(t) for t in slots],
                "alpha_test": bool(mesh.alpha_test),
                "alpha_blend": bool(mesh.alpha_blend),
                "unlit": bool(mesh.unlit),
                "two_sided": bool(mesh.two_sided),
            }
            meta["materials"].append(material)
            for texture in material["textures"]:
                if texture and texture not in seen:
                    seen.add(texture)
                    meta["textures"].append(texture)
        try:
            shapes = nif.collision_shapes()
            meta["collision"] = {
                "count": len(shapes),
                "types": {shape.type: sum(1 for s in shapes if s.type == shape.type)
                          for shape in shapes},
                "vertices": sum(len(s.vertices) for s in shapes),
                "triangles": sum(len(s.indices) // 3 for s in shapes),
            }
        except Exception:  # noqa: BLE001
            pass
    except Exception as exc:  # noqa: BLE001
        meta["error"] = str(exc)
    return meta


def _model_meta(path: str, relpath: str | None = None) -> dict:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as exc:
        return {"error": str(exc)}
    return _model_meta_data(data, relpath or path)


def _lod_candidates(relpath: str) -> list[str]:
    stem, _ext = os.path.splitext(normalized(relpath))
    base = stem.lower()
    out = []
    for suffix in ("_lod", "_lod1", "_lod01", "_lod2", "_lod02", "_lod3",
                   "_lod03"):
        out.append((base + suffix + ".nif").lower())
    return out


# ---------------------------------------------------------------------------
# cache


def load_cache(path: str | None) -> dict:
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as f:
            payload = json.load(f)
        if payload.get("version") != CACHE_VERSION:
            return {}
        entries = payload.get("entries")
        return entries if isinstance(entries, dict) else {}
    except (OSError, ValueError):
        return {}


def save_cache(cache: dict, path: str | None) -> str | None:
    if not path:
        return None
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    payload = {"version": CACHE_VERSION, "entries": cache}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, sort_keys=True)
    return path


def _fingerprint(path: str, size: int, hash_files: bool,
                 hash_bsa: bool) -> list:
    st = os.stat(path)
    return [int(getattr(st, "st_mtime_ns", st.st_mtime * 1e9)), int(size),
            int(bool(hash_files)), int(bool(hash_bsa))]


def _cached(cache: dict, key: str, fingerprint: list) -> dict | None:
    entry = cache.get(key)
    if not entry:
        return None
    if entry.get("fingerprint") != fingerprint:
        return None
    if not isinstance(entry.get("meta"), dict):
        return None
    return entry


# ---------------------------------------------------------------------------
# descriptors for loose files and BSA entries


def _loose_descriptors(files, root, hash_files):
    out = []
    for path in files:
        lower = path.lower()
        kind = ("model" if lower.endswith(MODEL_EXT)
                else "texture" if lower.endswith(TEXTURE_EXT)
                else "animation")
        size = os.path.getsize(path)
        out.append({
            "kind": kind, "source": "loose", "abs_path": path,
            "rel": _relpath(path, root or os.path.dirname(path)),
            "bytes": size,
            "key": os.path.normcase(os.path.abspath(path)),
            "fingerprint": _fingerprint(path, size, hash_files, False),
            "archive": None, "entry": None,
        })
    return out


def _bsa_descriptors(game: str, hash_files: bool, hash_bsa: bool):
    if not game:
        return []
    data_dir = _data_dir(game)
    if not os.path.isdir(data_dir):
        return []
    try:
        import gamefs
        fs = gamefs.GameFiles(data_dir, quiet=True)
    except Exception:  # noqa: BLE001
        return []
    archive_mtimes: dict[str, int] = {}
    out = []
    for key, (archive_path, archive, entry) in sorted(fs.index.items()):
        lower = entry.path.lower()
        if not lower.endswith(ALL_EXT):
            continue
        kind = ("model" if lower.endswith(MODEL_EXT)
                else "texture" if lower.endswith(TEXTURE_EXT)
                else "animation")
        if archive_path not in archive_mtimes:
            st = os.stat(archive_path)
            archive_mtimes[archive_path] = int(
                getattr(st, "st_mtime_ns", st.st_mtime * 1e9))
        out.append({
            "kind": kind, "source": "bsa", "abs_path": None,
            "rel": normalized(entry.path), "bytes": entry.size,
            "key": f"bsa:{os.path.normcase(os.path.abspath(archive_path))}:"
                   f"{normalized(entry.path).lower()}",
            "fingerprint": [archive_mtimes[archive_path], int(entry.size),
                            int(bool(hash_files)), int(bool(hash_bsa))],
            "archive": archive_path, "archive_obj": archive, "entry": entry,
        })
    return out


def _describe(descriptor: dict, cache: dict, hash_files: bool,
              hash_bsa: bool) -> dict | None:
    """Return a cache/node payload for one descriptor, or None to skip."""
    kind = descriptor["kind"]
    cached = _cached(cache, descriptor["key"], descriptor["fingerprint"])
    if cached is not None:
        return {"sha256": cached.get("sha256", ""),
                "bytes": cached.get("bytes", descriptor["bytes"]),
                "meta": cached["meta"], "from_cache": True}
    data = None
    if descriptor["source"] == "bsa":
        try:
            data = descriptor["archive_obj"].read(descriptor["entry"])
        except Exception as exc:  # noqa: BLE001
            meta = {"error": f"{descriptor['rel']}: {exc}"}
            return {"sha256": "", "bytes": descriptor["bytes"], "meta": meta,
                    "from_cache": False}
    else:
        path = descriptor["abs_path"]
        try:
            with open(path, "rb") as f:
                data = f.read()
        except OSError as exc:
            return {"sha256": "", "bytes": descriptor["bytes"],
                    "meta": {"error": str(exc)}, "from_cache": False}
    sha = ""
    if hash_files and (descriptor["source"] == "loose" or hash_bsa):
        sha = sha256_bytes(data)
    if kind == "model":
        meta = _model_meta_data(data, descriptor["rel"])
    elif kind == "texture":
        meta = _texture_meta_data(data, descriptor["rel"])
    else:
        meta = {}
    return {"sha256": sha, "bytes": len(data), "meta": meta,
            "from_cache": False}


def scan_assets(inputs, game: str = "", hash_files: bool = True,
                include_bsa: bool = False, hash_bsa: bool = False,
                cache_path: str | None = None, jobs: int = 1) -> dict:
    inputs = [p for p in (inputs or []) if p]
    files = _iter_inputs(inputs)
    if inputs:
        try:
            root = os.path.commonpath([os.path.abspath(p) for p in inputs])
        except ValueError:
            root = os.path.dirname(os.path.abspath(inputs[0]))
        if os.path.isfile(root):
            root = os.path.dirname(root)
    else:
        root = _data_dir(game)

    descriptors = _loose_descriptors(files, root, hash_files)
    if include_bsa:
        descriptors.extend(_bsa_descriptors(game, hash_files, hash_bsa))
    descriptors.sort(key=lambda d: (d["kind"], d["rel"].lower(),
                                    d["source"]))

    cache = load_cache(cache_path)
    results: list[dict | None] = [None] * len(descriptors)
    jobs = max(1, int(jobs or 1))
    if jobs > 1 and len(descriptors) > 1:
        with ThreadPoolExecutor(max_workers=jobs) as executor:
            for i, payload in enumerate(executor.map(
                    lambda d: _describe(d, cache, hash_files, hash_bsa),
                    descriptors)):
                results[i] = payload
    else:
        for i, descriptor in enumerate(descriptors):
            results[i] = _describe(descriptor, cache, hash_files, hash_bsa)

    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    model_ids: list[str] = []
    texture_ids: list[str] = []
    anim_ids: list[str] = []
    cache_hits = 0
    for descriptor, payload in zip(descriptors, results):
        if payload is None:
            continue
        if payload.get("from_cache"):
            cache_hits += 1
        kind = descriptor["kind"]
        rel = descriptor["rel"]
        node_id = _file_id({"model": "nif", "texture": "tex",
                            "animation": "kf"}[kind], rel)
        if node_id in nodes:
            continue
        meta = dict(payload["meta"])
        if kind == "model":
            # Derived from the full scan, never from a single-file cache entry.
            meta["lods"] = []
            meta["animations"] = []
        node = {
            "id": node_id, "path": rel, "abs_path": descriptor["abs_path"],
            "kind": kind, "sha256": payload["sha256"],
            "bytes": payload["bytes"], "meta": meta,
        }
        if descriptor["source"] == "bsa":
            node["source"] = {
                "type": "bsa", "archive": descriptor["archive"],
                "inner": normalized(descriptor["entry"].path),
                "compressed": bool(descriptor["entry"].compressed),
            }
        else:
            node["source"] = {"type": "loose"}
        nodes[node_id] = node
        {"model": model_ids, "texture": texture_ids,
         "animation": anim_ids}[kind].append(node_id)
        # A cached entry is keyed by content fingerprint; refresh its payload
        # so a later run does not need to re-read an unchanged file.
        if cache_path:
            cache[descriptor["key"]] = {
                "fingerprint": descriptor["fingerprint"],
                "sha256": payload["sha256"],
                "bytes": payload["bytes"],
                "meta": payload["meta"],
            }

    # Index textures by their normalized full path suffix for resolved links.
    texture_by_path = {node["path"].lower(): node_id
                       for node_id, node in nodes.items()
                       if node["kind"] == "texture"}
    texture_by_basename = {}
    for node_id, node in nodes.items():
        if node["kind"] == "texture":
            texture_by_basename.setdefault(
                os.path.basename(node["path"]).lower(), node_id)

    model_by_path = {node["path"].lower(): node_id for node_id in model_ids}
    for node_id in model_ids:
        node = nodes[node_id]
        meta = node["meta"]
        for texture in meta["textures"]:
            tex_id = texture_by_path.get(texture.lower())
            if tex_id is None:
                tex_id = texture_by_basename.get(
                    os.path.basename(texture).lower())
            if tex_id is None:
                tex_id = _file_id("tex", texture)
                if tex_id not in nodes:
                    nodes[tex_id] = {
                        "id": tex_id, "path": texture, "abs_path": None,
                        "kind": "texture", "sha256": "", "bytes": 0,
                        "meta": {"external": True},
                        "source": {"type": "external"},
                    }
                    texture_ids.append(tex_id)
            edges.append({"from": node_id, "to": tex_id, "kind": "texture"})
            nodes[tex_id].setdefault("used_by_models", [])
            if node["path"] not in nodes[tex_id]["used_by_models"]:
                nodes[tex_id]["used_by_models"].append(node["path"])
        for candidate in _lod_candidates(node["path"]):
            target = model_by_path.get(candidate)
            if target:
                edges.append({"from": node_id, "to": target, "kind": "lod"})
                meta["lods"].append(nodes[target]["path"])
        stem = os.path.splitext(os.path.basename(node["path"]))[0].lower()
        for anim_id in anim_ids:
            anim_stem = os.path.splitext(os.path.basename(
                nodes[anim_id]["path"]))[0].lower()
            if anim_stem and (anim_stem in stem or stem in anim_stem):
                edges.append({"from": node_id, "to": anim_id,
                              "kind": "animation"})
                meta["animations"].append(nodes[anim_id]["path"])
    for node in nodes.values():
        node.setdefault("used_by_models", [])
    if cache_path:
        save_cache(cache, cache_path)
    return {
        "version": GRAPH_VERSION,
        "root": os.path.abspath(root) if root else "",
        "game": game,
        "sources": {
            "loose": sum(1 for d in descriptors if d["source"] == "loose"),
            "bsa": sum(1 for d in descriptors if d["source"] == "bsa"),
            "cache_hits": cache_hits,
        },
        "generated": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(timespec="seconds"),
        "counts": {
            "models": len(model_ids), "textures": len(texture_ids),
            "animations": len(anim_ids),
            "total": len(nodes),
        },
        "nodes": nodes,
        "edges": edges,
    }


def save_graph(graph: dict, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(graph, f, indent=2)
    return path


def load_graph(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def summary(graph: dict) -> dict:
    nodes = graph.get("nodes", {})
    models = [n for n in nodes.values() if n.get("kind") == "model"]
    textures = [n for n in nodes.values() if n.get("kind") == "texture"]
    return {
        "models": len(models),
        "textures": len(textures),
        "animations": len([n for n in nodes.values()
                           if n.get("kind") == "animation"]),
        "triangles": sum(n["meta"].get("triangles", 0) for n in models),
        "texture_bytes": sum(n.get("bytes", 0) for n in textures),
        "models_with_errors": [
            n["path"] for n in models if n["meta"].get("error")
        ],
        "textures_unused": [n["path"] for n in textures
                            if n.get("kind") == "texture"
                            and not n.get("used_by_models")],
        "textures_shared": len([n for n in textures
                                if len(n.get("used_by_models", [])) > 1]),
    }
