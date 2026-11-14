#!/usr/bin/env python3
"""Unit tests for leveled-list selection.

Run with:
    python tools/gameref/test_leveled.py
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import leveled as lv

A, B, C, D, E = 0xA, 0xB, 0xC, 0xD, 0xE


class Scripted:
    """An RNG that returns fixed values and records the ranges it was asked for."""

    def __init__(self, *values):
        self.values = list(values)
        self.ranges = []

    def randrange(self, stop):
        self.ranges.append(stop)
        if not self.values:
            raise AssertionError(f"RNG exhausted, asked for randrange({stop})")
        value = self.values.pop(0)
        if not 0 <= value < stop:
            raise AssertionError(f"scripted {value} is outside randrange({stop})")
        return value


def spec(*entries, chance_none=0, flags=0, difference=0):
    return lv.ListSpec(entries=tuple(entries), chance_none=chance_none,
                       flags=flags, max_level_difference=difference)


def entry(level, form_id, count=1):
    return lv.Entry(level=level, form_id=form_id, count=count)


class ChanceNoneTests(unittest.TestCase):
    def test_zero_never_skips(self):
        rng = Scripted(0)
        picked = lv.select_one(spec(entry(1, A), chance_none=0), 1, rng)
        self.assertEqual(picked.form_id, A)
        self.assertEqual(rng.ranges, [1])

    def test_hundred_always_skips(self):
        for roll in (0, 50, 99):
            rng = Scripted(roll)
            self.assertIsNone(
                lv.select_one(spec(entry(1, A), chance_none=100), 1, rng))

    def test_boundary_is_strictly_less_than(self):
        # roll < chance skips, so a roll equal to the chance still yields.
        self.assertIsNone(
            lv.select_one(spec(entry(1, A), chance_none=50), 1, Scripted(49)))
        self.assertEqual(
            lv.select_one(spec(entry(1, A), chance_none=50), 1,
                          Scripted(50, 0)).form_id, A)

    def test_roll_happens_before_the_band(self):
        rng = Scripted(50, 0)
        lv.select_one(spec(entry(1, A), chance_none=10), 1, rng)
        self.assertEqual(rng.ranges, [100, 1])


class BandTests(unittest.TestCase):
    def test_picks_the_highest_level_at_or_below(self):
        table = spec(entry(1, A), entry(5, B), entry(5, C), entry(10, D))
        rng = Scripted(0)
        self.assertEqual(lv.select_one(table, 5, rng).form_id, B)
        self.assertEqual(rng.ranges, [2])
        self.assertEqual(lv.select_one(table, 5, Scripted(1)).form_id, C)

    def test_entries_above_the_level_are_excluded(self):
        table = spec(entry(1, A), entry(5, B), entry(10, D))
        rng = Scripted(0)
        self.assertEqual(lv.select_one(table, 10, rng).form_id, D)
        self.assertEqual(rng.ranges, [1])

    def test_level_between_bands(self):
        table = spec(entry(1, A), entry(5, B), entry(10, D))
        self.assertEqual(lv.select_one(table, 4, Scripted(0)).form_id, A)
        self.assertEqual(lv.select_one(table, 9, Scripted(0)).form_id, B)

    def test_level_below_every_entry_yields_nothing(self):
        self.assertIsNone(lv.select_one(spec(entry(5, B)), 1, Scripted()))

    def test_level_zero_entry_does_not_open_a_band(self):
        # Upstream only opens a band when the level is above the running
        # lastLevel, which starts at 0; a level-0 entry never qualifies.
        self.assertIsNone(lv.select_one(spec(entry(0, A)), 5, Scripted()))

    def test_level_zero_entry_is_skipped_but_a_later_band_still_opens(self):
        table = spec(entry(0, A), entry(5, B))
        rng = Scripted(0)
        self.assertEqual(lv.select_one(table, 5, rng).form_id, B)
        self.assertEqual(rng.ranges, [1])

    def test_empty_list(self):
        self.assertIsNone(lv.select_one(spec(), 5, Scripted()))


class CalcAllBelowTests(unittest.TestCase):
    def test_flag_widens_the_band_to_everything_below(self):
        table = spec(entry(1, A), entry(5, B), entry(5, C),
                     flags=lv.CALC_ALL_BELOW)
        rng = Scripted(0)
        self.assertEqual(lv.select_one(table, 5, rng).form_id, A)
        self.assertEqual(rng.ranges, [3])

    def test_zero_difference_drops_the_floor_to_minus_one(self):
        # max_level_difference 0 means "no floor at all", not "floor = level".
        table = spec(entry(1, A), entry(5, B), flags=lv.CALC_ALL_BELOW,
                     difference=0)
        rng = Scripted(0)
        lv.select_one(table, 5, rng)
        self.assertEqual(rng.ranges, [2])

    def test_difference_sets_the_floor(self):
        table = spec(entry(1, A), entry(5, B), entry(5, C),
                     flags=lv.CALC_ALL_BELOW, difference=2)
        rng = Scripted(0)
        self.assertEqual(lv.select_one(table, 5, rng).form_id, B)
        self.assertEqual(rng.ranges, [2])

    def test_flag_off_ignores_the_difference(self):
        table = spec(entry(1, A), entry(5, B), difference=2)
        rng = Scripted(0)
        lv.select_one(table, 5, rng)
        self.assertEqual(rng.ranges, [1])

    def test_mode_forces_the_widening_without_the_flag(self):
        table = spec(entry(1, A), entry(5, B))
        rng = Scripted(0)
        lv.select_one(table, 5, rng, mode=1)
        self.assertEqual(rng.ranges, [2])

    def test_mode_uses_the_difference(self):
        table = spec(entry(1, A), entry(5, B), difference=2)
        rng = Scripted(0)
        lv.select_one(table, 5, rng, mode=1)
        self.assertEqual(rng.ranges, [1])

    def test_no_entry_meets_the_floor_still_picks_the_lowest_band(self):
        # Upstream sets the band pointer even when foundRange stays false, so
        # the lowest band is used rather than yielding nothing.
        table = spec(entry(1, A), entry(1, B), flags=lv.CALC_ALL_BELOW,
                     difference=4)
        rng = Scripted(0)
        self.assertEqual(lv.select_one(table, 5, rng).form_id, A)
        self.assertEqual(rng.ranges, [2])


class SelectionLevelClampTests(unittest.TestCase):
    def test_level_is_clamped_to_the_highest_entry(self):
        # Without the clamp the floor would be 20-15=5 and the level-1 entry
        # would drop out; with it the floor is 10-15=-5 and all three stay.
        table = spec(entry(1, A), entry(5, B), entry(10, D),
                     flags=lv.CALC_ALL_BELOW, difference=15)
        rng = Scripted(0)
        lv.populate(table, 20, 1, rng)
        self.assertEqual(rng.ranges, [3])

    def test_clamp_does_not_apply_without_the_flag(self):
        table = spec(entry(1, A), entry(5, B), entry(10, D), difference=15)
        rng = Scripted(0)
        lv.populate(table, 20, 1, rng)
        self.assertEqual(rng.ranges, [1])


class PopulateTests(unittest.TestCase):
    def test_level_is_floored_at_one(self):
        table = spec(entry(1, A))
        self.assertEqual(lv.populate(table, 0, 1, Scripted(0)), [(A, 1)])
        self.assertEqual(lv.populate(table, -5, 1, Scripted(0)), [(A, 1)])

    def test_count_scales_the_result(self):
        table = spec(entry(1, A, count=3))
        self.assertEqual(lv.populate(table, 1, 2, Scripted(0)), [(A, 6)])

    def test_zero_count_yields_nothing(self):
        self.assertEqual(lv.populate(spec(entry(1, A)), 1, 0, Scripted()), [])

    def test_empty_list_yields_nothing(self):
        self.assertEqual(lv.populate(spec(), 1, 1, Scripted()), [])

    def test_chance_none_yields_nothing(self):
        table = spec(entry(1, A), chance_none=100)
        self.assertEqual(lv.populate(table, 1, 1, Scripted(0)), [])

    def test_zero_form_is_skipped(self):
        table = spec(entry(1, 0))
        self.assertEqual(lv.populate(table, 1, 1, Scripted(0)), [])

    def test_zero_entry_count_is_skipped(self):
        table = spec(entry(1, A, count=0))
        self.assertEqual(lv.populate(table, 1, 1, Scripted(0)), [])

    def test_use_all_gives_every_entry(self):
        table = spec(entry(1, A), entry(5, B, count=2), flags=lv.USE_ALL)
        self.assertEqual(lv.populate(table, 5, 1, Scripted(0)),
                         [(A, 1), (B, 2)])

    def test_use_all_scales_by_count(self):
        table = spec(entry(1, A), entry(5, B, count=2), flags=lv.USE_ALL)
        self.assertEqual(lv.populate(table, 5, 3, Scripted(0)),
                         [(A, 3), (B, 6)])

    def test_use_all_rolls_chance_none_once(self):
        table = spec(entry(1, A), entry(5, B), flags=lv.USE_ALL,
                     chance_none=50)
        rng = Scripted(49)
        self.assertEqual(lv.populate(table, 5, 1, rng), [])
        self.assertEqual(rng.ranges, [100])

    def test_use_all_ignores_the_level(self):
        table = spec(entry(1, A), entry(50, B), flags=lv.USE_ALL)
        self.assertEqual(lv.populate(table, 1, 1, Scripted(0)),
                         [(A, 1), (B, 1)])

    def test_mult_calc_rolls_once_per_unit(self):
        table = spec(entry(5, A), entry(5, B),
                     flags=lv.CALC_FOR_EACH_IN_COUNT)
        rng = Scripted(0, 1, 0)
        self.assertEqual(lv.populate(table, 5, 3, rng),
                         [(A, 1), (B, 1), (A, 1)])
        self.assertEqual(rng.ranges, [2, 2, 2])

    def test_mult_calc_does_not_scale_by_count(self):
        table = spec(entry(1, A, count=2), flags=lv.CALC_FOR_EACH_IN_COUNT)
        self.assertEqual(lv.populate(table, 1, 3, Scripted(0, 0, 0)),
                         [(A, 2), (A, 2), (A, 2)])

    def test_mult_calc_skips_empty_rolls(self):
        table = spec(entry(1, A), chance_none=50,
                     flags=lv.CALC_FOR_EACH_IN_COUNT)
        rng = Scripted(10, 90, 0, 10)
        self.assertEqual(lv.populate(table, 1, 3, rng), [(A, 1)])


class NestedTests(unittest.TestCase):
    def test_nested_list_multiplies_counts(self):
        inner = spec(entry(1, B, count=3))
        outer = spec(entry(1, A, count=2))
        rows = lv.populate(outer, 1, 1, Scripted(0, 0),
                           resolve=lambda form: inner if form == A else None)
        self.assertEqual(rows, [(B, 6)])

    def test_nested_list_is_scaled_by_the_outer_count(self):
        inner = spec(entry(1, B, count=3))
        outer = spec(entry(1, A, count=2))
        rows = lv.populate(outer, 1, 4, Scripted(0, 0),
                           resolve=lambda form: inner if form == A else None)
        self.assertEqual(rows, [(B, 24)])

    def test_unresolved_form_is_emitted_as_is(self):
        outer = spec(entry(1, A))
        rows = lv.populate(outer, 1, 1, Scripted(0), resolve=lambda form: None)
        self.assertEqual(rows, [(A, 1)])

    def test_without_resolve_nested_lists_stay_opaque(self):
        outer = spec(entry(1, A))
        self.assertEqual(lv.populate(outer, 1, 1, Scripted(0)), [(A, 1)])

    def test_depth_guard_stops_a_cycle(self):
        loop = spec(entry(1, A))
        rows = lv.populate(loop, 1, 1, Scripted(*([0] * 20)),
                           resolve=lambda form: loop)
        self.assertEqual(rows, [])

    def test_depth_guard_allows_a_short_chain(self):
        inner = spec(entry(1, B))
        middle = spec(entry(1, A))
        outer = spec(entry(1, E))
        table = {E: middle, A: inner}
        rows = lv.populate(outer, 1, 1, Scripted(0, 0, 0),
                           resolve=lambda form: table.get(form))
        self.assertEqual(rows, [(B, 1)])


class MergeTests(unittest.TestCase):
    def test_sums_duplicates_keeping_first_seen_order(self):
        self.assertEqual(lv.merge([(A, 1), (B, 2), (A, 3)]),
                         [(A, 4), (B, 2)])

    def test_drops_zero_forms_and_counts(self):
        self.assertEqual(lv.merge([(0, 5), (A, 0), (A, -1), (B, 2)]),
                         [(B, 2)])

    def test_empty(self):
        self.assertEqual(lv.merge([]), [])


class FlagTests(unittest.TestCase):
    def test_flag_properties(self):
        table = spec(flags=lv.CALC_ALL_BELOW | lv.USE_ALL)
        self.assertTrue(table.calc_all_below)
        self.assertTrue(table.use_all)
        self.assertFalse(table.calc_for_each_in_count)

    def test_flag_values(self):
        self.assertEqual(lv.CALC_ALL_BELOW, 0x01)
        self.assertEqual(lv.CALC_FOR_EACH_IN_COUNT, 0x02)
        self.assertEqual(lv.USE_ALL, 0x04)


if __name__ == "__main__":
    unittest.main()
