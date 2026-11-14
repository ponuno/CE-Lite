#!/usr/bin/env python3
"""Reading TES4/ESM files: records, groups, subrecords.

The converter (``tools/assets/esm.py``) already walks this format for cells and
models.  This module is the gameplay-side reader: it exposes *every* record with
the group it belongs to, because dialogue is not addressed by FormID alone -
``INFO`` records live in a group whose label is the parent ``DIAL`` FormID, and
without that label a topic and its replies cannot be put back together.

What it validates, and why:

* A group's size field counts the 24-byte group header; a record's does not.
  Treating them the same walks off the end of the first group and silently
  loses most of the file, so the two are read separately.
* A compressed record stores ``u32 uncompressed_size`` followed by a zlib
  stream.  A record that fails to inflate is reported, not replaced with empty
  bytes, so "the record is empty" and "the record is corrupt" stay distinct.
* A subrecord can exceed 64 KiB; ``XXXX`` carries its real length.  It is
  honoured, otherwise a large script is silently truncated.

The reader is read-only and holds one ``mmap`` at a time.  It does not decode
record fields; ``records.py`` does that.
"""
from __future__ import annotations

import mmap
import os
import struct
import sys
import zlib
from dataclasses import dataclass, field

RECORD_HEADER = struct.Struct("<4sIIIIHH")   # sig, size, flags, formid, vc, fv, unk
# The group header is 24 bytes; the first 16 hold everything the reader needs
# (signature, total size including the header, label, type, stamp).
GROUP_HEADER = struct.Struct("<4sI4sHH")
GROUP_HEADER_SIZE = 24
SUB_HEADER = struct.Struct("<4sH")

FLAG_COMPRESSED = 0x00040000

# Group types that matter when reading gameplay records.  A topic's replies are
# in a type-7 group labelled with the DIAL FormID; everything else is just a
# navigation container.
GROUP_TOP = 0
GROUP_WORLD_CHILDREN = 1
GROUP_TOPIC_CHILDREN = 7


class EsmError(Exception):
    pass


@dataclass(slots=True)
class Record:
    signature: str          # four-character signature, e.g. "QUST"
    form_id: int            # FormID as stored in the file (no load-order fixup)
    flags: int
    payload: bytes
    group: bytes = b""      # label of the innermost enclosing GRUP
    group_type: int = 0
    offset: int = 0

    @property
    def subrecords(self) -> "list[tuple[bytes, bytes]]":
        return list(iter_subrecords(self.payload))


def iter_subrecords(body: bytes):
    """Yield ``(type, payload)`` pairs, honouring the ``XXXX`` size extension."""
    p = 0
    n = len(body)
    while p + SUB_HEADER.size <= n:
        stype, size = SUB_HEADER.unpack_from(body, p)
        p += SUB_HEADER.size
        if stype == b"XXXX":
            if p + 4 > n:
                return
            real = struct.unpack_from("<I", body, p)[0]
            p += 4
            if p + SUB_HEADER.size > n:
                return
            stype, _ = SUB_HEADER.unpack_from(body, p)
            p += SUB_HEADER.size
            end = min(p + real, n)
            yield stype, body[p:end]
            p = end
            continue
        end = p + size
        if end > n:
            # A truncated final subrecord is data damage, not a reason to drop
            # the whole record; hand out what is there and stop.
            yield stype, body[p:n]
            return
        yield stype, body[p:end]
        p = end


def _inflate(record: bytes) -> bytes:
    if len(record) < 4:
        raise EsmError("compressed record is shorter than its size field")
    size = struct.unpack_from("<I", record, 0)[0]
    try:
        data = zlib.decompress(record[4:])
    except zlib.error as exc:
        raise EsmError(f"zlib: {exc}") from exc
    if len(data) != size:
        raise EsmError(f"inflated {len(data)} bytes, header says {size}")
    return data


def iter_records(path: str, signatures=None, on_error=None):
    """Yield every record, depth first, with its enclosing group label.

    ``signatures`` filters by record type (a set of ``bytes`` or ``str``); it
    only saves time, the walk itself is the same.  Compressed records are
    inflated; a corrupt one is reported through ``on_error(record, error)`` and
    skipped.
    """
    if signatures is not None:
        signatures = {s.encode("ascii") if isinstance(s, str) else s
                      for s in signatures}
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            yield from _walk(mm, 0, size, signatures, b"", GROUP_TOP, path,
                             on_error)


def _walk(mm, start, end, signatures, group, group_type, path, on_error):
    p = start
    while p + RECORD_HEADER.size <= end:
        sig, rsize, flags, form_id, _vc, _fv, _unk = RECORD_HEADER.unpack_from(mm, p)
        if sig == b"GRUP":
            if p + GROUP_HEADER_SIZE > end:
                return
            _g, gsize, label, gtype, _stamp = GROUP_HEADER.unpack_from(mm, p)
            if gsize < GROUP_HEADER_SIZE or p + gsize > end:
                return
            yield from _walk(mm, p + GROUP_HEADER_SIZE, p + gsize, signatures,
                             label, gtype, path, on_error)
            p += gsize
            continue

        body_start = p + RECORD_HEADER.size
        body_end = body_start + rsize
        if body_end > end:
            return
        if signatures is None or sig in signatures:
            raw = mm[body_start:body_end]
            if flags & FLAG_COMPRESSED:
                try:
                    raw = _inflate(raw)
                except EsmError as exc:
                    if on_error is not None:
                        on_error((p, sig, form_id), exc)
                    p = body_end
                    continue
            yield Record(sig.decode("latin-1"), form_id, flags, raw, group,
                         group_type, p)
        p = body_end


def cstring(data: bytes) -> str:
    """Decode a NUL-terminated latin-1 string, stopping at the first NUL."""
    i = data.find(b"\0")
    return (data[:i] if i >= 0 else data).decode("latin-1")


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = [os.environ.get(
            "FNV_ESM",
            r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnv\Data\FalloutNV.esm")]
    path = argv[0]
    if not os.path.exists(path):
        print(f"no ESM at {path}; pass one as an argument or set FNV_ESM",
              file=sys.stderr)
        return 2
    counts: dict[str, int] = {}
    bad = []
    for rec in iter_records(path, on_error=lambda r, e: bad.append((r, str(e)))):
        counts[rec.signature] = counts.get(rec.signature, 0) + 1
    print(f"{path}: {sum(counts.values())} records, {len(counts)} types, "
          f"{len(bad)} unreadable")
    for sig, n in sorted(counts.items(), key=lambda kv: -kv[1])[:30]:
        print(f"  {sig} {n:7d}")
    for rec, err in bad[:5]:
        print(f"  bad {rec[1].decode('latin-1', 'replace')} "
              f"0x{rec[2]:08X}: {err}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
