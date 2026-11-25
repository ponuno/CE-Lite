#!/usr/bin/env python3
"""Unit tests for the G5M v5 item/container/inventory builder.

No game files are required: the ESM is replaced by small fakes.

Run with:
    python tools/assets/test_item_objects.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))
_TOOLS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _TOOLS_ROOT not in sys.path:
    sys.path.insert(0, _TOOLS_ROOT)

import game_data
import item_objects
from gameref import leveled


class FakeForm:
    def __init__(self, signature, edid=None, items=None, value=0, weight=0.0):
        self.signature = signature
        self.edid = edid
        self.items = list(items or ())
        self.value = value
        self.weight = weight


class FakeRef:
    def __init__(self, form_id, base_id, x=0.0, y=0.0, z=0.0,
                 rx=0.0, ry=0.0, rz=0.0):
        self.form_id = form_id
        self.base_id = base_id
        self.x = x
        self.y = y
        self.z = z
        self.rx = rx
        self.ry = ry
        self.rz = rz


class FakeCell:
    def __init__(self, form_id=0x1000):
        self.form_id = form_id


class FakeEsm:
    def __init__(self, forms, refs):
        self._forms = forms
        self._refs = refs

    def form(self, form_id):
        return self._forms.get(form_id)

    def refs(self, cell):
        return list(self._refs)


def make_cell():
    return game_data.GameCell(form_id=0x1000, gx=-18, gy=0)


class ClampTests(unittest.TestCase):
    def test_count_rejects_non_positive(self):
        self.assertEqual(item_objects._clamp_count(0), 0)
        self.assertEqual(item_objects._clamp_count(-5), 0)
        self.assertEqual(item_objects._clamp_count(None), 0)

    def test_count_is_capped(self):
        self.assertEqual(item_objects._clamp_count(10 ** 9),
                         item_objects.MAX_STACK)

    def test_stacks_merge_duplicates(self):
        stacks = item_objects._clamp_stacks([(0x10, 2), (0x10, 3)])
        self.assertEqual(stacks, [(0x10, 5)])

    def test_stacks_drop_zero_and_bad_rows(self):
        stacks = item_objects._clamp_stacks([(0x10, 0), (0, 4), (0x11, 1)])
        self.assertEqual(stacks, [(0x11, 1)])

    def test_stacks_are_truncated_to_the_runtime_pool(self):
        rows = [(0x100 + i, 1) for i in range(20)]
        stacks = item_objects._clamp_stacks(rows)
        self.assertEqual(len(stacks), item_objects.MAX_CONTAINER_STACKS)

    def test_truncation_is_reported(self):
        rows = [(0x100 + i, 1) for i in range(12)]
        stats = {}
        item_objects._clamp_stacks(rows, stats=stats)
        self.assertEqual(stats["clamped_stacks"], 1)
        self.assertEqual(stats["dropped_stacks"], 12 - 8)


class AppendTests(unittest.TestCase):
    def test_refs_override_reaches_items_outside_the_owning_cell(self):
        # World conversion hands over the position-based reference list; an
        # item filed in the ESM's persistent pseudo-cell must still be emitted.
        forms = {0x200: FakeForm("MISC", "BottleCap")}
        refs = [FakeRef(0x201, 0x200, x=1.0, y=2.0, z=3.0)]
        cell = make_cell()
        added = item_objects.append_items(
            cell, FakeEsm(forms, []), FakeCell(), {}, refs=refs)
        self.assertEqual(added, 1)
        self.assertEqual(cell.items[0].form_id, 0x201)

    def test_loose_item_carries_placement_and_value(self):
        forms = {0x200: FakeForm("MISC", "SensorModule", value=30,
                                 weight=2.0)}
        refs = [FakeRef(0x201, 0x200, x=1.0, y=2.0, z=3.0, rz=0.5)]
        cell = make_cell()
        stats = {}
        added = item_objects.append_items(cell, FakeEsm(forms, refs),
                                          FakeCell(), stats)
        self.assertEqual(added, 1)
        self.assertEqual(stats["items"], 1)
        item = cell.items[0]
        self.assertEqual(item.form_id, 0x201)
        self.assertEqual(item.base_form_id, 0x200)
        self.assertEqual(item.pos, (1.0, 2.0, 3.0))
        self.assertEqual(item.rot, (0.0, 0.0, 0.5))
        self.assertEqual(item.value, 30)
        self.assertAlmostEqual(item.weight, 2.0)

    def test_dynamic_body_reference_is_skipped(self):
        forms = {0x200: FakeForm("MISC")}
        refs = [FakeRef(0x201, 0x200)]
        cell = make_cell()
        added = item_objects.append_items(cell, FakeEsm(forms, refs),
                                          FakeCell(), None, {0x201})
        self.assertEqual(added, 0)
        self.assertEqual(cell.items, [])

    def test_container_contents_are_copied(self):
        forms = {0x300: FakeForm("CONT", "NVGSCrateContainer",
                                 items=[(0x10, 4), (0x11, 1)]),
                 0x10: FakeForm("MISC", "Bottle"),
                 0x11: FakeForm("MISC", "Can")}
        refs = [FakeRef(0x301, 0x300)]
        cell = make_cell()
        stats = {}
        item_objects.append_items(cell, FakeEsm(forms, refs), FakeCell(),
                                  stats)
        self.assertEqual(stats["containers"], 1)
        self.assertEqual(cell.containers[0].form_id, 0x301)
        self.assertEqual(cell.containers[0].items, [(0x10, 4), (0x11, 1)])

    def test_empty_container_is_still_emitted(self):
        forms = {0x300: FakeForm("CONT", "MetalBox01Empty", items=[])}
        refs = [FakeRef(0x301, 0x300)]
        cell = make_cell()
        item_objects.append_items(cell, FakeEsm(forms, refs), FakeCell())
        self.assertEqual(len(cell.containers), 1)
        self.assertEqual(cell.containers[0].items, [])

    def test_non_item_signatures_are_ignored(self):
        forms = {0x400: FakeForm("STAT"), 0x401: FakeForm("TREE")}
        refs = [FakeRef(0x402, 0x400), FakeRef(0x403, 0x401)]
        cell = make_cell()
        added = item_objects.append_items(cell, FakeEsm(forms, refs),
                                          FakeCell())
        self.assertEqual(added, 0)
        self.assertEqual(cell.containers, [])

    def test_missing_base_form_is_ignored(self):
        cell = make_cell()
        added = item_objects.append_items(cell, FakeEsm({}, [FakeRef(1, 2)]),
                                          FakeCell())
        self.assertEqual(added, 0)


class NpcInventoryTests(unittest.TestCase):
    def test_inventory_is_attached_to_the_actor(self):
        forms = {0x500: FakeForm("NPC_", "GSSunnySmiles",
                                 items=[(0x10, 2), (0x11, 1)]),
                 0x10: FakeForm("AMMO", "Ammo10mm"),
                 0x11: FakeForm("ALCH", "Stimpak")}
        cell = make_cell()
        cell.npcs.append(game_data.GameNpc(form_id=0x501, base_form_id=0x500))
        stats = {}
        item_objects.append_items(cell, FakeEsm(forms, []), FakeCell(), stats)
        self.assertEqual(cell.npcs[0].items, [(0x10, 2), (0x11, 1)])
        self.assertEqual(stats["npc_items"], 1)

    def test_actor_without_cnto_keeps_an_empty_inventory(self):
        forms = {0x500: FakeForm("NPC_", "GSSettlerAM", items=[])}
        cell = make_cell()
        cell.npcs.append(game_data.GameNpc(form_id=0x501, base_form_id=0x500))
        item_objects.append_items(cell, FakeEsm(forms, []), FakeCell())
        self.assertEqual(cell.npcs[0].items, [])


class LeveledListTests(unittest.TestCase):
    def _esm(self, forms):
        return FakeEsm(forms, [])

    def test_plain_item_resolves_to_itself(self):
        forms = {0x10: FakeForm("MISC", "Bottle")}
        rows = item_objects.resolve_stack(self._esm(forms), 0x10, 0)
        self.assertEqual(rows, [(0x10, 1)])

    def test_unknown_form_resolves_to_nothing(self):
        self.assertEqual(item_objects.resolve_stack(self._esm({}), 0x99, 0),
                         [])

    def test_use_all_list_returns_every_entry(self):
        forms = {0x20: FakeForm("LVLI", "ClutterHouseholdSmall100",
                                items=[(1, 0x10, 1), (1, 0x11, 1)]),
                 0x10: FakeForm("MISC", "Bottle"),
                 0x11: FakeForm("MISC", "Can")}
        forms[0x20].entries = [(1, 0x10, 1), (1, 0x11, 1)]
        forms[0x20].flags = item_objects.LVLI_USE_ALL
        rows = item_objects.resolve_stack(self._esm(forms), 0x20, 0)
        self.assertEqual(sorted(rows), [(0x10, 1), (0x11, 1)])

    def test_single_choice_list_is_seeded(self):
        forms = {0x20: FakeForm("LVLI", "Clutter"),
                 0x10: FakeForm("MISC", "Bottle"),
                 0x11: FakeForm("MISC", "Can")}
        forms[0x20].entries = [(1, 0x10, 1), (1, 0x11, 1)]
        forms[0x20].flags = 0
        picks = {item_objects.resolve_stack(self._esm(forms), 0x20, seed)[0][0]
                 for seed in range(8)}
        self.assertEqual(picks, {0x10, 0x11})

    def test_chance_none_can_empty_the_list(self):
        forms = {0x20: FakeForm("LVLI", "Rare"),
                 0x10: FakeForm("MISC", "Bottle")}
        forms[0x20].entries = [(1, 0x10, 1)]
        forms[0x20].chance_none = 100
        self.assertEqual(item_objects.resolve_stack(self._esm(forms), 0x20, 0),
                         [])

    def test_nested_list_is_expanded(self):
        forms = {0x20: FakeForm("LVLI", "Outer"),
                 0x21: FakeForm("LVLI", "Inner"),
                 0x10: FakeForm("MISC", "Bottle")}
        forms[0x20].entries = [(1, 0x21, 2)]
        forms[0x20].flags = item_objects.LVLI_USE_ALL
        forms[0x21].entries = [(1, 0x10, 3)]
        forms[0x21].flags = item_objects.LVLI_USE_ALL
        rows = item_objects.resolve_stack(self._esm(forms), 0x20, 0)
        self.assertEqual(rows, [(0x10, 6)])

    def test_level_band_excludes_entries_above_the_level(self):
        forms = {0x20: FakeForm("LVLI", "RaiderWeapon"),
                 0x10: FakeForm("WEAP", "Knife"),
                 0x11: FakeForm("WEAP", "PlasmaRifle")}
        forms[0x20].entries = [(1, 0x10, 1), (40, 0x11, 1)]
        forms[0x20].flags = 0
        picks = {item_objects.resolve_stack(self._esm(forms), 0x20, seed)[0][0]
                 for seed in range(16)}
        self.assertEqual(picks, {0x10})

    def test_level_band_without_the_flag_picks_the_highest(self):
        forms = {0x20: FakeForm("LVLI", "Mixed"),
                 0x10: FakeForm("MISC", "Bottle"),
                 0x11: FakeForm("MISC", "Can")}
        forms[0x20].entries = [(1, 0x10, 1), (5, 0x11, 1)]
        forms[0x20].flags = 0
        picks = {item_objects.resolve_stack(self._esm(forms), 0x20, seed,
                                            level=5)[0][0]
                 for seed in range(16)}
        self.assertEqual(picks, {0x11})

    def test_calc_all_below_reaches_lower_bands(self):
        forms = {0x20: FakeForm("LVLI", "Mixed"),
                 0x10: FakeForm("MISC", "Bottle"),
                 0x11: FakeForm("MISC", "Can")}
        forms[0x20].entries = [(1, 0x10, 1), (5, 0x11, 1)]
        forms[0x20].flags = leveled.CALC_ALL_BELOW
        picks = {item_objects.resolve_stack(self._esm(forms), 0x20, seed,
                                            level=5)[0][0]
                 for seed in range(16)}
        self.assertEqual(picks, {0x10, 0x11})

    def test_max_level_difference_sets_the_floor(self):
        forms = {0x20: FakeForm("LVLI", "Mixed"),
                 0x10: FakeForm("MISC", "Bottle"),
                 0x11: FakeForm("MISC", "Can")}
        forms[0x20].entries = [(1, 0x10, 1), (5, 0x11, 1)]
        forms[0x20].flags = leveled.CALC_ALL_BELOW
        narrow = {item_objects.resolve_stack(
            self._esm(forms), 0x20, seed, level=5, max_level_difference=2)[0][0]
            for seed in range(16)}
        self.assertEqual(narrow, {0x11})

    def test_default_level_is_one(self):
        forms = {0x20: FakeForm("LVLI", "Mixed"),
                 0x10: FakeForm("MISC", "Bottle"),
                 0x11: FakeForm("MISC", "Can")}
        forms[0x20].entries = [(1, 0x10, 1), (5, 0x11, 1)]
        forms[0x20].flags = 0
        picks = {item_objects.resolve_stack(self._esm(forms), 0x20, seed)[0][0]
                 for seed in range(16)}
        self.assertEqual(picks, {0x10})

    def test_cycle_terminates(self):
        forms = {0x20: FakeForm("LVLI", "Loop")}
        forms[0x20].entries = [(1, 0x20, 1)]
        forms[0x20].flags = item_objects.LVLI_USE_ALL
        self.assertEqual(item_objects.resolve_stack(self._esm(forms), 0x20, 0),
                         [])


class RoundTripTests(unittest.TestCase):
    def test_v5_sections_survive_write_and_read(self):
        scene = game_data.GameScene()
        cell = make_cell()
        cell.npcs.append(game_data.GameNpc(form_id=0x501, base_form_id=0x500,
                                           name="GSSunnySmiles"))
        cell.npcs[0].items = [(0x10, 2)]
        cell.items.append(game_data.GameItem(form_id=0x201, base_form_id=0x200,
                                             pos=(1.0, 2.0, 3.0),
                                             rot=(0.0, 0.0, 0.5), count=3,
                                             value=30, weight=2.0))
        cell.containers.append(game_data.GameContainer(
            form_id=0x301, base_form_id=0x300, items=[(0x10, 4)]))
        scene.cells.append(cell)

        path = os.path.join(tempfile.gettempdir(), "item_objects_rt.g5m")
        game_data.write_g5m(path, [scene])
        try:
            back = game_data.read_g5m(path)[0].cells[0]
        finally:
            os.unlink(path)
        self.assertEqual(back.items[0].count, 3)
        self.assertEqual(back.items[0].value, 30)
        self.assertAlmostEqual(back.items[0].weight, 2.0)
        self.assertEqual(back.containers[0].items, [(0x10, 4)])
        self.assertEqual(back.npcs[0].items, [(0x10, 2)])


if __name__ == "__main__":
    unittest.main(verbosity=2)
