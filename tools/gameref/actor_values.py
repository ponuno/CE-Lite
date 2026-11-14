#!/usr/bin/env python3
"""The 77 actor values: index, identifier, display name, section, band.

An actor value is the game's name for a number that belongs to an actor: a
SPECIAL stat, a skill, a resistance, a limb condition, a hardcore meter.  The
converter and the runtime both need the same mapping, and both used to carry
their own partial copy of it.

The table is keyed by the **index**, which is what a ``CTDA`` parameter and an
``AVIF`` record carry.  ``identifier`` is ours (snake_case, stable, safe to use
as a JSON key); ``display`` is the game's own spelling and is what a UI should
show.  ``section`` is the game's classification, which is *not* derivable from
the index: resistances sit inside the derived-attribute band (18-20) and inside
the int-value band (52, 58-61, 76), so a range check alone gets them wrong.

``band`` is the index range the game itself uses for iteration
(``ActorValue::Index`` start/end constants).  It answers "which values does a
loop over skills visit", which ``section`` does not.

Source: fnv_decomp ``include/ActorValue.h`` (the index enum and the band
constants) and ``src/fallout_shared/actorvalue.cpp`` (the registration table
that pairs each index with its name and section).  The two agree on all 77
values.  See ``docs/UPSTREAM-fnv_decomp.md``.

Two spellings are corrected here and noted so a diff against upstream is not
confusing: upstream writes ``SleepDeprevation`` (sic) and names the small-guns
skill ``Guns``; the identifiers below are ``sleep_deprivation`` and
``small_guns``, and ``display`` keeps the game's text.
"""
from __future__ import annotations

from typing import NamedTuple

# Index bands, from the game's own start/end constants.  Half-open: [start, end).
BANDS = (
    ("ai_attribute", 0, 5),
    ("attribute", 5, 12),
    ("derived_attribute", 12, 25),
    ("condition", 25, 32),
    ("skill", 32, 46),
    ("int_value", 46, 62),
    ("variable", 62, 76),
    ("tail", 76, 77),
)

SECTIONS = (
    "ai_attribute", "attribute", "derived_attribute", "condition", "skill",
    "int_value", "resistance", "variable",
)


class ActorValue(NamedTuple):
    index: int
    identifier: str
    display: str
    section: str

    @property
    def band(self) -> str:
        for name, lo, hi in BANDS:
            if lo <= self.index < hi:
                return name
        return "unknown"


