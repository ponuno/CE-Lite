#!/usr/bin/env python3
"""Minimal TES4/ESM reader for Fallout: New Vegas cell extraction.

The reader implements only what ``cell_probe.py`` and ``convert_cell.py``
need:

* TES4 record and GRUP headers, nested groups, compressed records (zlib) and
  the ``XXXX`` subrecord;
* CELL records with EDID/DATA;
* REFR/ACHR placement data (NAME, DATA, XSCL);
* MODL paths of object base forms (STAT, MISC, CONT, FURN, DOOR, ACTI, ...).

Unknown record types and unknown groups are skipped by their declared size, so
a newer/edited ESM cannot desynchronise the parser.  Localised string fields do
not need special treatment here: only EDID/MODL are read, and both are always
plain NUL-terminated strings.

Usage::

    from esm import EsmFile
    esm = EsmFile("Data/FalloutNV.esm")
    cell = esm.cell_by_edid("RanchHouseInterior03")
    for ref in esm.refs(cell):
        print(ref.base_id, esm.model_path(esm.form(ref.base_id)))
"""

from __future__ import annotations

import mmap
import os
import struct
import zlib

RECORD_HEADER = struct.Struct("<4sIIIIHH")    # sig, size, flags, formid, vc, fv, unk
GROUP_HEADER = struct.Struct("<4sIIiHHHH")   # sig, size, label, type, stamp, unk, ver, unk2
SUB_HEADER = struct.Struct("<4sH")

FLAG_COMPRESSED = 0x00040000

GROUP_TOP = 0
GROUP_WORLD_CHILDREN = 1
GROUP_INTERIOR_BLOCK = 2
GROUP_INTERIOR_SUBBLOCK = 3
GROUP_EXTERIOR_BLOCK = 4
GROUP_EXTERIOR_SUBBLOCK = 5
GROUP_CELL_CHILDREN = 6
GROUP_TOPIC_CHILDREN = 7
GROUP_CELL_PERSISTENT = 8
GROUP_CELL_TEMPORARY = 9
GROUP_CELL_VISIBLE = 10

CELL_GROUP_TYPES = {GROUP_CELL_CHILDREN, GROUP_CELL_PERSISTENT,
                    GROUP_CELL_TEMPORARY, GROUP_CELL_VISIBLE}

# Record types that can be the base object of a REFR and may carry a MODL.
# Actors are indexed too so the converter can report "actor, skipped" rather
# than "unknown form".
MODEL_RECORD_TYPES = {
    b"STAT", b"MISC", b"CONT", b"FURN", b"DOOR", b"ACTI", b"ALCH", b"AMMO",
    b"ARMO", b"BOOK", b"INGR", b"KEYM", b"LIGH", b"NOTE", b"PROB", b"WEAP",
    b"TREE", b"FLOR", b"GRAS", b"IDLM", b"MSTT", b"PWAT", b"SCOL", b"ADDN",
    b"CLUT", b"TXST", b"IMAD", b"LSCR", b"BPTD", b"COBJ", b"COMP", b"CCRD",
    b"CMNY", b"CHIP", b"MICN", b"MSET", b"EXPL", b"EFSH", b"REGN", b"WATR",
    b"NAVI", b"TERM", b"TACT", b"CREA", b"NPC_",
}
ACTOR_RECORD_TYPES = {b"CREA", b"NPC_"}

CELL_FLAG_INTERIOR = 0x0001


class EsmError(Exception):
    pass


def _cstring(data: bytes) -> str:
    return data.split(b"\0", 1)[0].decode("cp1252", "replace")


def _u32(data: bytes, off: int) -> int:
    return struct.unpack_from("<I", data, off)[0]


def parse_subrecords(data: bytes) -> list[tuple[bytes, bytes]]:
    """Split a record body into (type, payload) pairs.

    ``XXXX`` is a size-extension marker for the following subrecord.  None of
    the fields read by this module can exceed 65535 bytes, but skipping the
    marker keeps the loop in sync for edited files.
    """
    out: list[tuple[bytes, bytes]] = []
    p = 0
    n = len(data)
    while p + SUB_HEADER.size <= n:
        stype, size = SUB_HEADER.unpack_from(data, p)
        p += SUB_HEADER.size
        if stype == b"XXXX":
            if p + 4 > n:
                break
            real = struct.unpack_from("<I", data, p)[0]
            p += 4
            if p + SUB_HEADER.size > n:
                break
            # The following subrecord still carries its type and a 16-bit
            # size (normally zero); the real length lives in XXXX.
            stype, _size = SUB_HEADER.unpack_from(data, p)
            p += SUB_HEADER.size
            end = p + real
            if end > n:
                out.append((stype, data[p:n]))
                break
            out.append((stype, data[p:end]))
            p = end
            continue
        end = p + size
        if end > n:
            # Truncated/garbage tail: keep what is there instead of failing.
            out.append((stype, data[p:n]))
            break
        out.append((stype, data[p:end]))
        p = end
    return out


