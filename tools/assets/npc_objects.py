#!/usr/bin/env python3
"""Derive G5M v4 NPC records from placed actor references.

The converter emits one record per ``ACHR`` placement whose base object is an
``NPC_`` or ``CREA`` record.  The record is deliberately small: placement,
interaction capsule, starting health, flags and a display name.  Behaviour
(idle wander, hostility, dialogue) lives in the runtime, not in the file.

The capsule defaults are converter policy, not game data:

* ``NPC_`` (people)  -- radius 16, height 128, health 50;
* ``CREA`` (creatures) -- radius 24, height 48, health 35, hostile.

Creatures are marked hostile because Fallout: New Vegas has no friendly
creature base objects in the base game; a mod that adds one can clear the flag
in the recipe.  Everything else is neutral until the runtime or a script says
otherwise.

Run the unit tests with:
    python tools/assets/test_npc_objects.py
"""

from __future__ import annotations

import re

import game_data

NPC_SIGNATURES = frozenset({"NPC_", "CREA"})

# signature -> (health, radius, height)
#
# The height is the distance from the soles to the top of the head, because the
# runtime scales the body-part hitboxes from it.  A person is 128 units tall:
# that is what the shipped human C3M measures (``republican_02_5525`` spans
# z 0..129), and the old 72 left the head and the upper chest outside the
# hitbox entirely.  Creatures vary too much for one number -- a raven is 15
# tall and a bighorner 121 -- so the runtime refines the capsule from the
# loaded mesh's bounds; 48 is only the fallback for a creature with no asset.
NPC_DEFAULTS = {
    "NPC_": (50.0, 16.0, 128.0),
    "CREA": (35.0, 24.0, 48.0),
}

HOSTILE_SIGNATURES = frozenset({"CREA"})

# A capsule smaller than this cannot be hit reliably by the interaction ray.
MIN_RADIUS = 4.0
MIN_HEIGHT = 16.0

# Fallout: New Vegas prefixes the editor ID of a template or spawner record
# with a word that is not part of the actor's name: "LvlGoodspringsPowderGanger"
# is a Powder Ganger, "VSpawnTier1CoyoteMed" is a Coyote.  Only these prefixes
# are stripped; any other editor ID is used verbatim, because guessing at an
# arbitrary ID produces worse text than the ID itself.
NAME_PREFIX_RE = re.compile(r"^(?:VSpawnTier|VSpawn|Lvl|Var|Spawn|Tier)\d*")
# Size and variant qualifiers a spawner appends to the creature name.
NAME_SUFFIX_RE = re.compile(
    r"(?:Tier\d+|Small|Medium|Med|Large|Big|Weak|Strong|NR|PIT)+$")
# How far a TPLT chain is followed before giving up.
MAX_TEMPLATE_DEPTH = 4


def _split_camel(text: str) -> str:
    """``GoodspringsPowderGanger`` -> ``Goodsprings Powder Ganger``."""
    out = []
    for index, char in enumerate(text):
        if index and char.isupper() and not text[index - 1].isupper():
            out.append(" ")
        out.append(char)
    return "".join(out)


def _clean_edid(edid: str) -> str:
    """Turn a template/spawner editor ID into a readable actor name.

    The result is only accepted when it starts like a word.  An editor ID such
    as ``VSpawnVHDIntPreBattleNCRTrooper7`` is a compound tag, and splitting it
    into ``V H D Int Pre Battle N C R Trooper`` reads worse than the raw ID.
    """
    name = NAME_PREFIX_RE.sub("", edid)
    if name == edid:
        return edid
    name = NAME_SUFFIX_RE.sub("", name)
    if len(name) < 2 or not (name[0].isupper() and name[1].islower()):
        return edid
    return _split_camel(name) or edid


def _template_name(form, esm) -> str | None:
    """Follow ``TPLT`` until a record with a ``FULL`` name turns up."""
    if esm is None:
        return None
    template_id = getattr(form, "template_id", 0)
    seen = set()
    for _ in range(MAX_TEMPLATE_DEPTH):
        if not template_id or template_id in seen:
            return None
        seen.add(template_id)
        template = esm.form(template_id)
        if template is None:
            return None
        full = getattr(template, "full", None)
        if full:
            return full
        template_id = getattr(template, "template_id", 0)
    return None


def npc_flags_for(form) -> int:
    """Flags for a base object.  Unknown signatures get no flags."""
    signature = getattr(form, "signature", "")
    flags = 0
    if signature in HOSTILE_SIGNATURES:
        flags |= game_data.NPC_FLAG_HOSTILE
    else:
        flags |= game_data.NPC_FLAG_FRIENDLY
    if signature == "NPC_":
        flags |= game_data.NPC_FLAG_HUMANOID
    return flags


def npc_name_for(form, esm=None) -> str:
    """Display name: ``FULL``, then the template's ``FULL``, then the editor ID.

    ``FULL`` is what the game shows in the dialogue box and the crosshair
    label ("Doc Mitchell", "Goodsprings Settler"), so it always wins over the
    editor ID ("DocMitchell", "GSSettlerAM").
    """
    full = getattr(form, "full", None)
    if full:
        return full
    template = _template_name(form, esm)
    if template:
        return template
    edid = getattr(form, "edid", None)
    if edid:
        return _clean_edid(edid)
    return getattr(form, "signature", "") or "ACTOR"


def npc_defaults_for(form):
    """``(health, radius, height)`` for a base object."""
    return NPC_DEFAULTS.get(getattr(form, "signature", ""),
                            NPC_DEFAULTS["NPC_"])


def make_npc(ref, form, esm=None) -> game_data.GameNpc:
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
        name=npc_name_for(form, esm))


def append_npcs(game_cell, esm, cell, stats: dict | None = None,
                refs=None) -> int:
    """Append every actor of ``cell`` to ``game_cell``.  Returns the count.

    ``stats`` is an optional counter dict shared with the converter report; it
    receives ``npcs`` and ``hostile`` totals.  ``refs`` overrides the cell's
    source actor list: world conversion has already re-homed persistent actors
    and removed initially-disabled ones, and the runtime must see the same
    result the visual pass used.
    """
    added = 0
    source = refs if refs is not None else getattr(cell, "actors", ())
    for ref in source:
        form = esm.form(ref.base_id)
        if form is None or not form.is_actor:
            continue
        if form.signature not in NPC_SIGNATURES:
            continue
        npc = make_npc(ref, form, esm)
        if npc.form_id == 0:
            continue
        game_cell.npcs.append(npc)
        added += 1
        if stats is not None:
            stats["npcs"] = stats.get("npcs", 0) + 1
            if npc.flags & game_data.NPC_FLAG_HOSTILE:
                stats["hostile"] = stats.get("hostile", 0) + 1
    return added
