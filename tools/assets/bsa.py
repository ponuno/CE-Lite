#!/usr/bin/env python3
"""Bethesda BSA (v104/v105) reader that is enough for Fallout: New Vegas.

Layout used by Oblivion, Fallout 3, Fallout: New Vegas (version 104) and
Skyrim (version 105):

    header (36 bytes)
    folder records (16 bytes each)
    folder-name + file-record block, one block per folder:
        bzstring folder name, then `count` file records (16 bytes each)
    file-name table: `file_name_length` bytes of NUL-terminated base names,
        one per file, in folder/file order
    file data

Fallout 3/NV archives set archive flag 0x100 ("embedded file names").  The
folder record offset is then stored as

    folder_name_offset + total_file_name_length

and every file's data block starts with a bzstring holding its full path.
Both quirks are handled below.

Usage:
    python bsa.py list <archive.bsa> [--filter GLOB] [--limit N]
    python bsa.py extract <archive.bsa> <inner/path> <output>
    python bsa.py extract-many <archive.bsa> <output-dir> [--filter GLOB]
"""

from __future__ import annotations

import argparse
import fnmatch
import os
import struct
import sys
import zlib

HEADER = struct.Struct("<4sIIIIIIII")
FOLDER = struct.Struct("<QII")
FILE = struct.Struct("<QII")

MAGIC = b"BSA\0"

FLAG_FOLDERS = 0x1
FLAG_FILES = 0x2
FLAG_COMPRESSED = 0x4
FLAG_RETAIN_DIRNAMES = 0x8
FLAG_RETAIN_FILENAMES = 0x10
FLAG_RETAIN_FILEOFFSETS = 0x20
FLAG_XBOX360 = 0x40
FLAG_RETAIN_STRINGS = 0x80
FLAG_EMBED_FILENAMES = 0x100
FLAG_XMEM = 0x200

COMPRESSED_BIT = 1 << 30
SIZE_MASK = COMPRESSED_BIT - 1


class BsaError(Exception):
    pass


class Entry:
    __slots__ = ("path", "size", "offset", "compressed", "embedded")

    def __init__(self, path: str, size: int, offset: int, compressed: bool,
                 embedded: bool):
        self.path = path
        self.size = size
        self.offset = offset
        self.compressed = compressed
        self.embedded = embedded

    def __repr__(self) -> str:
        return (f"Entry({self.path!r}, size={self.size}, offset={self.offset}, "
                f"compressed={self.compressed})")


def normalize(path: str) -> str:
    return path.replace("\\", "/").lstrip("/").lower()


def _read_bzstring(f) -> str:
    """Length-prefixed string; the length includes the terminating NUL."""
    n = f.read(1)
    if not n:
        raise BsaError("truncated bzstring length")
    length = n[0]
    raw = f.read(length)
    if len(raw) != length:
        raise BsaError("truncated bzstring")
    return raw.split(b"\0", 1)[0].decode("cp1252", "replace")


def _read_zstring(f) -> str:
    raw = bytearray()
    while True:
        c = f.read(1)
        if not c:
            raise BsaError("truncated zstring")
        if c == b"\0":
            break
        raw += c
    return raw.decode("cp1252", "replace")


