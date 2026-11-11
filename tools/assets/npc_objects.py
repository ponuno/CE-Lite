#!/usr/bin/env python3
"""Derive G5M v4 NPC records from placed actor references.

The converter emits one record per ``ACHR`` placement whose base object is an
``NPC_`` or ``CREA`` record.  The record is deliberately small: placement,
interaction capsule, starting health, flags and a display name.  Behaviour
(idle wander, hostility, dialogue) lives in the runtime, not in the file.

The capsule defaults are converter policy, not game data:

* ``NPC_`` (people)  -- radius 16, height 72, health 50;
* ``CREA`` (creatures) -- radius 24, height 48, health 35, hostile.

Creatures are marked hostile because Fallout: New Vegas has no friendly
creature base objects in the base game; a mod that adds one can clear the flag
in the recipe.  Everything else is neutral until the runtime or a script says
otherwise.

Run the unit tests with:
    python tools/assets/test_npc_objects.py
"""

from __future__ import annotations

import game_data

NPC_SIGNATURES = frozenset({"NPC_", "CREA"})

# signature -> (health, radius, height)
NPC_DEFAULTS = {
    "NPC_": (50.0, 16.0, 72.0),
    "CREA": (35.0, 24.0, 48.0),
}

HOSTILE_SIGNATURES = frozenset({"CREA"})

# A capsule smaller than this cannot be hit reliably by the interaction ray.
MIN_RADIUS = 4.0
MIN_HEIGHT = 16.0


def npc_flags_for(form) -> int:
    """Flags for a base object.  Unknown signatures get no flags."""
    signature = getattr(form, "signature", "")
    flags = 0
    if signature in HOSTILE_SIGNATURES:
        flags |= game_data.NPC_FLAG_HOSTILE
    else:
        flags |= game_data.NPC_FLAG_FRIENDLY
    return flags


def npc_name_for(form) -> str:
    """Display name: the base object's editor ID, else its signature."""
    edid = getattr(form, "edid", None)
    if edid:
        return edid
    return getattr(form, "signature", "") or "ACTOR"


def npc_defaults_for(form):
    """``(health, radius, height)`` for a base object."""
    return NPC_DEFAULTS.get(getattr(form, "signature", ""),
                            NPC_DEFAULTS["NPC_"])


def make_npc(ref, form) -> game_data.GameNpc:
    """Build one ``GameNpc`` from an ACHR reference and its base object."""
    health, radius, height = npc_defaults_for(form)
    scale = float(getattr(ref, "scale", 1.0) or 1.0)
    if 0.25 <= scale <= 4.0:
        radius *= scale
        height *= scale
    return game_data.GameNpc(
        form_id=ref.form_id,
        base_form_id=ref.base_id,
        flags=npc_flags_for(form),
        pos=(ref.x, ref.y, ref.z),
        yaw=ref.rz,
        health=health,
        radius=max(radius, MIN_RADIUS),
        height=max(height, MIN_HEIGHT),
        name=npc_name_for(form))


def append_npcs(game_cell, esm, cell, stats: dict | None = None) -> int:
    """Append every actor of ``cell`` to ``game_cell``.  Returns the count.

    ``stats`` is an optional counter dict shared with the converter report; it
    receives ``npcs`` and ``hostile`` totals.
    """
    added = 0
    for ref in getattr(cell, "actors", ()):
        form = esm.form(ref.base_id)
        if form is None or not form.is_actor:
            continue
        if form.signature not in NPC_SIGNATURES:
            continue
        npc = make_npc(ref, form)
        if npc.form_id == 0:
            continue
        game_cell.npcs.append(npc)
        added += 1
        if stats is not None:
            stats["npcs"] = stats.get("npcs", 0) + 1
            if npc.flags & game_data.NPC_FLAG_HOSTILE:
                stats["hostile"] = stats.get("hostile", 0) + 1
    return added
