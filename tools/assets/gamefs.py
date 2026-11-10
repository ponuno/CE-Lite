#!/usr/bin/env python3
"""Read-only lookup of game assets across loose files and BSA archives.

``cell_probe.py`` and ``convert_cell.py`` repeatedly ask for NIFs, textures and
model paths.  Re-opening every archive for every request is slow (the FNV
archives total several GiB), so this module builds the archive tables once and
keeps a flat, case-insensitive path index.
"""

from __future__ import annotations

import os
import sys

import bsa as bsa_mod
import convert_textures


class GameFiles:
    def __init__(self, game: str, quiet: bool = False):
        self.game = os.path.abspath(game)
        self.data_dir = os.path.join(self.game, "Data")
        if not os.path.isdir(self.data_dir):
            self.data_dir = self.game
        self.quiet = quiet
        self.archives: list[tuple[str, bsa_mod.Bsa]] = []
        self.index: dict[str, tuple[str, bsa_mod.Bsa, bsa_mod.Entry]] = {}
        self.warnings: list[str] = []
        self._texture_sources = None
        self._scan_archives()

    def _warn(self, text: str) -> None:
        self.warnings.append(text)
        if not self.quiet:
            print(f"warning: {text}", file=sys.stderr)

    def _scan_archives(self) -> None:
        names = sorted(n for n in os.listdir(self.data_dir)
                       if n.lower().endswith(".bsa"))
        for name in names:
            path = os.path.join(self.data_dir, name)
            try:
                archive = bsa_mod.Bsa(path)
            except Exception as exc:  # an unsupported archive must not stop the scan
                self._warn(f"{name}: {exc}")
                continue
            self.archives.append((path, archive))
            for entry in archive.entries:
                key = bsa_mod.normalize(entry.path)
                if key not in self.index:
                    self.index[key] = (path, archive, entry)

    # ---- paths ----------------------------------------------------------

    @staticmethod
    def model_candidates(inner: str) -> list[str]:
        """ESM MODL paths omit the leading ``meshes\\`` that BSA paths use."""
        p = inner.replace("\\", "/").lstrip("/")
        out = [p]
        if not p.lower().startswith("meshes/"):
            out.insert(0, "meshes/" + p)
        return out

    @staticmethod
    def texture_candidates(inner: str) -> list[str]:
        p = inner.replace("\\", "/").lstrip("/")
        # WATR.NNAM and some NIFs store paths as "Data\\Textures\\...";
        # BSA entries and loose files never include the leading Data folder.
        if p.lower().startswith("data/"):
            p = p[5:]
        out = [p]
        if not p.lower().startswith("textures/"):
            out.insert(0, "textures/" + p)
        return out

    def loose_path(self, inner: str) -> str | None:
        rel = inner.replace("\\", "/").lstrip("/")
        host = os.path.join(self.data_dir, *rel.split("/"))
        return host if os.path.isfile(host) else None

    def has_model(self, inner: str) -> bool:
        for candidate in self.model_candidates(inner):
            if self.loose_path(candidate):
                return True
            if bsa_mod.normalize(candidate) in self.index:
                return True
        return False

    def lod_model(self, model: str) -> str | None:
        """Return the game's authored ``_lod.nif`` for a model, if present.

        Fallout ships lower-detail statics next to the full ones
        (``nv_goodspr_home01_lod.nif``).  Using them avoids decimating the
        full mesh and keeps the authored UVs/normals at distance.
        """
        inner = (model or "").replace("\\", "/")
        if not inner.lower().endswith(".nif"):
            return None
        stem = inner[:-4]
        for suffix in ("_lod", "_lod01", "_lod1", "_lod02", "_lod2"):
            candidate = stem + suffix + ".nif"
            if self.has_model(candidate):
                return candidate
        return None

    # ---- reading --------------------------------------------------------

    def read(self, inner: str) -> tuple[bytes, str | None]:
        """Return (bytes, archive_name) for one asset; raise FileNotFoundError."""
        candidates = [inner]
        for candidate in candidates:
            loose = self.loose_path(candidate)
            if loose:
                with open(loose, "rb") as f:
                    return f.read(), None
            entry = self.index.get(bsa_mod.normalize(candidate))
            if entry:
                _path, archive, item = entry
                return archive.read(item), os.path.basename(_path)
        raise FileNotFoundError(inner)

    def read_model(self, modl: str) -> tuple[bytes, str | None, str]:
        last = None
        for candidate in self.model_candidates(modl):
            try:
                data, archive = self.read(candidate)
                return data, archive, candidate
            except FileNotFoundError as exc:
                last = exc
        raise FileNotFoundError(str(last) if last else modl)

    def read_texture_source(self, texture_path: str):
        """Return a ``convert_textures.Source`` or None."""
        for candidate in self.texture_candidates(texture_path):
            loose = self.loose_path(candidate)
            if loose:
                return convert_textures.Source(
                    bsa_mod.normalize(candidate), os.path.getsize(loose), None,
                    None, loose)
            entry = self.index.get(bsa_mod.normalize(candidate))
            if entry:
                path, archive, item = entry
                return convert_textures.Source(
                    bsa_mod.normalize(item.path), item.size, path, item, None,
                    archive)
        return None

    def all_texture_sources(self) -> dict[str, convert_textures.Source]:
        """Index every DDS once: loose files first, then archives by name."""
        if self._texture_sources is not None:
            return self._texture_sources
        sources: dict[str, convert_textures.Source] = {}
        textures_dir = os.path.join(self.data_dir, "textures")
        if os.path.isdir(textures_dir):
            for root, _dirs, files in os.walk(textures_dir):
                for name in files:
                    if not name.lower().endswith(".dds"):
                        continue
                    host = os.path.join(root, name)
                    rel = bsa_mod.normalize(
                        os.path.relpath(host, self.data_dir))
                    sources[rel] = convert_textures.Source(
                        rel, os.path.getsize(host), None, None, host)
        for path, archive in self.archives:
            for entry in archive.entries:
                if not entry.path.lower().endswith(".dds"):
                    continue
                key = bsa_mod.normalize(entry.path)
                if key not in sources:
                    sources[key] = convert_textures.Source(
                        key, entry.size, path, entry, None, archive)
        self._texture_sources = sources
        return sources
