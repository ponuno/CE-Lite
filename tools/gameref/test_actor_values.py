#!/usr/bin/env python3
"""Unit tests for the actor-value catalog.

Run with:
    python tools/gameref/test_actor_values.py
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import actor_values as av


class TableTests(unittest.TestCase):
    def test_every_index_is_present_exactly_once(self):
        self.assertEqual(av.COUNT, 77)
        self.assertEqual(sorted(av.BY_INDEX), list(range(77)))

    def test_identifiers_are_unique(self):
        self.assertEqual(len(av.BY_IDENTIFIER), av.COUNT)

    def test_display_names_are_unique(self):
        self.assertEqual(len(av.BY_DISPLAY), av.COUNT)

    def test_sections_are_known(self):
        for value in av.BY_INDEX.values():
            self.assertIn(value.section, av.SECTIONS, value)

    def test_bands_cover_every_index(self):
        for value in av.BY_INDEX.values():
            self.assertNotEqual(value.band, "unknown", value)


class SpotCheckTests(unittest.TestCase):
    """Values a wrong table would get wrong."""

    def test_special_stats(self):
        self.assertEqual(av.by_index(5).identifier, "strength")
        self.assertEqual(av.by_index(11).identifier, "luck")
        self.assertEqual(av.by_index(11).section, "attribute")

    def test_health_is_derived_not_attribute(self):
        self.assertEqual(av.by_index(16).identifier, "health")
        self.assertEqual(av.by_index(16).section, "derived_attribute")

    def test_skills_start_at_barter(self):
        self.assertEqual(av.by_index(32).identifier, "barter")
        self.assertEqual(av.by_index(45).identifier, "unarmed")
        self.assertEqual(len(av.in_band("skill")), 14)

    def test_small_guns_keeps_the_game_display_name(self):
        value = av.by_identifier("small_guns")
        self.assertIsNotNone(value)
        self.assertEqual(value.index, 41)
        self.assertEqual(value.display, "Guns")

    def test_hardcore_meters(self):
        self.assertEqual(av.by_index(73).identifier, "dehydration")
        self.assertEqual(av.by_index(74).identifier, "hunger")
        self.assertEqual(av.by_index(75).identifier, "sleep_deprivation")

    def test_resistances_are_not_a_contiguous_band(self):
        # 18-20 sit inside the derived-attribute band, 52 and 58-61 inside the
        # int-value band.  A range check would get this wrong, which is why the
        # section is stored rather than derived.
        resistances = av.in_section("resistance")
        self.assertEqual(len(resistances), 9)
        self.assertEqual([v.index for v in resistances],
                         [18, 19, 20, 52, 58, 59, 60, 61, 76])
        self.assertEqual(av.by_index(18).band, "derived_attribute")
        self.assertEqual(av.by_index(58).band, "int_value")

    def test_ai_attributes_are_not_special(self):
        self.assertEqual(av.by_index(0).identifier, "aggression")
        self.assertEqual(av.by_index(0).section, "ai_attribute")
        self.assertEqual(len(av.in_band("ai_attribute")), 5)


class LookupTests(unittest.TestCase):
    def test_by_identifier_is_case_insensitive(self):
        self.assertEqual(av.by_identifier("SPEECH").index, 43)

    def test_by_display_is_case_insensitive(self):
        self.assertEqual(av.by_display("speech").index, 43)

    def test_unknown_index_returns_none(self):
        self.assertIsNone(av.by_index(77))
        self.assertIsNone(av.by_index(-1))

    def test_describe(self):
        self.assertEqual(av.describe(16),
                         "16 health (Health) derived_attribute")
        self.assertIn("unknown", av.describe(999))


if __name__ == "__main__":
    unittest.main()