class FormInfo:
    __slots__ = ("signature", "form_id", "model", "edid")

    def __init__(self, signature: bytes, form_id: int):
        self.signature = signature.decode("ascii", "replace")
        self.form_id = form_id
        self.model: str | None = None
        self.edid: str | None = None

    @property
    def is_actor(self) -> bool:
        return self.signature.encode("ascii") in ACTOR_RECORD_TYPES

    def __repr__(self) -> str:
        return (f"FormInfo({self.signature} 0x{self.form_id:08X}, "
                f"model={self.model!r})")


class RefInfo:
    __slots__ = ("signature", "form_id", "base_id", "cell_id", "flags", "data",
                 "scale", "x", "y", "z", "rx", "ry", "rz")

    def __init__(self, signature: bytes, form_id: int, base_id: int,
                 cell_id: int, flags: int, data: bytes, scale: float):
        self.signature = signature.decode("ascii", "replace")
        self.form_id = form_id
        self.base_id = base_id
        self.cell_id = cell_id
        self.flags = flags
        self.data = data
        self.scale = scale
        self.x = self.y = self.z = 0.0
        self.rx = self.ry = self.rz = 0.0
        if len(data) >= 24:
            self.x, self.y, self.z, self.rx, self.ry, self.rz = struct.unpack_from(
                "<6f", data, 0)

    def __repr__(self) -> str:
        return (f"RefInfo({self.signature} 0x{self.form_id:08X} -> "
                f"0x{self.base_id:08X} cell 0x{self.cell_id:08X})")


class CellInfo:
    __slots__ = ("form_id", "edid", "flags", "data", "refs", "achr_count")

    def __init__(self, form_id: int):
        self.form_id = form_id
        self.edid = ""
        self.flags = 0
        self.data = b""
        self.refs: list[RefInfo] = []
        self.achr_count = 0

    @property
    def is_interior(self) -> bool:
        return bool(self.flags & CELL_FLAG_INTERIOR)

    def __repr__(self) -> str:
        return f"CellInfo({self.edid!r}, 0x{self.form_id:08X})"