# (index, identifier, display, section)
_TABLE = (
    ( 0, "aggression", "Aggression", "ai_attribute"),
    ( 1, "confidence", "Confidence", "ai_attribute"),
    ( 2, "energy", "Energy", "ai_attribute"),
    ( 3, "responsibility", "Responsibility", "ai_attribute"),
    ( 4, "mood", "Mood", "ai_attribute"),
    ( 5, "strength", "Strength", "attribute"),
    ( 6, "perception", "Perception", "attribute"),
    ( 7, "endurance", "Endurance", "attribute"),
    ( 8, "charisma", "Charisma", "attribute"),
    ( 9, "intelligence", "Intelligence", "attribute"),
    (10, "agility", "Agility", "attribute"),
    (11, "luck", "Luck", "attribute"),
    (12, "action_points", "ActionPoints", "derived_attribute"),
    (13, "carry_weight", "CarryWeight", "derived_attribute"),
    (14, "critical_chance", "CritChance", "derived_attribute"),
    (15, "healing_rate", "HealRate", "derived_attribute"),
    (16, "health", "Health", "derived_attribute"),
    (17, "melee_damage", "MeleeDamage", "derived_attribute"),
    (18, "damage_resistance", "DamageResist", "resistance"),
    (19, "poison_resistance", "PoisonResist", "resistance"),
    (20, "radiation_resistance", "RadResist", "resistance"),
    (21, "speed_mult", "SpeedMult", "derived_attribute"),
    (22, "fatigue", "Fatigue", "derived_attribute"),
    (23, "karma", "Karma", "derived_attribute"),
    (24, "experience_points", "XP", "derived_attribute"),
    (25, "perception_condition", "PerceptionCondition", "condition"),
    (26, "endurance_condition", "EnduranceCondition", "condition"),
    (27, "left_attack_condition", "LeftAttackCondition", "condition"),
    (28, "right_attack_condition", "RightAttackCondition", "condition"),
    (29, "left_mobility_condition", "LeftMobilityCondition", "condition"),
    (30, "right_mobility_condition", "RightMobilityCondition", "condition"),
    (31, "brain_condition", "BrainCondition", "condition"),
    (32, "barter", "Barter", "skill"),
    (33, "big_guns", "BigGuns", "skill"),
    (34, "energy_weapons", "EnergyWeapons", "skill"),
    (35, "explosives", "Explosives", "skill"),
    (36, "lockpick", "Lockpick", "skill"),
    (37, "medicine", "Medicine", "skill"),
    (38, "melee_weapons", "MeleeWeapons", "skill"),
    (39, "repair", "Repair", "skill"),
    (40, "science", "Science", "skill"),
    (41, "small_guns", "Guns", "skill"),
    (42, "sneak", "Sneak", "skill"),
    (43, "speech", "Speech", "skill"),
    (44, "survival", "Survival", "skill"),
    (45, "unarmed", "Unarmed", "skill"),
    (46, "inventory_weight", "InventoryWeight", "derived_attribute"),
    (47, "paralysis", "Paralysis", "int_value"),
    (48, "invisibility", "Invisibility", "int_value"),
    (49, "chameleon", "Chameleon", "int_value"),
    (50, "night_eye_bonus", "NightEye", "int_value"),
    (51, "turbo", "Turbo", "int_value"),
    (52, "fire_resistance", "FireResist", "resistance"),
    (53, "water_breathing", "WaterBreathing", "int_value"),
    (54, "radiation_rads", "RadiationRads", "int_value"),
    (55, "bloody_mess", "BloodyMess", "int_value"),
    (56, "unarmed_damage", "UnarmedDamage", "derived_attribute"),
    (57, "assistance", "Assistance", "ai_attribute"),
    (58, "electrical_resistance", "ElectricResist", "resistance"),
    (59, "frost_resistance", "FrostResist", "resistance"),
    (60, "energy_resistance", "EnergyResist", "resistance"),
    (61, "emp_resistance", "EmpResist", "resistance"),
    (62, "variable_01", "Variable01", "variable"),
    (63, "variable_02", "Variable02", "variable"),
    (64, "variable_03", "Variable03", "variable"),
    (65, "variable_04", "Variable04", "variable"),
    (66, "variable_05", "Variable05", "variable"),
    (67, "variable_06", "Variable06", "variable"),
    (68, "variable_07", "Variable07", "variable"),
    (69, "variable_08", "Variable08", "variable"),
    (70, "variable_09", "Variable09", "variable"),
    (71, "variable_10", "Variable10", "variable"),
    (72, "ignore_crippled_limbs", "IgnoreCrippledLimbs", "variable"),
    (73, "dehydration", "Dehydration", "int_value"),
    (74, "hunger", "Hunger", "int_value"),
    (75, "sleep_deprivation", "SleepDeprivation", "int_value"),
    (76, "damage_threshold", "DamageThreshold", "resistance"),
)

BY_INDEX = {row[0]: ActorValue(*row) for row in _TABLE}
BY_IDENTIFIER = {row[1]: BY_INDEX[row[0]] for row in _TABLE}
BY_DISPLAY = {row[2].lower(): BY_INDEX[row[0]] for row in _TABLE}

COUNT = len(_TABLE)


def by_index(index: int) -> ActorValue | None:
    """The actor value at ``index``, or None when the index is out of range."""
    return BY_INDEX.get(int(index))


def by_identifier(identifier: str) -> ActorValue | None:
    return BY_IDENTIFIER.get(str(identifier).strip().lower())


def by_display(name: str) -> ActorValue | None:
    """Look up by the game's own spelling, case-insensitively."""
    return BY_DISPLAY.get(str(name).strip().lower())


def in_band(band: str) -> tuple[ActorValue, ...]:
    """Every actor value whose index falls in ``band``, in index order."""
    return tuple(v for v in BY_INDEX.values() if v.band == band)


def in_section(section: str) -> tuple[ActorValue, ...]:
    return tuple(v for v in BY_INDEX.values() if v.section == section)


def describe(index: int) -> str:
    """One line for a log or a report: ``16 health (Health) derived_attribute``."""
    value = by_index(index)
    if value is None:
        return f"{index} <unknown actor value>"
    return f"{value.index} {value.identifier} ({value.display}) {value.section}"
