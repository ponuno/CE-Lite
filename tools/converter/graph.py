"""Asset graph builder keyed by virtual path and content hash.

``tools/niflod/asset_graph.py`` already knows how to inspect NIF/DDS content.
This module keeps that inspection but attaches virtual-file-system provenance
and keys nodes by the resolved virtual path, not by a local scan root.
"""

from __future__ import annotations

import os
import sys

from . import CONVERTER_SCHEMA_VERSION, CONVERTER_VERSION
from .util import normalize_virtual, sha256_json

_TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS not in sys.path:
    sys.path.insert(0, _TOOLS)
_ASSETS = os.path.join(_TOOLS, "assets")
if _ASSETS not in sys.path:
    sys.path.insert(0, _ASSETS)

from niflod import asset_graph as _graph  # noqa: E402

GRAPH_VERSION = CONVERTER_SCHEMA_VERSION
_PREFIX = {"model": "nif", "texture": "tex", "animation": "kf"}


def _node_id(kind: str, path: str) -> str:
    return f"{_PREFIX.get(kind, kind)}:{path.lower()}"


def _read_source(item: dict) -> bytes:
    path = item.get("source_path")
    if item.get("source_type") == "loose" and path:
        with open(path, "rb") as handle:
            return handle.read()
    if item.get("source_type") == "bsa":
        import bsa as bsa_mod
        archive_path = path
        archive = bsa_mod.Bsa(archive_path)
        entry = archive.find(item.get("inner") or item["virtual_path"])
        if entry is None:
            raise FileNotFoundError(item.get("inner") or item["virtual_path"])
        return archive.read(entry)
    raise FileNotFoundError(item.get("virtual_path", "?"))


def _texture_key(path: str) -> str:
    value = str(path or "").replace("\\", "/").lstrip("/")
    if value.lower().startswith("data/"):
        value = value[5:]
    try:
        return normalize_virtual(value).lower()
    except Exception:  # noqa: BLE001 - malformed NIF references stay visible
        return value.lower()


def _clean_texture_ref(path: str) -> str:
    value = str(path or "").replace("\\", "/").lstrip("/")
    if value.lower().startswith("data/"):
        value = value[5:]
    return value


def _model_meta(data: bytes, path: str) -> dict:
    return _graph._model_meta_data(data, path)


def _texture_meta(data: bytes, path: str) -> dict:
    return _graph._texture_meta_data(data, path)


def _lod_candidates(path: str) -> list[str]:
    return _graph._lod_candidates(path)