class EsmFile:
    def __init__(self, path: str):
        self.path = path
        self.header_flags = 0
        self.cells_by_id: dict[int, CellInfo] = {}
        self.cells_by_edid: dict[str, CellInfo] = {}
        self.forms: dict[int, FormInfo] = {}
        self._refs_by_cell: dict[int, list[RefInfo]] = {}
        self._unknown_ref_cells = 0
        self._scan()

    # ---- scanning -------------------------------------------------------

    def _scan(self) -> None:
        with open(self.path, "rb") as f:
            size = os.fstat(f.fileno()).st_size
            if size < RECORD_HEADER.size:
                raise EsmError(f"{self.path}: file is too short")
            with mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
                self._scan_range(mm, 0, size, None, top=True)

    def _scan_range(self, buf, start: int, end: int, cell_id: int | None,
                    top: bool = False) -> None:
        p = start
        while p + 4 <= end:
            sig = bytes(buf[p:p + 4])
            if sig == b"GRUP":
                if p + GROUP_HEADER.size > end:
                    return
                (_sig, gsize, label, gtype, _stamp, _unk, _ver,
                 _unk2) = GROUP_HEADER.unpack_from(buf, p)
                if gsize < GROUP_HEADER.size or p + gsize > end:
                    return
                child_cell = cell_id
                if gtype in CELL_GROUP_TYPES:
                    child_cell = label or cell_id
                self._scan_range(buf, p + GROUP_HEADER.size, p + gsize,
                                 child_cell)
                p += gsize
                continue

            if p + RECORD_HEADER.size > end:
                return
            (_sig, rsize, flags, form_id, _vc, _fv,
             _unk) = RECORD_HEADER.unpack_from(buf, p)
            body = p + RECORD_HEADER.size
            if body + rsize > end:
                return
            if top and form_id == 0 and sig == b"TES4":
                self.header_flags = flags
            if sig in (b"CELL", b"REFR", b"ACHR") or sig in MODEL_RECORD_TYPES:
                data = self._record_data(buf, body, rsize, flags)
                if sig == b"CELL":
                    self._handle_cell(form_id, data)
                elif sig in (b"REFR", b"ACHR"):
                    self._handle_ref(sig, form_id, flags, data, cell_id)
                else:
                    self._handle_form(sig, form_id, data)
            p = body + rsize

    @staticmethod
    def _record_data(buf, body: int, rsize: int, flags: int) -> bytes:
        raw = bytes(buf[body:body + rsize])
        if flags & FLAG_COMPRESSED:
            if len(raw) < 4:
                raise EsmError("compressed record is shorter than 4 bytes")
            uncompressed = struct.unpack_from("<I", raw, 0)[0]
            try:
                out = zlib.decompress(raw[4:])
            except zlib.error as exc:
                raise EsmError(f"compressed record: {exc}") from exc
            if len(out) != uncompressed:
                raise EsmError(
                    f"compressed record: expected {uncompressed} bytes, "
                    f"got {len(out)}")
            return out
        return raw

    def _handle_cell(self, form_id: int, data: bytes) -> None:
        if form_id == 0:
            return
        cell = self.cells_by_id.get(form_id)
        if cell is None:
            cell = CellInfo(form_id)
            self.cells_by_id[form_id] = cell
        for stype, payload in parse_subrecords(data):
            if stype == b"EDID":
                cell.edid = _cstring(payload)
            elif stype == b"DATA":
                cell.data = payload
                if payload:
                    cell.flags = payload[0]
        if cell.edid:
            self.cells_by_edid[cell.edid.lower()] = cell

    def _handle_ref(self, sig: bytes, form_id: int, flags: int, data: bytes,
                    cell_id: int | None) -> None:
        base_id = 0
        data_rec = b""
        scale = 1.0
        for stype, payload in parse_subrecords(data):
            if stype == b"NAME" and len(payload) >= 4:
                base_id = _u32(payload, 0)
            elif stype == b"DATA" and len(payload) >= 24:
                data_rec = payload
            elif stype == b"XSCL" and len(payload) >= 4:
                scale = struct.unpack_from("<f", payload, 0)[0]
        ref = RefInfo(sig, form_id, base_id, cell_id or 0, flags, data_rec, scale)
        if sig == b"ACHR":
            cell = self.cells_by_id.get(cell_id or 0)
            if cell is not None:
                cell.achr_count += 1
            return
        if cell_id is None:
            self._unknown_ref_cells += 1
            return
        self._refs_by_cell.setdefault(cell_id, []).append(ref)

    def _handle_form(self, sig: bytes, form_id: int, data: bytes) -> None:
        if form_id == 0:
            return
        info = FormInfo(sig, form_id)
        for stype, payload in parse_subrecords(data):
            if stype == b"EDID":
                info.edid = _cstring(payload)
            elif stype == b"MODL":
                info.model = _cstring(payload)
            elif stype in (b"MOD2", b"MOD3", b"MOD4") and not info.model:
                info.model = _cstring(payload)
        self.forms[form_id] = info

    # ---- public API -----------------------------------------------------

    def cells(self) -> list[CellInfo]:
        return list(self.cells_by_id.values())

    def cell_by_edid(self, edid: str) -> CellInfo | None:
        return self.cells_by_edid.get(edid.lower())

    def cell_by_formid(self, form_id: int) -> CellInfo | None:
        return self.cells_by_id.get(form_id)

    def find_cell(self, value: str) -> CellInfo | None:
        value = value.strip()
        try:
            return self.cell_by_formid(int(value, 0))
        except ValueError:
            return self.cell_by_edid(value)

    def refs(self, cell: CellInfo | int) -> list[RefInfo]:
        cell_id = cell.form_id if isinstance(cell, CellInfo) else cell
        return list(self._refs_by_cell.get(cell_id, ()))

    def form(self, form_id: int) -> FormInfo | None:
        return self.forms.get(form_id)

    def model_path(self, form: FormInfo | int | None) -> str | None:
        if isinstance(form, int):
            form = self.form(form)
        return form.model if form else None

    def stats(self) -> dict:
        return {
            "cells": len(self.cells_by_id),
            "forms_with_models": len(self.forms),
            "refs": sum(len(v) for v in self._refs_by_cell.values()),
            "refs_without_cell": self._unknown_ref_cells,
        }
