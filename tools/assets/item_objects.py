#!/usr/bin/env python3
"""Derive G5M v5 item, container and NPC-inventory records.

Three things are extracted here, all from data the ESM already carries:

* **Loose items** -- a ``REFR`` whose base object is a pickup class
  (``WEAP``/``ARMO``/``MISC``/``ALCH``/``AMMO``/``BOOK``/``KEYM``/``INGR``/
  ``NOTE``/...).  A reference that already became a dynamic body is skipped:
  that body carries ``G5M_FLAG_PICKUP`` and the runtime would otherwise offer
  the same object twice.
* **Container contents** -- the ``CNTO`` subrecords of a ``CONT`` base object.
  Before v5 the runtime invented these from the FormID; now the real stacks
  travel with the cell.
* **NPC inventories** -- the ``CNTO`` of an ``NPC_``/``CREA`` base object, so a
  corpse drops what its owner actually carried.

A ``CNTO`` entry usually points at a **leveled item list** (``LVLI``), not at a
concrete item: a crate holds ``ClutterHouseholdSmall100``, and the game rolls
that list when the player opens it.  The converter expands the list here, once,
so the runtime never has to.  The roll is seeded from the reference's FormID, so
a given crate always yields the same loot across runs and save/loads, and two
crates in the same cell differ.

The roll follows the game's rules -- level band, ``LVLF`` flags, ``LVLD``
chance-none -- with the level assumed to be ``DEFAULT_LEVEL``, because a
converted cell cannot know the player's level.  See ``gameref.leveled``.

Counts are clamped to ``MAX_STACK`` because the runtime pool is bounded and a
malformed record must not be able to overflow it.  A container with no ``CNTO``
is still emitted with zero stacks: "present and empty" is different from
"absent", and the runtime falls back to its deterministic table only for the
latter.

Run the unit tests with:
    python tools/assets/test_item_objects.py
"""

from __future__ import annotations

import os
import random
import sys

import game_data

_TOOLS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS_ROOT not in sys.path:
    sys.path.insert(0, _TOOLS_ROOT)

from gameref import leveled

# Base-object signatures the player can pick up off the ground.  ``MSTT`` is
# deliberately absent: a movable static is scenery, not loot.
ITEM_SIGNATURES = frozenset({
    "WEAP", "ARMO", "AMMO", "ALCH", "MISC", "BOOK", "KEYM", "INGR", "NOTE",
    "CLUT", "SLGM", "CHIP", "CMNY", "CCRD", "IMOD", "MSET",
})

CONTAINER_SIGNATURES = frozenset({"CONT"})

# A stack larger than this is a data error, not a stash.
MAX_STACK = 9999
# The runtime keeps LOOT_MAX_ITEMS (8) stacks per container; anything past
# that is dropped at conversion time so the file matches what can be shown.
MAX_CONTAINER_STACKS = 8

# LVLF bit: give every entry instead of rolling one.
LVLI_USE_ALL = leveled.USE_ALL
# A leveled list nested deeper than this is a data error or a cycle.
MAX_LEVELED_DEPTH = 4

# The level the conversion assumes when it freezes a leveled list.  The game
# rolls at the player's level when the container is opened, which a converted
# cell cannot know; 1 is the level a new character starts at.
DEFAULT_LEVEL = 1

# How far below the level a CALC_ALL_BELOW list may reach.  The game reads this
# from a game setting that differs for creatures and characters; the converter
# does not load GMSTs, so it is a parameter.  0 means "no floor", which is what
# the game does when the setting is 0.
DEFAULT_MAX_LEVEL_DIFFERENCE = 0


def _clamp_count(count) -> int:
    try:
        value = int(count)
    except (TypeError, ValueError):
        return 0
    if value <= 0:
        return 0
    return min(value, MAX_STACK)


def _list_spec(form, max_level_difference: int) -> leveled.ListSpec:
    """Turn an ``LVLI`` record into the shape the selection rules need."""
    entries = tuple(
        leveled.Entry(level=int(level), form_id=int(child), count=int(count))
        for level, child, count in (getattr(form, "entries", ()) or ()))
    return leveled.ListSpec(
        entries=entries,
        chance_none=int(getattr(form, "chance_none", 0) or 0),
        flags=int(getattr(form, "flags", 0) or 0),
        max_level_difference=max_level_difference)


def resolve_stack(esm, form_id: int, seed: int, depth: int = 0,
                  level: int = DEFAULT_LEVEL,
                  max_level_difference: int = DEFAULT_MAX_LEVEL_DIFFERENCE
                  ) -> list[tuple[int, int]]:
    """Expand one ``CNTO`` entry into concrete ``(base_form_id, count)`` rows.

    A plain item resolves to itself.  An ``LVLI`` picks one entry from the band
    of levels at or below ``level`` (or every entry when ``LVLF`` says so),
    honouring ``LVLD`` chance-none, and recurses into nested lists.  ``seed``
    makes the roll deterministic per reference.

    The count is applied after expansion, so a ``CALC_FOR_EACH_IN_COUNT`` list
    rolls once here rather than once per unit; the caller multiplies.
    """
    if form_id == 0 or depth > MAX_LEVELED_DEPTH:
        return []
    form = esm.form(form_id)
    if form is None:
        return []
    if getattr(form, "signature", "") != "LVLI":
        return [(int(form_id), 1)]
    spec = _list_spec(form, max_level_difference)
    if not spec.entries:
        return []
    rows = leveled.populate(spec, level, 1, random.Random(seed))
    out: list[tuple[int, int]] = []
    for index, (child, count) in enumerate(rows):
        for base_id, child_count in resolve_stack(
                esm, child, seed // 7 + index + 1, depth + 1, level,
                max_level_difference):
            out.append((base_id, child_count * int(count)))
    return out


