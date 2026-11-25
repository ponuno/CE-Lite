#!/usr/bin/env python3
"""Unit tests for the ``items.idx`` catalog (no game files required).

Run with:
    python tools/assets/test_item_index.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import game_data
import item_index


class FakeForm:
    def __init__(self, signature, edid=None, form_id=0, value=0, weight=0.0):
        self.signature = signature
        self.edid = edid
        self.form_id = form_id
        self.value = value
        self.weight = weight


class FakeEsm:
    def __init__(self, forms):
        self._forms = forms

    def form(self, form_id):
        return self._forms.get(form_id)


class DisplayNameTests(unittest.TestCase):
    def test_name_is_upper_cased(self):
        self.assertEqual(item_index.display_name(FakeForm("MISC", "Bottle")),
                         "BOTTLE")

    def test_name_falls_back_to_the_signature(self):
        self.assertEqual(item_index.display_name(FakeForm("MISC")), "MISC")

    def test_name_is_capped(self):
        name = item_index.display_name(FakeForm("MISC", "X" * 80))
        self.assertEqual(len(name), item_index.NAME_MAX - 1)

    def test_non_ascii_is_replaced(self):
        name = item_index.display_name(FakeForm("MISC", "Caf\u00e9"))
        self.assertTrue(all(32 <= ord(ch) < 127 for ch in name))


class EntryTests(unittest.TestCase):
    def test_flags_follow_the_signature(self):
        cases = {
            "WEAP": item_index.FLAG_WEAPON,
            "ALCH": item_index.FLAG_AID,
            "INGR": item_index.FLAG_AID,
            "ARMO": item_index.FLAG_APPAREL,
            "AMMO": item_index.FLAG_AMMO,
            "MISC": 0,
        }
        for signature, flag in cases.items():
            entry = item_index.entry_for(FakeForm(signature, "X"))
            self.assertEqual(entry.flags, flag, signature)

    def test_value_and_weight_are_copied(self):
        entry = item_index.entry_for(
            FakeForm("WEAP", "WeapBBGun", form_id=0x1234, value=36,
                     weight=2.0))
        self.assertEqual(entry.base_form_id, 0x1234)
        self.assertEqual(entry.value, 36)
        self.assertAlmostEqual(entry.weight, 2.0)


class CollectTests(unittest.TestCase):
    def _cell(self):
        cell = game_data.GameCell(form_id=0x1000)
        cell.items.append(game_data.GameItem(form_id=1, base_form_id=0x10))
        cell.containers.append(game_data.GameContainer(
            form_id=2, base_form_id=0x20, items=[(0x11, 3)]))
        cell.npcs.append(game_data.GameNpc(form_id=3, base_form_id=0x30))
        cell.npcs[0].items = [(0x12, 1)]
        return cell

    def test_every_referenced_base_object_is_collected(self):
        forms = {0x10: FakeForm("MISC", "A", form_id=0x10),
                 0x11: FakeForm("MISC", "B", form_id=0x11),
                 0x12: FakeForm("AMMO", "C", form_id=0x12)}
        entries = item_index.collect(FakeEsm(forms), [self._cell()])
        self.assertEqual([e.base_form_id for e in entries], [0x10, 0x11, 0x12])

    def test_unknown_base_objects_are_skipped(self):
        entries = item_index.collect(FakeEsm({}), [self._cell()])
        self.assertEqual(entries, [])

    def test_duplicates_are_merged(self):
        forms = {0x10: FakeForm("MISC", "A", form_id=0x10),
                 0x11: FakeForm("MISC", "B", form_id=0x11),
                 0x12: FakeForm("AMMO", "C", form_id=0x12)}
        cell = self._cell()
        cell.items.append(game_data.GameItem(form_id=9, base_form_id=0x10))
        entries = item_index.collect(FakeEsm(forms), [cell])
        self.assertEqual(len(entries), 3)


class RoundTripTests(unittest.TestCase):
    def test_write_then_read(self):
        entries = [
            item_index.ItemEntry(0x10, 30, 2.0, item_index.FLAG_WEAPON,
                                 "BB GUN"),
            item_index.ItemEntry(0x11, 1, 1.0, 0, "BOTTLE"),
        ]
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "items.idx")
            item_index.write(path, entries)
            back = item_index.read(path)
        self.assertEqual(len(back), 2)
        self.assertEqual(back[0].base_form_id, 0x10)
        self.assertEqual(back[0].value, 30)
        self.assertAlmostEqual(back[0].weight, 2.0)
        self.assertEqual(back[0].flags, item_index.FLAG_WEAPON)
        self.assertEqual(back[0].name, "BB GUN")
        self.assertEqual(back[1].name, "BOTTLE")

    def test_zero_form_ids_are_dropped(self):
        entries = [item_index.ItemEntry(0, 1, 1.0, 0, "BAD"),
                   item_index.ItemEntry(0x10, 1, 1.0, 0, "OK")]
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "items.idx")
            item_index.write(path, entries)
            back = item_index.read(path)
        self.assertEqual([e.base_form_id for e in back], [0x10])

    def test_bad_magic_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "items.idx")
            with open(path, "wb") as f:
                f.write(b"XXXX" + b"\x01\x00\x00\x00" + b"\x00\x00\x00\x00")
            with self.assertRaises(item_index.ItemIndexError):
                item_index.read(path)

    def test_truncated_file_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "items.idx")
            with open(path, "wb") as f:
                f.write(b"I5M1" + b"\x01\x00\x00\x00" + b"\x05\x00\x00\x00")
            with self.assertRaises(item_index.ItemIndexError):
                item_index.read(path)


if __name__ == "__main__":
    unittest.main(verbosity=2)
