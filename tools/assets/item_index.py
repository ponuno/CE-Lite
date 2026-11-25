#!/usr/bin/env python3
"""Reader/writer for ``items.idx``: the item catalog for one world.

The G5M sidecars carry item *references* -- a base FormID and a count -- because
that is all the runtime needs to move a stack around.  They do not carry the
name, value or weight, and the runtime's built-in table only knows a couple of
dozen hand-written entries.  Without a catalog every crate in Goodsprings would
read "MISC ITEM" in the Pip-Boy.

This file is that catalog: one row per base object the converted cells actually
reference, written once per world instead of once per stack.

Layout (little-endian, version 1)::

    char magic[4] = "I5M1"
    u32 version = 1
    u32 count
    per entry:
        u32 base_form_id
        i32 value                 # caps
        f32 weight                # pounds
        u32 flags                 # ITEM_INDEX_* bits
        char name[24]             # NUL-padded ASCII, upper case

Names are upper-cased because the HUD font is upper-case only; doing it here
keeps the runtime from carrying a case-folding table.
"""

from __future__ import annotations

import struct

MAGIC = b"I5M1"
VERSION = 1

NAME_MAX = 24

# The base object is a weapon, so the runtime can give it combat stats.
FLAG_WEAPON = 0x1
# The base object is aid (food, chem, drink): consumable.
FLAG_AID = 0x2
# The base object is apparel.
FLAG_APPAREL = 0x4
# The base object is ammunition.
FLAG_AMMO = 0x8

SIGNATURE_FLAGS = {
    "WEAP": FLAG_WEAPON,
    "ALCH": FLAG_AID,
    "INGR": FLAG_AID,
    "ARMO": FLAG_APPAREL,
    "CLOT": FLAG_APPAREL,
    "CLUT": FLAG_APPAREL,
    "AMMO": FLAG_AMMO,
}

HEADER = struct.Struct("<4sII")
ENTRY = struct.Struct("<IifI24s")


class ItemIndexError(Exception):
    pass


class ItemEntry:
    __slots__ = ("base_form_id", "value", "weight", "flags", "name")

    def __init__(self, base_form_id: int = 0, value: int = 0,
                 weight: float = 0.0, flags: int = 0, name: str = ""):
        self.base_form_id = int(base_form_id)
        self.value = int(value)
        self.weight = float(weight)
        self.flags = int(flags)
        self.name = str(name)

    def __repr__(self) -> str:
        return (f"ItemEntry(0x{self.base_form_id:08X} {self.name!r} "
                f"value={self.value} weight={self.weight})")


def display_name(form) -> str:
    """Upper-case, ASCII, length-capped name for a base object.

    ``FULL`` is the in-game name ("Varmint Rifle"); the editor ID
    ("WeapNVVarmintRifle") is the fallback for records that have none.
    """
    raw = (getattr(form, "full", None) or getattr(form, "edid", None)
           or getattr(form, "signature", "") or "?")
    text = str(raw).upper()
    # The HUD font has no glyphs outside printable ASCII.
    text = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in text)
    text = " ".join(text.split())
    return text[:NAME_MAX - 1] or "?"


def entry_for(form) -> ItemEntry:
    """Build one catalog row from a base object."""
    signature = getattr(form, "signature", "")
    return ItemEntry(
        base_form_id=int(getattr(form, "form_id", 0) or 0),
        value=int(getattr(form, "value", 0) or 0),
        weight=float(getattr(form, "weight", 0.0) or 0.0),
        flags=SIGNATURE_FLAGS.get(signature, 0),
        name=display_name(form))


def collect(esm, game_cells) -> list[ItemEntry]:
    """Every base object referenced by the item sections of ``game_cells``."""
    wanted: set[int] = set()
    for cell in game_cells:
        for item in cell.items:
            wanted.add(item.base_form_id)
        for container in cell.containers:
            for base_id, _count in container.items:
                wanted.add(base_id)
        for npc in cell.npcs:
            for base_id, _count in npc.items:
                wanted.add(base_id)
    entries = []
    for base_id in sorted(wanted):
        form = esm.form(base_id)
        if form is None:
            continue
        entries.append(entry_for(form))
    return entries


def write(path: str, entries) -> None:
    rows = [e for e in entries if e.base_form_id]
    with open(path, "wb") as f:
        f.write(HEADER.pack(MAGIC, VERSION, len(rows)))
        for entry in rows:
            raw = entry.name.encode("ascii", "replace")[:NAME_MAX - 1]
            f.write(ENTRY.pack(entry.base_form_id, entry.value, entry.weight,
                               entry.flags, raw.ljust(NAME_MAX, b"\0")))


def read(path: str) -> list[ItemEntry]:
    with open(path, "rb") as f:
        blob = f.read()
    if len(blob) < HEADER.size:
        raise ItemIndexError(f"{path}: truncated header")
    magic, version, count = HEADER.unpack_from(blob, 0)
    if magic != MAGIC:
        raise ItemIndexError(f"{path}: bad magic {magic!r}")
    if version != VERSION:
        raise ItemIndexError(f"{path}: unsupported version {version}")
    need = HEADER.size + count * ENTRY.size
    if len(blob) < need:
        raise ItemIndexError(f"{path}: truncated entries")
    entries = []
    for index in range(count):
        base_id, value, weight, flags, name = ENTRY.unpack_from(
            blob, HEADER.size + index * ENTRY.size)
        text = name.split(b"\0")[0].decode("ascii", "replace")
        entries.append(ItemEntry(base_id, value, weight, flags, text))
    return entries
