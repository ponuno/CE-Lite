#!/usr/bin/env python3
"""Safely normalize text files to LF line endings.

The old one-liner ``open(path, "wb").write(open(path, "rb").read()...)`` first
truncates the destination and then reads the source, so it silently destroys
files. This tool never does that:

1. read the whole file into memory;
2. close the handle;
3. optionally write a backup;
4. write the new bytes to a temporary file in the same directory;
5. atomically replace the original with ``os.replace``.

Binary files (NUL byte in the first 8 KiB) are skipped. Directories are walked
with a deterministic order, and VCS/generated folders can be excluded.
"""

from __future__ import annotations

import argparse
import os
import sys
import tempfile

TEXT_EXTENSIONS = (
    ".py", ".pyi", ".json", ".jsonl", ".md", ".txt", ".toml", ".yml", ".yaml",
    ".cfg", ".ini", ".c", ".h", ".cpp", ".hpp", ".cs", ".js", ".ts", ".xml",
    ".html", ".css", ".sh", ".ps1", ".cmake",
)
SKIP_DIRS = {".git", "__pycache__", ".mypy_cache", ".pytest_cache",
             "node_modules", ".tmp", "variants", "outputs"}


def is_text_name(path: str) -> bool:
    return os.path.splitext(path)[1].lower() in TEXT_EXTENSIONS


def looks_binary(data: bytes) -> bool:
    return b"\0" in data[:8192]


def normalize_bytes(data: bytes) -> bytes:
    """Return data with CRLF/CR converted to LF; bytes otherwise unchanged."""
    return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")


def iter_files(paths, include_all: bool = False, follow: bool = False):
    seen = set()
    for item in paths:
        item = os.path.abspath(item)
        if os.path.isdir(item):
            for root, dirs, names in os.walk(item, followlinks=follow):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
                for name in sorted(names):
                    path = os.path.join(root, name)
                    key = os.path.normcase(os.path.abspath(path))
                    if key in seen:
                        continue
                    if include_all or is_text_name(path):
                        seen.add(key)
                        yield path
        elif os.path.isfile(item):
            key = os.path.normcase(item)
            if key not in seen:
                seen.add(key)
                yield item
        else:
            raise FileNotFoundError(item)


def atomic_write(path: str, data: bytes) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".eol-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def normalize_file(path: str, dry_run: bool = False,
                   backup: bool = False, check: bool = False) -> dict:
    with open(path, "rb") as f:
        original = f.read()
    if looks_binary(original):
        return {"path": path, "status": "skipped_binary", "changed": False}
    updated = normalize_bytes(original)
    if updated == original:
        return {"path": path, "status": "unchanged", "changed": False,
                "bytes": len(original)}
    if dry_run or check:
        return {"path": path, "status": "would_change", "changed": True,
                "bytes_before": len(original), "bytes_after": len(updated)}
    if backup:
        backup_path = path + ".eolbak"
        with open(backup_path, "wb") as f:
            f.write(original)
    atomic_write(path, updated)
    return {"path": path, "status": "changed", "changed": True,
            "bytes_before": len(original), "bytes_after": len(updated),
            "backup": path + ".eolbak" if backup else None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="normalize-eol",
        description="Safe CRLF/CR -> LF normalization (read, close, write).")
    ap.add_argument("paths", nargs="+", help="files or directories")
    ap.add_argument("--dry-run", action="store_true",
                    help="report changes without writing")
    ap.add_argument("--check", action="store_true",
                    help="exit 1 if any file would change")
    ap.add_argument("--backup", action="store_true",
                    help="write <file>.eolbak before replacing")
    ap.add_argument("--all", action="store_true",
                    help="process every file, not only known text extensions")
    args = ap.parse_args(argv)
    if args.dry_run and args.check:
        print("error: --dry-run and --check are mutually exclusive",
              file=sys.stderr)
        return 2
    results = []
    for path in iter_files(args.paths, include_all=args.all):
        results.append(normalize_file(
            path, dry_run=args.dry_run, backup=args.backup,
            check=args.check))
    changed = sum(1 for r in results if r["changed"])
    for result in results:
        if result["status"] in ("changed", "would_change"):
            print(f"{result['status']}: {result['path']}")
    skipped = sum(1 for r in results if r["status"] == "skipped_binary")
    print(f"{len(results)} files, {changed} changed, {skipped} binary skipped")
    if args.check and changed:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
