#!/usr/bin/env python3
"""Leveled-list selection: which entry a list yields at a given level.

A leveled list (``LVLI``) is the game's way of saying "a crate holds *some*
household clutter" or "this raider carries a weapon appropriate to level 12".
Each entry has a level, a form and a count; the list picks one.

Our converter used to expand these with ``entries[seed % len(entries)]`` and
ignore the level entirely, so a level-1 crate could yield a level-40 item and
the ``LVLD`` chance-none byte was the only rule that survived.  This module
implements the real selection, with the RNG passed in so a conversion stays
reproducible.

## The rules

Three flag bits in ``LVLF`` change the behaviour:

* ``CALC_ALL_BELOW`` (0x01) -- pick among *all* entries at or below the level,
  not just the highest band.
* ``CALC_FOR_EACH_IN_COUNT`` (0x02) -- roll once per unit of count instead of
  rolling once and multiplying.
* ``USE_ALL`` (0x04) -- give every entry, after one chance-none roll.

``LVLD`` is the chance-none percentage: the list yields nothing that often.

The band rule, which is the part that is easy to get wrong: entries are stored
sorted by level.  Walk them in order and stop at the first entry above the
level.  The band is the highest level at or below the level -- unless
``CALC_ALL_BELOW`` is set, in which case the floor drops to
``level - max_level_difference`` and the band is everything from the floor up
to the level.  One entry is picked uniformly from the band.

``max_level_difference`` is a **game setting**, not per-list data: the game
reads it from a global that differs for creatures and characters.  It is a
parameter here for that reason.

## What this module does not do

It does not decide *which* lists may be expanded at conversion time.  A list
whose contents depend on runtime state (the player's level, a quest stage) has
to stay a list; only lists that are safe to freeze should be expanded.  That
policy lives in the caller.

Source: fnv_decomp ``include/TESLeveledList.h`` and
``src/fallout_shared/tesleveledlist.cpp`` (``SelectLeveledObject`` and
``PopulateContainerWithLeveledItems``).  The flag bits are confirmed against the
shipped ESM by ``tools/assets/item_objects.py``, which already used 0x04 for
"use all".  See ``docs/UPSTREAM-fnv_decomp.md``.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Protocol, Sequence

# LVLF flag bits.
CALC_ALL_BELOW = 0x01
CALC_FOR_EACH_IN_COUNT = 0x02
USE_ALL = 0x04

# A nested list deeper than this is a cycle or a data error.
MAX_DEPTH = 8


class Random(Protocol):
    """Anything with ``randrange``; ``random.Random`` satisfies it."""

    def randrange(self, stop: int) -> int: ...


@dataclass(frozen=True)
class Entry:
    level: int
    form_id: int
    count: int = 1


@dataclass(frozen=True)
class ListSpec:
    """One ``LVLI`` record, as the selection rules need it."""

    entries: tuple[Entry, ...] = ()
    chance_none: int = 0
    flags: int = 0
    max_level_difference: int = 0

    @property
    def calc_all_below(self) -> bool:
        return bool(self.flags & CALC_ALL_BELOW)

    @property
    def calc_for_each_in_count(self) -> bool:
        return bool(self.flags & CALC_FOR_EACH_IN_COUNT)

    @property
    def use_all(self) -> bool:
        return bool(self.flags & USE_ALL)


def _band(spec: ListSpec, level: int, floor: int) -> tuple[int, int] | None:
    """``(first_index, choices)`` for the band, or None when no band opens.

    None means every entry is above ``level``, or the list starts with a
    level-0 entry.  It does *not* mean "no entry meets ``floor``": the engine
    sets the band before checking the floor, so a list whose entries all sit
    below the floor still picks from its lowest band.
    """
    first = None
    choices = 1
    last_level = 0
    found = False
    for index, entry in enumerate(spec.entries):
        if entry.level > level:
            break
        if entry.level > last_level and (last_level == 0 or not found):
            if entry.level >= floor:
                found = True
            choices = 1
            first = index
            last_level = entry.level
        else:
            choices += 1
    if first is None:
        return None
    return first, choices


def select_one(spec: ListSpec, level: int, rng: Random, mode: int = 0) -> Entry | None:
    """Pick one entry, or None when the list yields nothing.

    ``mode`` is the caller's population mode: a positive value forces the
    "all levels below" behaviour regardless of the flag, which is what the game
    does when a reference carries a level-multiplier override.
    """
    if not spec.entries:
        return None
    if spec.chance_none > 0 and rng.randrange(100) < spec.chance_none:
        return None

    floor = level
    if (spec.calc_all_below and mode == 0) or mode > 0:
        difference = spec.max_level_difference
        floor = level - difference if difference else -1

    band = _band(spec, level, floor)
    if band is None:
        return None
    first, choices = band
    index = first + rng.randrange(choices)
    if index >= len(spec.entries):
        return None
    return spec.entries[index]


def populate(spec: ListSpec, level: int, count: int, rng: Random,
             resolve: Callable[[int], ListSpec | None] | None = None,
             mode: int = 0, depth: int = 0) -> list[tuple[int, int]]:
    """Expand a list into concrete ``(form_id, count)`` rows.

    ``resolve`` maps a form ID to a nested ``ListSpec`` when that form is itself
    a leveled list, and returns None otherwise.  Without it, nested lists are
    emitted as their own form ID, which is what a caller that cannot recurse
    wants.
    """
    if count <= 0 or depth > MAX_DEPTH:
        return []
    level = max(int(level), 1)

    selection_level = level
    if (spec.calc_all_below and mode == 0) or mode > 0:
        max_level = max((e.level for e in spec.entries), default=0)
        if max_level < selection_level:
            selection_level = max_level

    def expand(form_id: int, quantity: int) -> list[tuple[int, int]]:
        nested = resolve(form_id) if resolve is not None else None
        if nested is None:
            return [(form_id, quantity)]
        return populate(nested, level, quantity, rng, resolve, mode, depth + 1)

    out: list[tuple[int, int]] = []
    if spec.calc_for_each_in_count:
        # One roll per unit; the count is already accounted for by the loop, so
        # there is no final scaling step.
        for _ in range(count):
            entry = select_one(spec, selection_level, rng, mode)
            if entry is None or entry.form_id == 0 or entry.count <= 0:
                continue
            out.extend(expand(entry.form_id, entry.count))
        return out

    if spec.use_all:
        if spec.chance_none > 0 and rng.randrange(100) < spec.chance_none:
            return []
        for entry in spec.entries:
            if entry.form_id == 0 or entry.count <= 0:
                continue
            out.extend(expand(entry.form_id, entry.count))
    else:
        entry = select_one(spec, selection_level, rng, mode)
        if entry is not None and entry.form_id and entry.count > 0:
            out.extend(expand(entry.form_id, entry.count))

    return [(form_id, quantity * count) for form_id, quantity in out]


def merge(rows: Sequence[tuple[int, int]]) -> list[tuple[int, int]]:
    """Sum duplicate form IDs, keeping first-seen order."""
    totals: dict[int, int] = {}
    order: list[int] = []
    for form_id, count in rows:
        if form_id == 0 or count <= 0:
            continue
        if form_id in totals:
            totals[form_id] += count
        else:
            totals[form_id] = count
            order.append(form_id)
    return [(form_id, totals[form_id]) for form_id in order]