def build_graph(resolved: dict, *, include_external: bool = True) -> dict:
    files = list(resolved.get("files") or [])
    nodes: dict[str, dict] = {}
    edges: list[dict] = []
    warnings: list[str] = []
    cache: dict[str, object] = {}

    ordered = sorted(files, key=lambda item: (
        item.get("kind") or "", item["virtual_path"].lower()))
    for item in ordered:
        kind = item.get("kind")
        if kind not in _PREFIX:
            continue
        path = item["virtual_path"]
        node_id = _node_id(kind, path)
        if node_id in nodes:
            warnings.append(f"duplicate virtual path: {path}")
            continue
        meta: dict = {}
        try:
            data = _read_source(item)
            if kind == "model":
                meta = _model_meta(data, path)
            elif kind == "texture":
                meta = _texture_meta(data, path)
        except Exception as exc:  # noqa: BLE001 - a broken asset is reportable
            meta = {"error": str(exc)}
        nodes[node_id] = {
            "id": node_id,
            "path": path,
            "abs_path": item.get("source_path"),
            "kind": kind,
            "sha256": item.get("sha256", ""),
            "bytes": item.get("bytes", 0),
            "meta": meta,
            "provenance": {
                "virtual_path": path,
                "source_type": item.get("source_type", "loose"),
                "source_mod": item.get("source_mod"),
                "source_path": item.get("source_path"),
                "archive": item.get("archive"),
                "inner": item.get("inner"),
                "priority": item.get("priority", 0),
                "sha256": item.get("sha256", ""),
            },
        }
        cache[path.lower()] = data

    models = [nid for nid, node in nodes.items() if node["kind"] == "model"]
    animations = [nid for nid, node in nodes.items()
                  if node["kind"] == "animation"]
    texture_by_path = {node["path"].lower(): nid for nid, node in nodes.items()
                       if node["kind"] == "texture"}
    texture_by_basename: dict[str, str] = {}
    for nid, node in nodes.items():
        if node["kind"] == "texture":
            texture_by_basename.setdefault(
                os.path.basename(node["path"]).lower(), nid)
    model_by_path = {nodes[nid]["path"].lower(): nid for nid in models}

    for node_id in models:
        node = nodes[node_id]
        meta = node["meta"]
        for raw in meta.get("textures", []) or []:
            texture = _clean_texture_ref(raw)
            key = _texture_key(texture)
            tex_id = texture_by_path.get(key)
            if tex_id is None:
                tex_id = texture_by_basename.get(
                    os.path.basename(key).lower())
            if tex_id is None:
                if not include_external:
                    continue
                tex_id = _node_id("texture", key)
                if tex_id not in nodes:
                    nodes[tex_id] = {
                        "id": tex_id,
                        "path": key,
                        "abs_path": None,
                        "kind": "texture",
                        "sha256": "",
                        "bytes": 0,
                        "meta": {"external": True},
                        "provenance": {"virtual_path": key,
                                       "source_type": "external"},
                    }
            edges.append({"from": node_id, "to": tex_id,
                          "kind": "texture"})
            nodes[tex_id].setdefault("used_by_models", [])
            if node["path"] not in nodes[tex_id]["used_by_models"]:
                nodes[tex_id]["used_by_models"].append(node["path"])
        for candidate in _lod_candidates(node["path"]):
            target = model_by_path.get(candidate)
            if target:
                edges.append({"from": node_id, "to": target, "kind": "lod"})
                meta.setdefault("lods", []).append(nodes[target]["path"])
        stem = os.path.splitext(os.path.basename(node["path"]))[0].lower()
        for anim_id in animations:
            anim_stem = os.path.splitext(os.path.basename(
                nodes[anim_id]["path"]))[0].lower()
            if anim_stem and (anim_stem in stem or stem in anim_stem):
                edges.append({"from": node_id, "to": anim_id,
                              "kind": "animation"})
                meta.setdefault("animations", []).append(
                    nodes[anim_id]["path"])

    for node in nodes.values():
        node.setdefault("used_by_models", [])
        if node["kind"] == "model":
            node["meta"].setdefault("lods", [])
            node["meta"].setdefault("animations", [])
    edges.sort(key=lambda item: (item["from"], item["kind"], item["to"]))
    sorted_nodes = {key: nodes[key] for key in sorted(nodes)}

    return {
        "version": GRAPH_VERSION,
        "converter_version": CONVERTER_VERSION,
        "kind": "ce-lite-asset-graph",
        "vfs": {
            "signature": resolved.get("signature"),
            "layers": resolved.get("layers", []),
            "counts": resolved.get("counts", {}),
            "warnings": resolved.get("warnings", []),
        },
        "counts": {
            "models": sum(1 for node in sorted_nodes.values()
                          if node["kind"] == "model"),
            "textures": sum(1 for node in sorted_nodes.values()
                            if node["kind"] == "texture"),
            "animations": sum(1 for node in sorted_nodes.values()
                              if node["kind"] == "animation"),
            "total": len(sorted_nodes),
        },
        "nodes": sorted_nodes,
        "edges": edges,
        "warnings": sorted(set(warnings)),
    }


def summary(graph: dict) -> dict:
    return _graph.summary(graph)


def lean_nodes(graph: dict) -> dict:
    """Return nodes without local absolute paths, for portable reports."""
    result = {}
    for node_id, node in graph.get("nodes", {}).items():
        copy = dict(node)
        copy.pop("abs_path", None)
        provenance = dict(copy.get("provenance") or {})
        provenance.pop("source_path", None)
        copy["provenance"] = provenance
        result[node_id] = copy
    return result


def graph_signature(graph: dict) -> str:
    payload = {
        "vfs": (graph.get("vfs") or {}).get("signature"),
        "nodes": [
            [node.get("path"), node.get("sha256"), node.get("kind")]
            for node in sorted(graph.get("nodes", {}).values(),
                               key=lambda item: item.get("path", "").lower())
        ],
        "edges": graph.get("edges", []),
    }
    return sha256_json(payload)


def node_by_path(graph: dict, virtual_path: str) -> dict | None:
    wanted = virtual_path.lower()
    for node in graph.get("nodes", {}).values():
        if node.get("path", "").lower() == wanted:
            return node
    return None


__all__ = ["build_graph", "summary", "lean_nodes", "graph_signature",
           "node_by_path"]
