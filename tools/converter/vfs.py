"""Virtual file system resolver for game Data and ordered mod folders.

Resolution order is explicit and deterministic:

1. ``Data`` (the lowest layer);
2. mod folders in the order supplied by the user, later folders winning;
3. loose files always beat archive entries;
4. optional BSA entries from ``Data`` fill paths that no loose file provides.

This is Stage A (direct folders) plus the Stage B MO2 profile reader and a
small Stage C BSA adapter.  Vortex and plugin-aware archive priority are not
modelled yet; the report says so instead of guessing.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Iterable

from . import CONVERTER_SCHEMA_VERSION, CONVERTER_VERSION
from .util import (PathError, file_kind, normalize_virtual, sha256_bytes,
                   sha256_file, sha256_json)

ASSET_EXTENSIONS = (".nif", ".dds", ".png", ".tga", ".kf")
VFS_VERSION = CONVERTER_SCHEMA_VERSION


@dataclass
class Layer:
    """One input root and its priority (higher wins)."""

    name: str
    root: str
    priority: int
    kind: str = "mod"
    source: str = "folder"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "root": os.path.abspath(self.root),
            "priority": self.priority,
            "kind": self.kind,
            "source": self.source,
        }


@dataclass
class ResolvedFile:
    virtual_path: str
    source_path: str
    source_layer: str
    priority: int
    source_type: str = "loose"
    archive: str | None = None
    inner: str | None = None
    bytes: int = 0
    sha256: str = ""
    mtime_ns: int = 0
    shadowed: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return self.virtual_path.lower()

    @property
    def kind(self) -> str | None:
        return file_kind(self.virtual_path)

    def fingerprint(self) -> list:
        content = self.sha256 or f"mtime:{self.mtime_ns}"
        return [self.virtual_path.lower(), content, int(self.bytes),
                self.source_layer, self.priority, self.source_type]

    def to_dict(self, include_abs: bool = True) -> dict:
        value = {
            "virtual_path": self.virtual_path,
            "source_type": self.source_type,
            "source_mod": self.source_layer,
            "source_path": self.source_path if include_abs else None,
            "archive": self.archive,
            "inner": self.inner,
            "priority": self.priority,
            "bytes": self.bytes,
            "sha256": self.sha256,
            "kind": self.kind,
            "shadowed_by": list(self.shadowed),
        }
        if not include_abs:
            value.pop("source_path", None)
        return value


def _walk_files(root: str) -> Iterable[tuple[str, str]]:
    """Yield ``(absolute, relative_posix)`` in deterministic order."""
    for directory, dirs, names in os.walk(root):
        dirs.sort(key=str.lower)
        names.sort(key=str.lower)
        for name in names:
            host = os.path.join(directory, name)
            relative = os.path.relpath(host, root).replace("\\", "/")
            yield host, relative


def _looks_like_game_root(path: str) -> bool:
    return os.path.isdir(os.path.join(path, "Data"))


def _parse_mo2_ini(mo2_root: str) -> dict:
    path = os.path.join(mo2_root, "ModOrganizer.ini")
    if not os.path.isfile(path):
        return {}
    values: dict[str, str] = {}
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            for raw in handle:
                line = raw.strip()
                if not line or line.startswith(("#", ";", "[")) or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                value = value.strip()
                if value.startswith("@ByteArray(") and value.endswith(")"):
                    value = value[len("@ByteArray("):-1]
                values[key.strip().lower()] = value.strip('"')
    except OSError:
        return {}
    return values


def _mo2_paths(path: str) -> tuple[str, str, str | None]:
    """Return ``(mo2_root, profile_dir, data_dir_or_None)``."""
    candidate = os.path.abspath(path)
    if os.path.isfile(candidate) and os.path.basename(candidate).lower() == \
            "modlist.txt":
        profile = os.path.dirname(candidate)
    elif os.path.isdir(candidate) and os.path.isfile(
            os.path.join(candidate, "modlist.txt")):
        profile = candidate
    elif os.path.isdir(candidate) and os.path.isdir(
            os.path.join(candidate, "profiles")):
        profiles = sorted(
            name for name in os.listdir(os.path.join(candidate, "profiles"))
            if os.path.isfile(os.path.join(candidate, "profiles", name,
                                           "modlist.txt")))
        if not profiles:
            raise PathError(f"no MO2 profile with modlist.txt under {path!r}")
        profile = os.path.join(candidate, "profiles", profiles[0])
    else:
        raise PathError(f"not an MO2 profile or instance: {path!r}")

    mo2_root = os.path.dirname(os.path.dirname(profile))
    values = _parse_mo2_ini(mo2_root)
    data_dir = None
    game_path = values.get("gamepath") or values.get("gamepath64")
    if game_path:
        game_path = game_path.replace("/", os.sep)
        possible = os.path.join(game_path, "Data")
        if os.path.isdir(possible):
            data_dir = possible
        elif os.path.isdir(game_path):
            data_dir = game_path
    return mo2_root, profile, data_dir


def _read_modlist(profile_dir: str) -> list[str]:
    """Return enabled mod names in ascending priority (lowest first)."""
    path = os.path.join(profile_dir, "modlist.txt")
    enabled: list[str] = []
    with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
        for raw in handle:
            line = raw.rstrip("\r\n")
            if not line or line.startswith("#"):
                continue
            marker = line[:1]
            name = line[1:].strip() if marker in "+-*" else line.strip()
            if marker == "-" or not name:
                continue
            if name.endswith("_separator"):
                continue
            enabled.append(name)
    # MO2 lists the highest priority first; our layer list is ascending.
    enabled.reverse()
    return enabled


def layers_from_mo2(path: str, data: str | None = None) -> tuple[list[Layer],
                                                                  list[str]]:
    warnings: list[str] = []
    mo2_root, profile, detected_data = _mo2_paths(path)
    mods_dir = os.path.join(mo2_root, "mods")
    if not os.path.isdir(mods_dir):
        raise PathError(f"MO2 mods directory not found: {mods_dir}")
    data_dir = data or detected_data
    if not data_dir:
        warnings.append(
            "MO2 gamePath was not found; supply --data for the game Data folder")
    layers: list[Layer] = []
    if data_dir:
        layers.append(Layer("Data", data_dir, 0, kind="data",
                            source="mo2-gamepath"))
    for index, name in enumerate(_read_modlist(profile), start=1):
        root = os.path.join(mods_dir, name)
        if not os.path.isdir(root):
            warnings.append(f"MO2 mod folder is missing: {name}")
            continue
        layers.append(Layer(name, root, index, kind="mod", source="mo2"))
    if not any(layer.kind == "data" for layer in layers):
        warnings.append("no Data layer was resolved; only mod files are visible")
    warnings.append("MO2 plugin/load-order asset selection is not modelled in v1")
    return layers, warnings


def resolve_layers(source: str | None = None, *, data: str | None = None,
                   mods: Iterable[str] = (), mo2: str | None = None,
                   include_bsa: bool = False, hash_files: bool = True) -> dict:
    """Build layers and resolve the winning virtual file for every path."""
    warnings: list[str] = []
    layers: list[Layer] = []

    if mo2:
        layers, mo2_warnings = layers_from_mo2(mo2, data=data)
        warnings.extend(mo2_warnings)
        data = next((layer.root for layer in layers if layer.kind == "data"),
                    data)
    elif source:
        candidate = os.path.abspath(source)
        if ((os.path.isdir(candidate) and os.path.isfile(
                os.path.join(candidate, "modlist.txt"))) or
                (os.path.isdir(candidate)
                 and os.path.isdir(os.path.join(candidate, "profiles")))):
            layers, mo2_warnings = layers_from_mo2(candidate, data=data)
            warnings.extend(mo2_warnings)
            data = next((layer.root for layer in layers
                         if layer.kind == "data"), data)
        else:
            if _looks_like_game_root(candidate):
                data = data or os.path.join(candidate, "Data")
            else:
                data = data or candidate

    if data and not any(layer.kind == "data" for layer in layers):
        if not os.path.isdir(data):
            raise PathError(f"Data folder does not exist: {data!r}")
        layers.append(Layer("Data", data, 0, kind="data", source="folder"))

    start = max((layer.priority for layer in layers), default=0) + 1
    for index, mod in enumerate(mods, start=start):
        root = os.path.abspath(mod)
        if not os.path.isdir(root):
            raise PathError(f"mod folder does not exist: {mod!r}")
        layers.append(Layer(os.path.basename(root.rstrip("\\/")), root, index,
                            kind="mod", source="folder"))

    if not layers:
        raise PathError("no input layers: supply a Data folder, --mod, or --mo2")

    layers.sort(key=lambda layer: (layer.priority, layer.name.lower()))
    winners: dict[str, ResolvedFile] = {}
    counts = {"loose": 0, "bsa": 0, "shadowed": 0}
    for layer in layers:
        if not os.path.isdir(layer.root):
            warnings.append(f"layer is not a directory: {layer.name}")
            continue
        for host, relative in _walk_files(layer.root):
            try:
                virtual = normalize_virtual(relative)
            except PathError as exc:
                warnings.append(f"{layer.name}: skipped {relative!r}: {exc}")
                continue
            if file_kind(virtual) is None:
                continue
            key = virtual.lower()
            try:
                size = os.path.getsize(host)
                mtime = os.stat(host).st_mtime_ns
            except OSError as exc:
                warnings.append(f"{layer.name}: {virtual}: {exc}")
                continue
            previous = winners.get(key)
            shadowed = []
            if previous is not None:
                shadowed = list(previous.shadowed) + [previous.source_layer]
                counts["shadowed"] += 1
            winners[key] = ResolvedFile(
                virtual_path=virtual, source_path=host,
                source_layer=layer.name, priority=layer.priority,
                source_type="loose", bytes=size, mtime_ns=mtime,
                shadowed=shadowed,
            )
            counts["loose"] += 1

    # Loose files already won.  Archives only fill gaps and never override.
    if include_bsa and data:
        archive_files = _archive_files(data, winners, hash_files, warnings)
        for item in archive_files:
            winners[item.key] = item
            counts["bsa"] += 1
    elif include_bsa and not data:
        warnings.append("--include-bsa ignored: no Data layer was resolved")

    if hash_files:
        for item in winners.values():
            if item.source_type == "loose" and not item.sha256:
                try:
                    item.sha256 = sha256_file(item.source_path)
                except OSError as exc:
                    warnings.append(f"{item.virtual_path}: {exc}")
    else:
        warnings.append(
            "content hashing is disabled; recipe selection and source "
            "integrity checks are limited")

    files = [winners[key] for key in sorted(winners)]
    signature = sha256_json({
        "vfs_version": VFS_VERSION,
        "converter_version": CONVERTER_VERSION,
        "layers": [layer.to_dict() for layer in layers],
        "files": [item.fingerprint() for item in files],
    })
    return {
        "version": VFS_VERSION,
        "converter_version": CONVERTER_VERSION,
        "kind": "ce-lite-resolved-vfs",
        "layers": [layer.to_dict() for layer in layers],
        "files": [item.to_dict() for item in files],
        "counts": {
            "layers": len(layers),
            "files": len(files),
            "loose_candidates": counts["loose"],
            "archive_files": counts["bsa"],
            "shadowed": counts["shadowed"],
            "by_kind": {
                kind: sum(1 for item in files if item.kind == kind)
                for kind in ("model", "texture", "animation")
            },
        },
        "signature": signature,
        "warnings": sorted(set(warnings)),
        "limits": {
            "bsa": bool(include_bsa),
            "plugin_order": False,
            "vortex": False,
            "in_place_edits": False,
        },
    }


def _archive_files(data: str, winners: dict[str, ResolvedFile],
                   hash_files: bool, warnings: list[str]) -> list[ResolvedFile]:
    """Read winning BSA entries lazily, lower priority than all loose files."""
    assets = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "assets")
    import sys
    if assets not in sys.path:
        sys.path.insert(0, assets)
    try:
        import bsa as bsa_mod
    except Exception as exc:  # noqa: BLE001
        warnings.append(f"BSA support unavailable: {exc}")
        return []

    data_dir = data
    if os.path.basename(data_dir).lower() != "data" and os.path.isdir(
            os.path.join(data_dir, "Data")):
        data_dir = os.path.join(data_dir, "Data")
    result: list[ResolvedFile] = []
    archives = sorted(
        name for name in os.listdir(data_dir) if name.lower().endswith(".bsa")
    )
    for name in archives:
        path = os.path.join(data_dir, name)
        try:
            archive = bsa_mod.Bsa(path)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"{name}: {exc}")
            continue
        for entry in archive.entries:
            try:
                virtual = normalize_virtual(entry.path)
            except PathError:
                continue
            if file_kind(virtual) is None:
                continue
            key = virtual.lower()
            if key in winners:
                continue
            sha = ""
            if hash_files:
                try:
                    sha = sha256_bytes(archive.read(entry))
                except Exception as exc:  # noqa: BLE001
                    warnings.append(f"{name}:{virtual}: {exc}")
            result.append(ResolvedFile(
                virtual_path=virtual, source_path=path,
                source_layer="Data", priority=-1, source_type="bsa",
                archive=name, inner=virtual, bytes=entry.size, sha256=sha,
            ))
            winners[key] = result[-1]
    warnings.append(
        "BSA entries use alphabetical archive priority; plugin load order is "
        "not modelled yet")
    return result


def load_resolved(path: str) -> dict:
    from .util import load_json
    value = load_json(path)
    if value.get("kind") != "ce-lite-resolved-vfs":
        raise ValueError(f"not a resolved VFS document: {path}")
    return value


def resolved_signature(resolved: dict) -> str:
    return str(resolved.get("signature") or sha256_json(resolved.get("files")))