def _clamp_stacks(items, esm=None, seed: int = 0,
                  stats: dict | None = None) -> list[tuple[int, int]]:
    """Normalise a ``CNTO`` list: expand leveled lists, merge, cap length."""
    merged: dict[int, int] = {}
    order: list[int] = []
    for entry in items or ():
        try:
            base_id, count = entry
        except (TypeError, ValueError):
            continue
        base_id = int(base_id)
        count = _clamp_count(count)
        if base_id == 0 or count == 0:
            continue
        rows = (resolve_stack(esm, base_id, seed) if esm is not None
                else [(base_id, 1)])
        for resolved_id, resolved_count in rows:
            total = _clamp_count(resolved_count * count)
            if resolved_id == 0 or total == 0:
                continue
            if resolved_id in merged:
                merged[resolved_id] = min(merged[resolved_id] + total,
                                          MAX_STACK)
            else:
                merged[resolved_id] = total
                order.append(resolved_id)
    if stats is not None and len(order) > MAX_CONTAINER_STACKS:
        # The runtime pool holds ``LOOT_MAX_ITEMS`` stacks; report the cap
        # instead of letting it look like the source had only eight kinds.
        stats["clamped_stacks"] = stats.get("clamped_stacks", 0) + 1
        stats["dropped_stacks"] = (stats.get("dropped_stacks", 0)
                                   + len(order) - MAX_CONTAINER_STACKS)
    return [(base_id, merged[base_id])
            for base_id in order[:MAX_CONTAINER_STACKS]]


def make_item(ref, form) -> game_data.GameItem:
    """Build one ``GameItem`` from a placed reference and its base object."""
    return game_data.GameItem(
        form_id=ref.form_id,
        base_form_id=ref.base_id,
        flags=0,
        pos=(ref.x, ref.y, ref.z),
        rot=(ref.rx, ref.ry, ref.rz),
        count=1,
        value=int(getattr(form, "value", 0) or 0),
        weight=float(getattr(form, "weight", 0.0) or 0.0))


def make_container(ref, form, esm=None, stats: dict | None = None) -> game_data.GameContainer:
    """Build one ``GameContainer`` from a ``CONT`` reference."""
    return game_data.GameContainer(
        form_id=ref.form_id,
        base_form_id=ref.base_id,
        items=_clamp_stacks(getattr(form, "items", ()), esm, ref.form_id,
                            stats))


def attach_npc_items(game_cell, esm, stats: dict | None = None) -> int:
    """Copy each NPC's base-object ``CNTO`` onto its ``GameNpc`` record.

    Returns the number of actors that ended up with a non-empty inventory.
    """
    filled = 0
    for npc in game_cell.npcs:
        form = esm.form(npc.base_form_id)
        if form is None:
            continue
        stacks = _clamp_stacks(getattr(form, "items", ()), esm, npc.form_id,
                              stats)
        if not stacks:
            continue
        npc.items = stacks
        filled += 1
    return filled


def append_items(game_cell, esm, cell, stats: dict | None = None,
                 skip_form_ids=None, refs=None) -> int:
    """Append loose items and container contents of ``cell`` to ``game_cell``.

    ``skip_form_ids`` holds references that already became dynamic bodies; they
    are skipped so the same object is not both a physics prop and a pickup.
    ``refs`` overrides the ESM cell membership: world conversion assigns
    persistent references (which the ESM files in a pseudo-cell) to the grid
    cell they stand in, and those items must be emitted from the same list the
    geometry was built from.
    ``stats`` receives ``items``, ``containers`` and ``npc_items`` counters.
    Returns the number of loose items added.
    """
    skip = skip_form_ids or ()
    added = 0
    if refs is None:
        refs = esm.refs(cell)
    for ref in refs:
        form = esm.form(ref.base_id)
        if form is None:
            continue
        signature = form.signature
        if signature in CONTAINER_SIGNATURES:
            game_cell.containers.append(make_container(ref, form, esm, stats))
            if stats is not None:
                stats["containers"] = stats.get("containers", 0) + 1
            continue
        if signature not in ITEM_SIGNATURES:
            continue
        if ref.form_id in skip:
            continue
        game_cell.items.append(make_item(ref, form))
        added += 1
        if stats is not None:
            stats["items"] = stats.get("items", 0) + 1
    filled = attach_npc_items(game_cell, esm, stats)
    if stats is not None and filled:
        stats["npc_items"] = stats.get("npc_items", 0) + filled
    return added
