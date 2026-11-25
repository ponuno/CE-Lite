#!/usr/bin/env python3
"""Unit tests for the minimal ESM reader (no game files required).

Run with:
    python tools/assets/test_esm.py
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest
import zlib

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import esm


def sub(stype: bytes, payload: bytes) -> bytes:
    return stype + struct.pack("<H", len(payload)) + payload


def rec(signature: bytes, form_id: int, payload: bytes,
        flags: int = 0, compressed: bool = False) -> bytes:
    if compressed:
        payload = struct.pack("<I", len(payload)) + zlib.compress(payload)
        flags |= esm.FLAG_COMPRESSED
    return (signature + struct.pack("<IIIIHH", len(payload), flags, form_id,
                                    0, 0, 0) + payload)


def grp(label: int, gtype: int, payload: bytes) -> bytes:
    size = 24 + len(payload)
    return (b"GRUP" + struct.pack("<IIiHHHH", size, label, gtype, 0, 0, 0, 0)
            + payload)


def build_esm() -> bytes:
    cell_id = 0x0010561A
    stat_id = 0x000F2F64
    stat_id2 = 0x000F2F65
    actor_id = 0x00012345

    tes4 = rec(b"TES4", 0, sub(b"HEDR", b"\x00" * 12) +
               sub(b"CNAM", b"author\\0"))
    cell = rec(b"CELL", cell_id,
               sub(b"EDID", b"TestCell\0") + sub(b"DATA", b"\x01\x00\x00\x00"))
    stat = rec(b"STAT", stat_id,
               sub(b"EDID", b"TestWall\0") +
               sub(b"MODL", b"dungeons\\test\\wall.nif\0"))
    # compressed record + XXXX before a large-ish subrecord
    edid_sub = sub(b"EDID", b"CompressedStat\0")
    stat2_payload = (b"XXXX" + struct.pack("<H", 4) +
                     struct.pack("<I", len(edid_sub) - 6) + edid_sub +
                     sub(b"MODL", b"dungeons\\test\\door.nif\0"))
    stat2 = rec(b"STAT", stat_id2, stat2_payload, compressed=True)
    actor = rec(b"NPC_", actor_id,
                sub(b"EDID", b"TestActor\0") + sub(b"MODL", b"actor.nif\0"))
    ref1 = rec(b"REFR", 0x01000001,
               sub(b"NAME", struct.pack("<I", stat_id)) +
               sub(b"DATA", struct.pack("<6f", 1.0, 2.0, 3.0, 0.1, 0.2, 0.3)) +
               sub(b"XSCL", struct.pack("<f", 1.5)))
    ref2 = rec(b"REFR", 0x01000002,
               sub(b"NAME", struct.pack("<I", stat_id2)) +
               sub(b"DATA", struct.pack("<6f", -4.0, 5.0, 6.0, 0.0, 0.0, 1.0)) +
               sub(b"XTEL", struct.pack("<I6fI", 0x01000004,
                                        7.0, 8.0, 9.0,
                                        0.0, 0.0, 1.5707964, 0)))
    ref3 = rec(b"REFR", 0x01000003,
               sub(b"NAME", struct.pack("<I", 0x00BADBAD)) +
               sub(b"DATA", struct.pack("<6f", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)))
    achr = rec(b"ACHR", 0x01000004,
               sub(b"NAME", struct.pack("<I", actor_id)) +
               sub(b"DATA", struct.pack("<6f", 7.0, 8.0, 9.0, 0.0, 0.0, 0.0)))
    # An unknown group must be skipped by its size.
    unknown = grp(0xDEADBEEF, 99, rec(b"XXXX", 0, b"junk"))

    children = grp(
        cell_id, esm.GROUP_CELL_CHILDREN,
        cell + stat + stat2 + actor +
        grp(cell_id, esm.GROUP_CELL_PERSISTENT, ref1 + ref2) +
        grp(cell_id, esm.GROUP_CELL_TEMPORARY, ref3) +
        grp(cell_id, esm.GROUP_CELL_PERSISTENT, achr) + unknown)
    block = grp(0x00000100, esm.GROUP_INTERIOR_BLOCK,
                grp(0x00000200, esm.GROUP_INTERIOR_SUBBLOCK, children))
    return tes4 + block


def build_exterior_esm() -> bytes:
    world_id = 0x000DA726
    cell_id = 0x000DAEBB
    dry_cell_id = 0x000DAEBC
    stat_id = 0x000F2F64
    ltex_id = 0x00038A28
    txst_id = 0x00038A27
    water_id = 0x00038A29
    tes4 = rec(b"TES4", 0, sub(b"HEDR", b"\x00" * 12))
    world = rec(b"WRLD", world_id, sub(b"EDID", b"WastelandNV\0"))
    cell = rec(b"CELL", cell_id,
               sub(b"EDID", b"Goodsprings\0") +
               sub(b"DATA", b"\x02") +
               sub(b"XCLC", struct.pack("<iiI", -18, 0, 0)) +
               sub(b"XCLW", struct.pack("<f", 3000.0)) +
               sub(b"XCWT", struct.pack("<I", water_id)))
    dry_cell = rec(b"CELL", dry_cell_id,
                   sub(b"EDID", b"DryCell\0") +
                   sub(b"DATA", b"\x02") +
                   sub(b"XCLC", struct.pack("<iiI", -17, 0, 0)) +
                   sub(b"XCLW", struct.pack("<f", esm.WATER_NONE)))
    stat = rec(b"STAT", stat_id,
               sub(b"EDID", b"TestRock\0") +
               sub(b"MODL", b"landscape\\rocks\\rock.nif\0"))
    ref = rec(b"REFR", 0x01000001,
              sub(b"NAME", struct.pack("<I", stat_id)) +
              sub(b"DATA", struct.pack("<6f", -71680.0, 2048.0, 9000.0,
                                       0.0, 0.0, 0.0)))
    ltex = rec(b"LTEX", ltex_id,
               sub(b"EDID", b"TestLandTexture\0") +
               sub(b"TNAM", struct.pack("<I", txst_id)))
    txst = rec(b"TXST", txst_id,
               sub(b"EDID", b"TestTextureSet\0") +
               sub(b"TX00", b"Landscape\\TestGround.dds\0"))
    water_dnam = bytearray(196)
    water_dnam[40:52] = bytes((52, 75, 66, 0, 22, 41, 34, 0, 21, 32, 23, 0))
    water = rec(b"WATR", water_id,
                sub(b"EDID", b"NVCleanWater\0") +
                sub(b"NNAM",
                    b"Data\\Textures\\Water\\WastelandWaterPotomac.dds\0") +
                sub(b"ANAM", b"\x32") +
                sub(b"DNAM", bytes(water_dnam)))
    vhgt = (struct.pack("<f", 1000.0) + bytes([1]) * (33 * 33) + b"\0\0\0")
    vclr = bytes((128, 96, 64)) * (33 * 33)
    # ATXT header (texture, quadrant, unused, layer) + VTXT entries of
    # (position in the 17x17 quadrant grid, 2 unused bytes, opacity float).
    alpha_header = struct.pack("<IBBh", ltex_id, 0, 0, 0)
    alpha_points = (struct.pack("<Hxxf", 1 + 2 * 17, 0.5) +
                    struct.pack("<Hxxf", 16 + 16 * 17, 1.0))
    land = rec(b"LAND", 0x000DB00E,
               sub(b"DATA", struct.pack("<I", 0)) +
               sub(b"VHGT", vhgt) +
               sub(b"VCLR", vclr) +
               sub(b"BTXT", struct.pack("<I", ltex_id) + b"\0\0\0\0") +
               sub(b"ATXT", alpha_header) +
               sub(b"VTXT", alpha_points))
    world_children = grp(
        world_id, esm.GROUP_WORLD_CHILDREN,
        stat + cell + dry_cell +
        grp(cell_id, esm.GROUP_CELL_TEMPORARY, ref + land))
    return tes4 + world + ltex + txst + water + world_children


def build_features_esm() -> bytes:
    cell_id = 0x00100000
    armo_id, weap_id, scol_id = 0x00100001, 0x00100002, 0x00100003
    tes4 = rec(b"TES4", 0, sub(b"HEDR", b"\x00" * 12))
    cell = rec(b"CELL", cell_id,
               sub(b"EDID", b"FeatureCell\0") +
               sub(b"DATA", b"\x01\x00\x00\x00"))
    armo = rec(b"ARMO", armo_id,
               sub(b"EDID", b"TestArmor\0") +
               sub(b"MODL", b"armor\\worn.nif\0") +
               sub(b"MOD2", b"armor\\ground.nif\0"))
    weap = rec(b"WEAP", weap_id,
               sub(b"EDID", b"TestWeapon\0") +
               sub(b"MODL", b"weapons\\hand.nif\0") +
               sub(b"MOD4", b"weapons\\world.nif\0"))
    part = struct.pack("<7f", 1.0, 2.0, 3.0, 0.1, 0.2, 0.3, 0.5)
    scol = rec(b"SCOL", scol_id,
               sub(b"EDID", b"TestCollection\0") +
               sub(b"MODL", b"scol\\combined.nif\0") +
               sub(b"ONAM", struct.pack("<I", armo_id)) +
               sub(b"DATA", part))
    xprm = struct.pack("<7fI", 10.0, 20.0, 30.0, 1.0, 1.0, 1.0, 0.15, 1)
    ref = rec(b"REFR", 0x01000001,
              sub(b"NAME", struct.pack("<I", scol_id)) +
              sub(b"DATA", struct.pack("<6f", 0.0, 0.0, 0.0, 0.0, 0.0, 0.0)) +
              sub(b"XPRM", xprm))
    deleted = rec(b"REFR", 0x01000002,
                  sub(b"NAME", struct.pack("<I", scol_id)) +
                  sub(b"DATA", struct.pack("<6f", 0.0, 0.0, 0.0,
                                           0.0, 0.0, 0.0)), flags=0x20)
    children = grp(cell_id, esm.GROUP_CELL_CHILDREN,
                   cell + armo + weap + scol +
                   grp(cell_id, esm.GROUP_CELL_TEMPORARY, ref + deleted))
    block = grp(0x00000100, esm.GROUP_INTERIOR_BLOCK,
                grp(0x00000200, esm.GROUP_INTERIOR_SUBBLOCK, children))
    return tes4 + block


class FeatureRecordTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.td.name, "features.esm")
        with open(self.path, "wb") as f:
            f.write(build_features_esm())
        self.esm = esm.EsmFile(self.path)

    def tearDown(self):
        self.td.cleanup()

    def test_armor_and_weapon_world_models(self):
        armo = self.esm.form(0x00100001)
        self.assertEqual(armo.model, "armor\\worn.nif")
        self.assertEqual(armo.world_model, "armor\\ground.nif")
        self.assertEqual(armo.render_model, "armor\\ground.nif")
        weap = self.esm.form(0x00100002)
        self.assertEqual(weap.world_model, "weapons\\world.nif")
        self.assertEqual(weap.render_model, "weapons\\world.nif")

    def test_scol_parts(self):
        scol = self.esm.form(0x00100003)
        self.assertEqual(len(scol.parts), 1)
        base, x, y, z, rx, ry, rz, scale = scol.parts[0]
        self.assertEqual(base, 0x00100001)
        self.assertEqual((x, y, z), (1.0, 2.0, 3.0))
        self.assertAlmostEqual(scale, 0.5)

    def test_xprm_and_deleted_header_flag(self):
        self.esm.refs_by_id  # scan complete
        prim = self.esm.ref(0x01000001)
        self.assertEqual(prim.primitive.kind, 1)
        self.assertEqual((prim.primitive.x, prim.primitive.y,
                          prim.primitive.z), (10.0, 20.0, 30.0))
        gone = self.esm.ref(0x01000002)
        self.assertTrue(gone.deleted)


class ExteriorTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.td.name, "exterior.esm")
        with open(self.path, "wb") as f:
            f.write(build_exterior_esm())
        self.esm = esm.EsmFile(self.path)

    def tearDown(self):
        self.td.cleanup()

    def test_world_and_grid(self):
        self.assertEqual(self.esm.world_by_edid("WastelandNV"), 0x000DA726)
        self.assertEqual(self.esm.find_world("0x000DA726"), 0x000DA726)
        self.assertEqual(self.esm.worlds[0x000DA726], "WastelandNV")
        cell = self.esm.cell_by_edid("Goodsprings")
        self.assertIsNotNone(cell)
        self.assertFalse(cell.is_interior)
        self.assertEqual((cell.grid_x, cell.grid_y), (-18, 0))
        self.assertEqual(cell.world_id, 0x000DA726)
        self.assertEqual(len(self.esm.refs(cell)), 1)

    def test_land_heights_and_texture(self):
        cell = self.esm.cell_by_edid("Goodsprings")
        land = self.esm.land(cell)
        self.assertIsNotNone(land)
        self.assertEqual(len(land.heights), 33 * 33)
        # Row deltas are relative to the first vertex of the previous row and
        # both the offset and every delta are in units of 8: row 0 is
        # 8008..8264, row 1 starts at 8016, ..., last row ends at 8520.
        self.assertAlmostEqual(land.heights[0], 8008.0)
        self.assertAlmostEqual(land.heights[32], 8264.0)
        self.assertAlmostEqual(land.heights[33], 8016.0)
        self.assertAlmostEqual(land.heights[-1], 8520.0)
        self.assertEqual(land.base_texture_id, 0x00038A28)
        self.assertEqual(land.texture_set_id, 0x00038A27)
        self.assertEqual(land.texture, "Landscape\\TestGround.dds")
        self.assertEqual(len(land.base_layers), 1)
        base = land.base_layers[0]
        self.assertEqual((base.quadrant, base.texture_id), (0, 0x00038A28))
        self.assertEqual(base.texture, "Landscape\\TestGround.dds")
        self.assertEqual(len(land.alpha_layers), 1)
        alpha = land.alpha_layers[0]
        self.assertEqual(alpha.quadrant, 0)
        self.assertEqual(alpha.texture, "Landscape\\TestGround.dds")
        self.assertEqual(alpha.points, [(1, 2, 0.5), (16, 16, 1.0)])
        self.assertIsNotNone(land.colors)
        self.assertEqual(land.colors[0], (128, 96, 64))
        self.assertEqual(len(land.colors), 33 * 33)

    def test_decode_vhgt_anchors_each_row_at_previous_first(self):
        # First row: 1,2,3; second row: 10,20,30; the rest zeros.
        # Every delta is scaled by LAND_DELTA_SCALE (8), like the offset.
        deltas = [0] * (33 * 33)
        deltas[0:3] = [1, 2, 3]
        deltas[33:36] = [10, 20, 30]
        payload = struct.pack("<f", 0.0) + bytes(
            (d + 256) % 256 for d in deltas)
        heights = esm.decode_vhgt(payload)
        self.assertEqual(heights[0:4], [8.0, 24.0, 48.0, 48.0])
        # Row 1 starts from row 0's first height (8), not its last (48).
        self.assertEqual(heights[33:36], [88.0, 248.0, 488.0])

    def test_decode_vhgt_scales_deltas(self):
        # The offset and the deltas share the same 8-unit scale.  With the
        # deltas added raw the relief is eight times too shallow and cells do
        # not line up at their shared edges.
        payload = struct.pack("<f", 100.0) + bytes([2]) * (33 * 33)
        heights = esm.decode_vhgt(payload)
        self.assertEqual(heights[0], 100.0 * 8 + 2 * 8)
        self.assertEqual(heights[1] - heights[0], 2 * 8)

    def test_water_type_and_height(self):
        cell = self.esm.cell_by_edid("Goodsprings")
        self.assertAlmostEqual(cell.water_height, 3000.0)
        self.assertEqual(cell.water_type, 0x00038A29)
        water = self.esm.water_type(cell)
        self.assertIsNotNone(water)
        self.assertEqual(water.edid, "NVCleanWater")
        self.assertEqual(water.opacity, 0x32)
        self.assertEqual(
            water.texture,
            "Data\\Textures\\Water\\WastelandWaterPotomac.dds")
        self.assertEqual(water.shallow_color, (52, 75, 66))
        self.assertEqual(water.deep_color, (22, 41, 34))
        self.assertEqual(water.reflection_color, (21, 32, 23))
        self.assertEqual(self.esm.default_water_id, 0x00038A29)

    def test_cell_without_water(self):
        cell = self.esm.cell_by_edid("DryCell")
        self.assertIsNone(cell.water_height)
        self.assertIsNone(self.esm.water_type(cell))

    def test_water_type_falls_back_to_default(self):
        cell = esm.CellInfo(0x1234)
        cell.water_height = 3000.0          # XCWT absent
        water = self.esm.water_type(cell)
        self.assertIsNotNone(water)
        self.assertEqual(water.edid, "NVCleanWater")

    def test_cells_near_and_radius(self):
        cx, cy = -71680.0, 2048.0
        near = self.esm.cells_near(cx, cy, 2048.0, 0x000DA726)
        self.assertEqual([c.form_id for c in near], [0x000DAEBB])
        self.assertEqual([c.form_id for c in
                          self.esm.cells_near(cx, cy, 4096.0, 0x000DA726)],
                         [0x000DAEBB, 0x000DAEBC])
        self.assertEqual(self.esm.cells_near(0.0, 0.0, 100.0, 0x000DA726), [])
        self.assertEqual(len(self.esm.exterior_cells(0x000DA726)), 2)


class EsmTests(unittest.TestCase):
    def setUp(self):
        self.data = build_esm()
        self.td = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.td.name, "test.esm")
        with open(self.path, "wb") as f:
            f.write(self.data)
        self.esm = esm.EsmFile(self.path)

    def tearDown(self):
        self.td.cleanup()

    def test_cell_lookup(self):
        cell = self.esm.cell_by_edid("testcell")
        self.assertIsNotNone(cell)
        self.assertEqual(cell.form_id, 0x0010561A)
        self.assertTrue(cell.is_interior)
        self.assertEqual(cell.edid, "TestCell")
        self.assertIs(self.esm.cell_by_formid(0x0010561A), cell)
        self.assertIs(self.esm.find_cell("0x0010561A"), cell)
        self.assertIs(self.esm.find_cell("TestCell"), cell)

    def test_refs_and_placement(self):
        cell = self.esm.find_cell("TestCell")
        refs = self.esm.refs(cell)
        self.assertEqual(len(refs), 3)
        self.assertEqual(cell.achr_count, 1)
        by_form = {r.form_id: r for r in refs}
        self.assertEqual(by_form[0x01000001].base_id, 0x000F2F64)
        self.assertAlmostEqual(by_form[0x01000001].x, 1.0)
        self.assertAlmostEqual(by_form[0x01000001].ry, 0.2)
        self.assertAlmostEqual(by_form[0x01000001].scale, 1.5)
        self.assertEqual(by_form[0x01000003].base_id, 0x00BADBAD)
        self.assertIs(self.esm.ref(0x01000001), by_form[0x01000001])
        self.assertIs(self.esm.cell_of_ref(by_form[0x01000001]), cell)

    def test_xtel_teleport(self):
        cell = self.esm.find_cell("TestCell")
        ref = {r.form_id: r for r in self.esm.refs(cell)}[0x01000002]
        tel = ref.teleport
        self.assertIsNotNone(tel)
        self.assertEqual(tel.dest_id, 0x01000004)
        self.assertAlmostEqual(tel.x, 7.0)
        self.assertAlmostEqual(tel.y, 8.0)
        self.assertAlmostEqual(tel.z, 9.0)
        self.assertAlmostEqual(tel.rz, 1.5707964, places=5)
        self.assertEqual(tel.flags, 0)
        self.assertIsNone(self.esm.refs(cell)[0].teleport)

    def test_forms_and_models(self):
        self.assertEqual(self.esm.model_path(0x000F2F64),
                         "dungeons\\test\\wall.nif")
        # compressed record
        self.assertEqual(self.esm.model_path(0x000F2F65),
                         "dungeons\\test\\door.nif")
        self.assertEqual(self.esm.model_path(0x0012345), "actor.nif")
        self.assertTrue(self.esm.form(0x0012345).is_actor)
        self.assertIsNone(self.esm.form(0x00BADBAD))
        self.assertIsNone(self.esm.model_path(0x00BADBAD))

    def test_stats(self):
        stats = self.esm.stats()
        self.assertEqual(stats["cells"], 1)
        self.assertEqual(stats["refs"], 3)
        self.assertEqual(stats["refs_without_cell"], 0)

    def test_xxxx_subrecord(self):
        cell = self.esm.find_cell("TestCell")
        self.assertEqual(self.esm.model_path(self.esm.refs(cell)[1].base_id),
                         "dungeons\\test\\door.nif")


def build_actor_esm() -> bytes:
    """Two exterior cells plus the world-persistent pseudo-cell.

    Fallout: New Vegas writes placed actors as ACRE in exterior cells and keeps
    every world-persistent actor in one cell at grid 0,0 whatever its position.
    """
    world_id = 0x000DA726
    cell_id = 0x000DAEBB          # grid -18,0
    other_id = 0x000DAEBC         # grid -17,0
    persistent_id = 0x000846EA    # grid 0,0, holds actors from everywhere
    actor_id = 0x00012345
    tes4 = rec(b"TES4", 0, sub(b"HEDR", b"\x00" * 12))
    world = rec(b"WRLD", world_id, sub(b"EDID", b"WastelandNV\0"))
    actor = rec(b"NPC_", actor_id,
                sub(b"EDID", b"TestActor\0") + sub(b"MODL", b"actor.nif\0"))

    def cell(form_id: int, edid: str, gx: int, gy: int) -> bytes:
        return rec(b"CELL", form_id,
                   sub(b"EDID", edid.encode() + b"\0") +
                   sub(b"DATA", b"\x02") +
                   sub(b"XCLC", struct.pack("<iiI", gx, gy, 0)))

    def acre(form_id: int, x: float, y: float) -> bytes:
        return rec(b"ACRE", form_id,
                   sub(b"NAME", struct.pack("<I", actor_id)) +
                   sub(b"DATA", struct.pack("<6f", x, y, 1000.0,
                                            0.0, 0.0, 0.0)))

    # Inside its own cell.
    here = acre(0x01000001, -71680.0, 2048.0)
    # Filed under the persistent cell but standing in grid -17,0.
    moved = acre(0x01000002, -67584.0, 2048.0)
    # Filed under the persistent cell and standing in grid 0,0: stays put.
    stays = acre(0x01000003, 1024.0, 1024.0)

    world_children = grp(
        world_id, esm.GROUP_WORLD_CHILDREN,
        actor +
        grp(0xFFFF0000, esm.GROUP_EXTERIOR_BLOCK,
            grp(0xFFFD0000, esm.GROUP_EXTERIOR_SUBBLOCK,
                cell(cell_id, "Goodsprings", -18, 0) +
                grp(cell_id, esm.GROUP_CELL_TEMPORARY, here) +
                cell(other_id, "DryCell", -17, 0) +
                grp(other_id, esm.GROUP_CELL_TEMPORARY, b"") +
                cell(persistent_id, "Persistent", 0, 0) +
                grp(persistent_id, esm.GROUP_CELL_TEMPORARY,
                    moved + stays))))
    return tes4 + world + world_children


class ActorRefTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.td.name, "actors.esm")
        with open(self.path, "wb") as f:
            f.write(build_actor_esm())
        self.esm = esm.EsmFile(self.path)

    def tearDown(self):
        self.td.cleanup()

    def test_acre_is_an_actor(self):
        cell = self.esm.cells_by_id[0x000DAEBB]
        self.assertEqual(cell.achr_count, 1)
        self.assertEqual(len(cell.actors), 1)
        self.assertEqual(cell.actors[0].form_id, 0x01000001)
        # An actor is not static geometry.
        self.assertEqual(self.esm.refs(cell), [])

    def test_persistent_actor_moves_to_its_grid(self):
        other = self.esm.cells_by_id[0x000DAEBC]
        self.assertEqual(other.achr_count, 1)
        self.assertEqual(other.actors[0].form_id, 0x01000002)
        persistent = self.esm.cells_by_id[0x000846EA]
        self.assertEqual(persistent.achr_count, 1)
        self.assertEqual(persistent.actors[0].form_id, 0x01000003)

    def test_actor_total_is_preserved(self):
        total = sum(c.achr_count for c in self.esm.cells_by_id.values())
        self.assertEqual(total, 3)


class SubrecordTests(unittest.TestCase):
    def test_plain(self):
        data = sub(b"EDID", b"x\0") + sub(b"DATA", b"\x01")
        self.assertEqual(esm.parse_subrecords(data),
                         [(b"EDID", b"x\0"), (b"DATA", b"\x01")])

    def test_xxxx_marker_is_skipped(self):
        data = (b"XXXX" + struct.pack("<H", 4) + struct.pack("<I", 6) +
                sub(b"MODL", b"a.nif\0"))
        self.assertEqual(esm.parse_subrecords(data), [(b"MODL", b"a.nif\0")])

    def test_truncated_tail(self):
        data = sub(b"EDID", b"x\0") + b"MODL\x10\x00ab"
        out = esm.parse_subrecords(data)
        self.assertEqual(out[0], (b"EDID", b"x\0"))
        self.assertEqual(out[1], (b"MODL", b"ab"))


if __name__ == "__main__":
    unittest.main()