class Bsa:
    def __init__(self, path: str):
        self.path = path
        self.version = 0
        self.flags = 0
        self.data_offset = 0
        self.file_flags = 0
        self.folders: list[tuple[str, int, int]] = []
        self.entries: list[Entry] = []
        with open(path, "rb") as f:
            self._read_header(f)
            if self.version not in (104, 105):
                raise BsaError(
                    f"{path}: unsupported BSA version {self.version} (expected 104 or 105)")
            if self.flags & FLAG_XBOX360:
                raise BsaError(f"{path}: Xbox 360 archives are not supported")
            if self.flags & FLAG_XMEM:
                raise BsaError(f"{path}: XMem-compressed archives are not supported")
            if not self.flags & FLAG_FOLDERS or not self.flags & FLAG_FILES:
                raise BsaError(f"{path}: archive has no folder or file table")
            self._read_tables(f)
        self._index: dict[str, Entry] = {
            normalize(entry.path): entry for entry in self.entries
        }

    def _read_header(self, f) -> None:
        raw = f.read(HEADER.size)
        if len(raw) != HEADER.size:
            raise BsaError(f"{self.path}: file is too short for a BSA header")
        (magic, version, data_offset, flags, folder_count, file_count,
         folder_name_len, file_name_len, file_flags) = HEADER.unpack(raw)
        if magic != MAGIC:
            raise BsaError(f"{self.path}: not a BSA archive")
        self.version = version
        self.data_offset = data_offset
        self.flags = flags
        self.file_flags = file_flags
        self.folder_count = folder_count
        self.file_count = file_count
        self.folder_name_len = folder_name_len
        self.file_name_len = file_name_len

    def _foldername_pos(self, stored_offset: int, sequential: int) -> int:
        # FNV stores folder-name offset + total file-name length.
        if self.file_name_len and stored_offset >= self.file_name_len:
            return stored_offset - self.file_name_len
        return sequential

    def _read_tables(self, f) -> None:
        f.seek(HEADER.size)
        raw = f.read(FOLDER.size * self.folder_count)
        if len(raw) != FOLDER.size * self.folder_count:
            raise BsaError(f"{self.path}: truncated folder table")
        folder_records = [FOLDER.unpack_from(raw, i * FOLDER.size)
                          for i in range(self.folder_count)]

        pos = HEADER.size + self.folder_count * FOLDER.size
        flat_files: list[tuple[str, int, int, int]] = []  # folder, raw_size, offset, compressed_bit
        for _hash, count, stored_offset in folder_records:
            f.seek(pos)
            name_pos = self._foldername_pos(stored_offset, pos)
            if name_pos != pos:
                f.seek(name_pos)
                name = _read_bzstring(f)
                f.seek(pos)
            else:
                name = _read_bzstring(f)

            for _ in range(count):
                rec = f.read(FILE.size)
                if len(rec) != FILE.size:
                    raise BsaError(f"{self.path}: truncated file table in {name!r}")
                _fhash, raw_size, data_off = FILE.unpack(rec)
                flat_files.append((name, raw_size, data_off, raw_size & COMPRESSED_BIT))
            pos = f.tell()
            self.folders.append((name, count, stored_offset))

        # The file-name table follows the folder block and has file_name_len
        # bytes; every name is a NUL-terminated base name in file order.
        names: list[str] = []
        if self.file_name_len:
            f.seek(pos)
            end = pos + self.file_name_len
            while f.tell() < end:
                names.append(_read_zstring(f))
        if len(names) != len(flat_files):
            if len(names) > len(flat_files) and not any(names[len(flat_files):]):
                names = names[: len(flat_files)]
            elif names:
                raise BsaError(
                    f"{self.path}: {len(names)} file names for {len(flat_files)} records")
            else:
                names = [""] * len(flat_files)

        compressed_archive = bool(self.flags & FLAG_COMPRESSED)
        for (folder, raw_size, data_off, compressed_bit), name in zip(flat_files, names):
            path = f"{folder}\\{name}" if name else folder
            self.entries.append(Entry(
                path,
                raw_size & SIZE_MASK,
                data_off,
                bool(compressed_bit) or compressed_archive,
                bool(self.flags & FLAG_EMBED_FILENAMES),
            ))

    def find(self, inner_path: str) -> Entry | None:
        return self._index.get(normalize(inner_path))

    def glob(self, pattern: str) -> list[Entry]:
        pat = normalize(pattern)
        return [e for e in self.entries if fnmatch.fnmatchcase(normalize(e.path), pat)]

    def read(self, entry: Entry, max_output_bytes: int | None = None) -> bytes:
        with open(self.path, "rb") as f:
            f.seek(entry.offset)
            remaining = entry.size
            embedded_path = None
            if entry.embedded:
                n = f.read(1)
                if not n:
                    raise BsaError(f"{self.path}: truncated name for {entry.path!r}")
                length = n[0]
                embedded_path = f.read(length).split(b"\0", 1)[0]
                remaining -= 1 + length
            raw = f.read(remaining)
        if len(raw) != remaining:
            raise BsaError(
                f"{self.path}: truncated data for {entry.path!r} "
                f"at {entry.offset} (want {remaining}, got {len(raw)})")
        if not entry.compressed:
            if max_output_bytes is not None and len(raw) > max_output_bytes:
                raise BsaError(
                    f"{self.path}: {entry.path!r} exceeds the output limit")
            return raw
        if len(raw) < 4:
            raise BsaError(f"{self.path}: compressed entry {entry.path!r} is too short")
        uncompressed = struct.unpack_from("<I", raw, 0)[0]
        if max_output_bytes is not None and uncompressed > max_output_bytes:
            raise BsaError(
                f"{self.path}: {entry.path!r} expands to {uncompressed} "
                f"bytes (limit {max_output_bytes})")
        try:
            if max_output_bytes is None:
                data = zlib.decompress(raw[4:])
            else:
                stream = zlib.decompressobj()
                data = stream.decompress(
                    raw[4:], max_output_bytes + 1)
                if len(data) > max_output_bytes or stream.unconsumed_tail:
                    raise BsaError(
                        f"{self.path}: {entry.path!r} exceeds the output limit")
                data += stream.flush()
                if len(data) > max_output_bytes:
                    raise BsaError(
                        f"{self.path}: {entry.path!r} exceeds the output limit")
        except zlib.error as exc:
            raise BsaError(f"{self.path}: {entry.path!r}: {exc}") from exc
        if len(data) != uncompressed:
            raise BsaError(
                f"{self.path}: {entry.path!r}: expected {uncompressed} bytes, "
                f"got {len(data)}")
        if embedded_path is not None:
            stored = normalize(embedded_path.decode("cp1252", "replace"))
            if stored != normalize(entry.path):
                print(
                    f"warning: {self.path}: name table says {entry.path!r}, "
                    f"data block says {stored!r}",
                    file=sys.stderr,
                )
        return data


