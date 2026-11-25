"""Asset-pack source resolution through the existing converter VFS."""

from __future__ import annotations

import os

from . import ensure_tools_path
from ..errors import Unsupported, ValidationError


def _vfs():
    ensure_tools_path()
    import converter.vfs as vfs
    return vfs


def normalize_sources(sources: dict | None) -> dict:
    value = dict(sources or {})
    data = value.get("data")
    if data:
        data = os.path.abspath(os.path.expanduser(str(data)))
        if not os.path.isdir(data):
            raise ValidationError(f"Data folder does not exist: {data}")
    mods = []
    raw_mods = value.get("mods") or []
    if isinstance(raw_mods, str):
        raw_mods = [raw_mods]
    if not isinstance(raw_mods, (list, tuple)):
        raise ValidationError("mods must be a list of folders")
    for mod in raw_mods:
        mod_path = os.path.abspath(os.path.expanduser(str(mod)))
        if not os.path.isdir(mod_path):
            raise ValidationError(f"mod folder does not exist: {mod_path}")
        mods.append(mod_path)
    mo2 = value.get("mo2")
    if mo2:
        mo2 = os.path.abspath(os.path.expanduser(str(mo2)))
        if not os.path.exists(mo2):
            raise ValidationError(f"MO2 profile does not exist: {mo2}")
        if os.path.isdir(mo2) and os.path.isdir(
                os.path.join(mo2, "profiles")) and not os.path.isfile(
                    os.path.join(mo2, "modlist.txt")):
            raise ValidationError(
                "this is an MO2 installation with multiple profiles; choose "
                "an explicit profile directory instead of guessing")
    if not data and not mo2:
        raise ValidationError("an asset pack needs a Data folder or MO2 profile")
    return {
        "data": data,
        "mods": mods,
        "mo2": mo2,
        "include_bsa": bool(value.get("include_bsa", False)),
    }


def resolve_pack(sources: dict, *, hash_files: bool = True) -> dict:
    """Return the VFS result plus private source paths for workers."""
    vfs = _vfs()
    value = normalize_sources(sources)
    try:
        resolved = vfs.resolve_layers(
            data=value["data"], mods=value["mods"], mo2=value["mo2"],
            include_bsa=value["include_bsa"], hash_files=hash_files)
    except Exception as exc:  # noqa: BLE001 - converter has its own errors
        raise ValidationError(f"source resolution failed: {exc}") from exc
    files = []
    for item in resolved["files"]:
        entry = dict(item)
        files.append(entry)
    return {
        "vfs": resolved,
        "files": files,
        "sources": value,
    }


def portable_snapshot(resolved: dict, *, selected: list[str] | None = None) -> dict:
    vfs = resolved["vfs"]
    wanted = set(selected or [])
    files = []
    for item in resolved["files"]:
        if item.get("kind") != "model":
            continue
        if wanted and item["virtual_path"] not in wanted:
            continue
        files.append({
            "virtual_path": item["virtual_path"],
            "kind": item.get("kind"),
            "bytes": item.get("bytes"),
            "sha256": item.get("sha256"),
            "source_layer": item.get("source_mod"),
            "source_type": item.get("source_type"),
            "archive": item.get("archive"),
            "shadowed_by": list(item.get("shadowed_by") or []),
        })
    layers = [{
        "name": layer.get("name"),
        "priority": layer.get("priority"),
        "kind": layer.get("kind"),
        "source": layer.get("source"),
        "root": os.path.basename(str(layer.get("root") or "").rstrip("\\/")),
    } for layer in vfs.get("layers") or []]
    return {
        "schema_version": 1,
        "kind": "asset_pack",
        "vfs_version": vfs.get("version"),
        "signature": vfs.get("signature"),
        "layers": layers,
        "files": files,
        "counts": vfs.get("counts"),
        "warnings": vfs.get("warnings"),
        "limits": vfs.get("limits"),
        "selected": len(files),
        "total_models": len([item for item in resolved["files"]
                             if item.get("kind") == "model"]),
    }


def model_sources(resolved: dict, *, limit: int = 8,
                  max_bytes: int = 64 * 1024 * 1024) -> list[dict]:
    items = [item for item in resolved["files"]
             if item.get("kind") == "model"
             and int(item.get("bytes") or 0) <= max_bytes]
    items.sort(key=lambda item: item["virtual_path"].lower())
    return items[:max(1, min(32, int(limit)))]


def source_by_virtual_path(resolved: dict, virtual_path: str):
    key = virtual_path.replace("\\", "/").lower()
    for item in resolved["files"]:
        if item["virtual_path"].lower() == key:
            return item
    return None
