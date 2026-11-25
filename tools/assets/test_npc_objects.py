#!/usr/bin/env python3
"""Unit tests for the G5M v4 NPC record builder (no game files required).

Run with:
    python tools/assets/test_npc_objects.py
"""

from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import game_data
import npc_objects


class FakeForm:
    def __init__(self, signature, edid=None, model="actors\\npc.nif",
                 full=None, template_id=0):
        self.signature = signature
        self.edid = edid
        self.model = model
        self.full = full
        self.template_id = template_id

    @property
    def is_actor(self):
        return self.signature in ("NPC_", "CREA")


class FakeRef:
    def __init__(self, form_id, base_id, x=0.0, y=0.0, z=0.0, rz=0.0,
                 scale=1.0):
        self.form_id = form_id
        self.base_id = base_id
        self.x = x
        self.y = y
        self.z = z
        self.rz = rz
        self.scale = scale


class FakeCell:
    def __init__(self, actors=()):
        self.actors = list(actors)


class FakeEsm:
    def __init__(self, forms):
        self._forms = forms

    def form(self, form_id):
        return self._forms.get(form_id)


class NpcObjectTests(unittest.TestCase):
    def test_flags(self):
        # A person is friendly and humanoid; a creature is hostile and gets the
        # quadruped layout instead.
        self.assertEqual(npc_objects.npc_flags_for(FakeForm("NPC_")),
                         game_data.NPC_FLAG_FRIENDLY
                         | game_data.NPC_FLAG_HUMANOID)
        self.assertEqual(npc_objects.npc_flags_for(FakeForm("CREA")),
                         game_data.NPC_FLAG_HOSTILE)

    def test_name(self):
        self.assertEqual(npc_objects.npc_name_for(FakeForm("NPC_", "Ringo")),
                         "Ringo")
        self.assertEqual(npc_objects.npc_name_for(FakeForm("CREA")), "CREA")
        self.assertEqual(npc_objects.npc_name_for(FakeForm("")), "ACTOR")

    def test_name_prefers_full(self):
        # FULL is what the game shows; the editor ID is only a fallback.
        form = FakeForm("NPC_", "GSSettlerAM", full="Goodsprings Settler")
        self.assertEqual(npc_objects.npc_name_for(form),
                         "Goodsprings Settler")

    def test_name_from_template(self):
        # A leveled actor has no FULL of its own; its template does.
        template = FakeForm("NPC_", "GSPGAAM", full="Powder Ganger")
        form = FakeForm("NPC_", "LvlGoodspringsPowderGanger",
                        template_id=0x00104C6A)
        esm = FakeEsm({0x00104C6A: template})
        self.assertEqual(npc_objects.npc_name_for(form, esm), "Powder Ganger")

    def test_name_template_cycle(self):
        # A TPLT loop must terminate instead of recursing forever.
        first = FakeForm("NPC_", "A", template_id=2)
        second = FakeForm("NPC_", "B", template_id=1)
        esm = FakeEsm({1: first, 2: second})
        self.assertEqual(npc_objects.npc_name_for(first, esm), "A")

    def test_name_cleans_spawner_edid(self):
        cases = {
            "LvlGoodspringsPowderGanger": "Goodsprings Powder Ganger",
            "VSpawnTier1CoyoteMed": "Coyote",
            "VSpawnTier1CoyoteSmall": "Coyote",
            "VSpawnTier1RadroachMedNR": "Radroach",
            "VSpawnDeathclawTier1PIT": "Deathclaw",
        }
        for edid, expected in cases.items():
            self.assertEqual(
                npc_objects.npc_name_for(FakeForm("CREA", edid)), expected,
                edid)

    def test_name_keeps_compound_edid(self):
        # An acronym run reads worse split up, so the raw ID is kept.
        for edid in ("VSpawnVHDIntPreBattleNCRTrooper7",
                     "SpawnOVSewerFiend2MeleePIT",
                     "vHDLVLCLLegionary"):
            self.assertEqual(
                npc_objects.npc_name_for(FakeForm("NPC_", edid)), edid)

    def test_defaults(self):
        # 128 is the shipped human C3M's height, soles to the top of the hair.
        # The old 72 stopped at the chest, which put the head outside the
        # hitbox and made headshots impossible.
        health, radius, height = npc_objects.npc_defaults_for(
            FakeForm("NPC_"))
        self.assertEqual((health, radius, height), (50.0, 16.0, 128.0))
        health, radius, height = npc_objects.npc_defaults_for(
            FakeForm("CREA"))
        self.assertEqual((health, radius, height), (35.0, 24.0, 48.0))

    def test_make_npc(self):
        ref = FakeRef(0x0010D2A1, 0x000E77E1, 10.0, 20.0, 30.0, 0.5)
        npc = npc_objects.make_npc(ref, FakeForm("NPC_", "Ringo"))
        self.assertEqual(npc.form_id, 0x0010D2A1)
        self.assertEqual(npc.base_form_id, 0x000E77E1)
        self.assertEqual(npc.pos, (10.0, 20.0, 30.0))
        self.assertAlmostEqual(npc.yaw, 0.5)
        self.assertEqual(npc.flags, game_data.NPC_FLAG_FRIENDLY
                         | game_data.NPC_FLAG_HUMANOID)
        self.assertEqual(npc.name, "Ringo")
        self.assertAlmostEqual(npc.health, 50.0)

    def test_scale(self):
        ref = FakeRef(0x0010D2A1, 0x000E77E1, scale=2.0)
        npc = npc_objects.make_npc(ref, FakeForm("NPC_"))
        self.assertAlmostEqual(npc.radius, 32.0)
        self.assertAlmostEqual(npc.height, 256.0)

        # An absurd scale is ignored rather than producing a giant capsule.
        ref = FakeRef(0x0010D2A1, 0x000E77E1, scale=100.0)
        npc = npc_objects.make_npc(ref, FakeForm("NPC_"))
        self.assertAlmostEqual(npc.radius, 16.0)

    def test_minimum_capsule(self):
        ref = FakeRef(0x0010D2A1, 0x000E77E1, scale=0.1)
        npc = npc_objects.make_npc(ref, FakeForm("NPC_"))
        self.assertGreaterEqual(npc.radius, npc_objects.MIN_RADIUS)
        self.assertGreaterEqual(npc.height, npc_objects.MIN_HEIGHT)

    def test_append_npcs(self):
        forms = {
            0x000E77E1: FakeForm("NPC_", "Ringo"),
            0x000E77E2: FakeForm("CREA", "Coyote"),
            0x000E77E3: FakeForm("STAT", "Rock"),
        }
        esm = FakeEsm(forms)
        cell = FakeCell([
            FakeRef(0x0010D2A1, 0x000E77E1),
            FakeRef(0x0010D2A2, 0x000E77E2),
            FakeRef(0x0010D2A3, 0x000E77E3),   # not an actor
            FakeRef(0x0010D2A4, 0x00DEAD00),   # missing base form
            FakeRef(0, 0x000E77E1),            # no form ID
        ])
        game_cell = game_data.GameCell(form_id=0x000DAEBB)
        stats = {}
        added = npc_objects.append_npcs(game_cell, esm, cell, stats)
        self.assertEqual(added, 2)
        self.assertEqual(len(game_cell.npcs), 2)
        self.assertEqual(stats["npcs"], 2)
        self.assertEqual(stats["hostile"], 1)
        self.assertEqual(game_cell.npcs[0].name, "Ringo")
        self.assertEqual(game_cell.npcs[1].name, "Coyote")

    def test_append_npcs_without_stats(self):
        esm = FakeEsm({0x000E77E1: FakeForm("NPC_", "Ringo")})
        cell = FakeCell([FakeRef(0x0010D2A1, 0x000E77E1)])
        game_cell = game_data.GameCell()
        self.assertEqual(npc_objects.append_npcs(game_cell, esm, cell), 1)

    def test_refs_override_keeps_disabled_actor_out(self):
        # The world converter passes the state-filtered list.  A logical actor
        # still in cell.actors must not become a runtime NPC when it was
        # filtered out of that list.
        esm = FakeEsm({0x000E77E1: FakeForm("NPC_", "Ringo")})
        enabled = FakeRef(0x0010D2A1, 0x000E77E1)
        hidden = FakeRef(0x0010D2A2, 0x000E77E1)
        cell = FakeCell([enabled, hidden])
        game_cell = game_data.GameCell()
        added = npc_objects.append_npcs(game_cell, esm, cell, refs=[enabled])
        self.assertEqual(added, 1)
        self.assertEqual([npc.form_id for npc in game_cell.npcs],
                         [0x0010D2A1])

    def test_roundtrip_through_g5m(self):
        import tempfile
        esm = FakeEsm({0x000E77E1: FakeForm("NPC_", "Ringo")})
        cell = FakeCell([FakeRef(0x0010D2A1, 0x000E77E1, 1.0, 2.0, 3.0, 0.25)])
        game_cell = game_data.GameCell(form_id=0x000DAEBB)
        npc_objects.append_npcs(game_cell, esm, cell)
        scene = game_data.GameScene(form_id=0x000DA726)
        scene.cells = [game_cell]
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "cell.game")
            game_data.write_g5m(path, [scene])
            loaded = game_data.read_g5m(path)
        npc = loaded[0].cells[0].npcs[0]
        self.assertEqual(npc.form_id, 0x0010D2A1)
        self.assertEqual(npc.name, "Ringo")
        self.assertEqual(npc.pos, (1.0, 2.0, 3.0))


if __name__ == "__main__":
    unittest.main()