_ARCHIVE_CACHE: dict[str, "Bsa"] = {}


def open_cached(path: str) -> "Bsa":
    """Return a shared read-only :class:`Bsa` for ``path``.

    ``Bsa`` parses the whole folder/file table in its constructor and
    ``read()`` re-opens the file per call, so one instance per archive is
    safe to share and avoids re-parsing the table for every entry.
    """
    key = os.path.abspath(path)
    archive = _ARCHIVE_CACHE.get(key)
    if archive is None:
        archive = Bsa(key)
        _ARCHIVE_CACHE[key] = archive
    return archive


def clear_archive_cache() -> None:
    _ARCHIVE_CACHE.clear()


def _iter_archives(game_dir: str):
    data_dir = os.path.join(game_dir, "Data")
    if not os.path.isdir(data_dir):
        data_dir = game_dir
    for name in sorted(os.listdir(data_dir)):
        if name.lower().endswith(".bsa"):
            yield os.path.join(data_dir, name)


def host_path(value: str) -> str:
    if value and os.sep == "/":
        return value.replace("\\", "/")
    return value


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="List and extract Bethesda BSA files.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_list = sub.add_parser("list", help="list entries")
    p_list.add_argument("archive")
    p_list.add_argument("--filter", default="*")
    p_list.add_argument("--limit", type=int, default=0)

    p_one = sub.add_parser("extract", help="extract one entry")
    p_one.add_argument("archive")
    p_one.add_argument("inner")
    p_one.add_argument("output")

    p_many = sub.add_parser("extract-many", help="extract many entries")
    p_many.add_argument("archive")
    p_many.add_argument("output_dir")
    p_many.add_argument("--filter", default="*")
    p_many.add_argument("--limit", type=int, default=0)

    args = ap.parse_args(argv)
    args.archive = host_path(args.archive)
    if getattr(args, "output", None):
        args.output = host_path(args.output)
    if getattr(args, "output_dir", None):
        args.output_dir = host_path(args.output_dir)

    if args.cmd == "list":
        bsa = Bsa(args.archive)
        entries = bsa.glob(args.filter) if args.filter != "*" else bsa.entries
        for i, e in enumerate(entries):
            if args.limit and i >= args.limit:
                print(f"... ({len(entries) - i} more)")
                break
            print(f"{e.size:>12}  {e.path}")
        print(f"{len(entries)} entries", file=sys.stderr)
        return 0

    if args.cmd == "extract":
        bsa = Bsa(args.archive)
        entry = bsa.find(args.inner)
        if not entry:
            print(f"error: {args.inner!r} not found in {args.archive}", file=sys.stderr)
            return 1
        data = bsa.read(entry)
        parent = os.path.dirname(os.path.abspath(args.output))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(args.output, "wb") as f:
            f.write(data)
        print(f"{args.output}: {len(data)} bytes")
        return 0

    bsa = Bsa(args.archive)
    entries = bsa.glob(args.filter) if args.filter != "*" else bsa.entries
    if args.limit:
        entries = entries[: args.limit]
    for e in entries:
        rel = normalize(e.path)
        dest = os.path.join(args.output_dir, *rel.split("/"))
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, "wb") as f:
            f.write(bsa.read(e))
    print(f"extracted {len(entries)} entries to {args.output_dir}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
