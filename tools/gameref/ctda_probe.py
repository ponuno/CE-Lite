#!/usr/bin/env python3
"""Evidence probe: which CTDA conditions the shipped game actually uses.

The condition core in `conditions.py` deliberately supports a small, explicit
set of functions.  This probe decides which set that should be, from the data
rather than from a guess: it walks the ESM, decodes every ``CTDA`` subrecord and
reports the function codes, comparison operators, flag bits and parameter
shapes that actually occur, weighted by how often they occur.

That ordering matters.  A condition function that appears twice in the base game
is not worth an evaluator; the ones that appear tens of thousands of times are
what dialogue, quests and vendor stock are built from.

Run from the repository root:

    python tools/gameref/ctda_probe.py [path-to-esm]

The default path is the Azahar profile's ``FalloutNV.esm``; ``FNV_ESM``
overrides it.
"""
from __future__ import annotations

import collections
import mmap
import os
import struct
import sys
import zlib

RECORD_HEADER = struct.Struct("<4sIIIIHH")   # sig, size, flags, formid, vc, fv, unk
GRUP_HEADER = struct.Struct("<4sI4sHH")      # sig, size, label, type, stamp
SUB_HEADER = struct.Struct("<4sH")
CTDA = struct.Struct("<B3xfH2xIIiI")         # 28 bytes, see conditions.py

RECORD_COMPRESSED = 0x00040000

DEFAULT_ESM = os.environ.get(
    "FNV_ESM",
    r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnv\Data\FalloutNV.esm")

# Comparison operators, indexed by the three bits at 5..7 of the CTDA flags.
OPERATORS = ("==", "!=", ">", ">=", "<", "<=")

# CTDA flag bits, from the record layout.
FLAG_OR = 0x01
FLAG_RUN_ON_TARGET = 0x02
FLAG_USE_GLOBAL = 0x04
FLAG_RUN_ON_REFERENCE = 0x08


def subrecords(body: bytes):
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
            yield stype, body[p:n]
            return
        yield stype, body[p:end]
        p = end


def walk(mm, start: int, end: int, signature: str, out):
    """Walk records and groups in ``[start, end)``, calling ``out`` per record.

    A group's size field counts its own 24-byte header, a record's does not.
    Treating them the same walks off the end of the first group and silently
    loses most of the file.
    """
    p = start
    while p + RECORD_HEADER.size <= end:
        sig, size, flags, form_id, _vc, _fv, _unk = RECORD_HEADER.unpack_from(mm, p)
        if sig == b"GRUP":
            group_end = p + size
            if size < RECORD_HEADER.size or group_end > end:
                return
            walk(mm, p + RECORD_HEADER.size, group_end, signature, out)
            p = group_end
            continue
        body_start = p + RECORD_HEADER.size
        body_end = body_start + size
        if body_end > end:
            return
        body = mm[body_start:body_end]
        if flags & RECORD_COMPRESSED and len(body) >= 4:
            try:
                body = zlib.decompress(body[4:])
            except zlib.error:
                body = b""
        out(sig.decode("latin-1"), form_id, body)
        p = body_end


def main() -> int:
    path = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_ESM
    if not os.path.exists(path):
        sys.exit(f"no ESM at {path}; pass one as an argument or set FNV_ESM")

    functions = collections.Counter()
    operators = collections.Counter()
    flags = collections.Counter()
    run_on = collections.Counter()
    owners = collections.Counter()
    shapes = collections.Counter()
    total = 0
    malformed = 0

    def visit(sig: str, form_id: int, body: bytes) -> None:
        nonlocal total, malformed
        for stype, payload in subrecords(body):
            if stype != b"CTDA":
                continue
            if len(payload) < CTDA.size:
                malformed += 1
                continue
            raw_flags, value, function, p1, p2, run_on_type, ref = \
                CTDA.unpack_from(payload, 0)
            total += 1
            functions[function] += 1
            operators[(raw_flags >> 5) & 0x07] += 1
            for bit, name in ((FLAG_OR, "or"), (FLAG_RUN_ON_TARGET, "target"),
                              (FLAG_USE_GLOBAL, "global"),
                              (FLAG_RUN_ON_REFERENCE, "reference")):
                if raw_flags & bit:
                    flags[name] += 1
            run_on[run_on_type] += 1
            owners[sig] += 1
            shapes[(function, p1 != 0, p2 != 0, ref != 0)] += 1

    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
            walk(mm, 0, size, "", visit)

    print(f"{path}")
    print(f"CTDA subrecords: {total}, malformed: {malformed}\n")

    print("comparison operators:")
    for code in range(6):
        count = operators.get(code, 0)
        share = 100.0 * count / max(total, 1)
        print(f"  {code} {OPERATORS[code]:>2}  {count:8d}  {share:5.1f}%")
    unknown = sum(v for k, v in operators.items() if k > 5)
    if unknown:
        print(f"  operator codes above 5: {unknown}")

    print("\nflag bits:")
    for name in ("or", "target", "global", "reference"):
        count = flags.get(name, 0)
        print(f"  {name:<10} {count:8d}  {100.0 * count / max(total, 1):5.1f}%")

    print("\nrun-on types:")
    for code, count in sorted(run_on.items()):
        print(f"  {code:3d}  {count:8d}")

    print("\nrecord types carrying conditions:")
    for sig, count in owners.most_common(15):
        print(f"  {sig}  {count:8d}")

    print("\ndistinct function codes:", len(functions))
    print("top 40 by frequency:")
    print(f"  {'code':>6} {'count':>9} {'share':>7}  params")
    for code, count in functions.most_common(40):
        param_shapes = sorted(
            (p1, p2, ref, n) for (fn, p1, p2, ref), n in shapes.items()
            if fn == code)
        desc = ", ".join(
            f"{'p1' if a else '--'}/{'p2' if b else '--'}/{'ref' if c else '---'}"
            f" x{n}" for a, b, c, n in param_shapes[:3])
        print(f"  {code:6d} {count:9d} {100.0 * count / max(total, 1):6.1f}%  {desc}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
