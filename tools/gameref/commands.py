#!/usr/bin/env python3
"""Command names, arity and host support, derived from the C registry.

The single source of truth is ``platform/fnvload/script_host.h``:

* its ``SCRIPT_COMMAND_TABLE`` gives every implemented command's name and
  ``(min, max)`` argument count;
* the parser (``script_source.py``) uses that arity to split ``Foo a b`` into
  arguments;
* the audit uses the same list to decide whether a script calls something the
  runtime cannot satisfy.

Keeping a second copy in Python would be the exact drift this project keeps
paying for, so there is no second copy: the header is parsed once at import.
A missing header is a hard error, not a silent "nothing is supported".
"""
from __future__ import annotations

import os
import re

_HEADER = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))), "platform", "fnvload", "script_host.h")

_ENTRY = re.compile(
    r'X\(\s*([A-Z0-9_]+)\s*,\s*"([^"]+)"\s*,\s*(\d+)\s*,\s*(\d+)\s*\)')


def _load_registry(path: str = _HEADER):
    if not os.path.exists(path):
        raise RuntimeError(
            f"script command registry not found at {path}; the parser and the "
            f"audit need the C header to know which commands exist")
    with open(path, "r", encoding="utf-8") as f:
        text = f.read()
    start = text.find("#define SCRIPT_COMMAND_TABLE")
    if start < 0:
        raise RuntimeError(f"{path}: SCRIPT_COMMAND_TABLE not found")
    entries = []
    for match in _ENTRY.finditer(text, start):
        enum_name, name, lo, hi = match.groups()
        entries.append((enum_name, name, int(lo), int(hi)))
    if not entries:
        raise RuntimeError(f"{path}: SCRIPT_COMMAND_TABLE has no entries")
    return entries


ENTRIES = _load_registry()
BY_NAME = {name.lower(): (enum, lo, hi) for enum, name, lo, hi in ENTRIES}
HOST_COMMANDS = {name for _enum, name, _lo, _hi in ENTRIES}


def arity(name: str) -> int | None:
    """Maximum argument count for a command name, or None if not registered."""
    entry = BY_NAME.get(name.lower())
    return entry[2] if entry else None


def minimum_arity(name: str) -> int | None:
    entry = BY_NAME.get(name.lower())
    return entry[1] if entry else None


def command_id(name: str) -> int | None:
    """Ordinal of the command in the C enum, or None."""
    lowered = name.lower()
    for index, (enum, cmd, _lo, _hi) in enumerate(ENTRIES):
        if cmd.lower() == lowered:
            return index
    return None


def registry_hash() -> int:
    """FNV-1a over the table's names and arities, in order.

    A G6M pack stores command ordinals.  If the runtime's table changes order
    or arity, an old pack would silently call the wrong commands; the header
    carries this hash and the loader refuses a mismatch.  The C side computes
    the same value in script_host.c.
    """
    h = 2166136261
    for _enum, name, lo, hi in ENTRIES:
        for byte in name.lower().encode("ascii"):
            h ^= byte
            h = (h * 16777619) & 0xFFFFFFFF
        for value in (lo, hi):
            h ^= value
            h = (h * 16777619) & 0xFFFFFFFF
    return h


if __name__ == "__main__":
    print(f"{len(ENTRIES)} commands from {_HEADER}")
    for enum, name, lo, hi in ENTRIES[:10]:
        print(f"  {enum:<40} {name:<24} {lo}..{hi}")
