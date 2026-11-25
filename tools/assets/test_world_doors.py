#!/usr/bin/env python3
"""Door-graph and reference-index tests for the world converter.

These fixtures are hand-built cells/references, not game data.  They cover the
shapes the vanilla master actually produces and the shapes it does not (yet):
a persistent door filed in the pseudo-cell, an interior→interior chain, a
cycle, a shared destination, a boundary exit, an unresolved target, and the
same grid in two worldspaces.
"""

import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import convert_world
import esm as esm_mod
import game_data

WORLD = 0x000DA726
OTHER_WORLD = 0x000E0000
PERSISTENT_CELL = 0x000846EA


class Cell:
    def __init__(self, form_id, gx=None, gy=None, interior=False,
                 world=WORLD, edid=""):
        self.form_id = form_id
        self.grid_x = gx
        self.grid_y = gy
        self.is_interior = interior
        self.world_id = None if interior else world
        self.edid = edid
        self.actors = []

    @property
    def has_grid(self):
        return self.grid_x is not None and self.grid_y is not None


class Form:
    def __init__(self, signature="STAT", model="x.nif", edid="", actor=False):
        self.signature = signature
        self.model = model
        self.edid = edid
        self._actor = actor

    @property
    def is_actor(self):
        return self._actor


class Teleport:
    def __init__(self, dest_id, x=0.0, y=0.0, z=0.0, rz=0.0):
        self.dest_id = dest_id
        self.x, self.y, self.z, self.rz = x, y, z, rz


class Ref:
    def __init__(self, form_id, base_id, cell_id, x=0.0, y=0.0, z=0.0,
                 flags=0, teleport=None):
        self.form_id = form_id
        self.base_id = base_id
        self.cell_id = cell_id
        self.x, self.y, self.z = x, y, z
        self.rz = 0.0
        self.flags = flags
        self.teleport = teleport


class FakeEsm:
    def __init__(self):
        self.refs_by_id = {}
        self.cells_by_id = {}
        self.forms = {}

    def add_cell(self, cell):
        self.cells_by_id[cell.form_id] = cell
        return cell

    def add_form(self, form_id, signature, model="x.nif", edid="", actor=False):
        self.forms[form_id] = Form(signature, model, edid, actor)
        return form_id

    def add_ref(self, ref):
        self.refs_by_id[ref.form_id] = ref
        return ref

    def form(self, form_id):
        return self.forms.get(form_id)

    def ref(self, form_id):
        return self.refs_by_id.get(form_id)

    def cell_of_ref(self, ref):
        if ref is None:
            return None
        return self.cells_by_id.get(ref.cell_id)

    def cell_by_formid(self, form_id):
        return self.cells_by_id.get(form_id)

    def refs(self, cell):
        cell_id = cell.form_id if isinstance(cell, Cell) else cell
        return [r for r in self.refs_by_id.values() if r.cell_id == cell_id]

    def exterior_cell_at(self, world_id, gx, gy):
        for cell in self.cells_by_id.values():
            if (not cell.is_interior and cell.has_grid
                    and cell.world_id == world_id
                    and (cell.grid_x, cell.grid_y) == (gx, gy)):
                return cell
        return None

    def grid_cell_of_ref(self, ref):
        cell = self.cell_of_ref(ref)
        if cell is None or cell.is_interior:
            return cell
        return self.exterior_cell_at(cell.world_id,
                                     int(ref.x // esm_mod.CELL_SIZE),
                                     int(ref.y // esm_mod.CELL_SIZE))


def grid_centre(gx, gy):
    size = esm_mod.CELL_SIZE
    return (gx + 0.5) * size, (gy + 0.5) * size


class ReferenceIndexTests(unittest.TestCase):
    def build(self):
        esm = FakeEsm()
        pseudo = esm.add_cell(Cell(PERSISTENT_CELL, 0, 0))
        outside = esm.add_cell(Cell(0xA0, -40, -40))
        a = esm.add_cell(Cell(0xA1, -16, 0, edid="CellA"))
        esm.add_cell(Cell(0xA2, -15, 0, edid="CellB"))
        door_base = esm.add_form(0xD1, "DOOR")
        form = esm.add_form(0x100, "STAT", "rock.nif")
        x, y = grid_centre(-16, 0)
        door = esm.add_ref(Ref(1, door_base, pseudo.form_id, x, y))
        rock = esm.add_ref(Ref(2, form, a.form_id, x + 10, y))
        far = esm.add_ref(Ref(3, form, outside.form_id, *grid_centre(-40, -40)))
        return esm, a, pseudo, door, rock, far

    def test_persistent_door_is_rehomed_to_its_grid(self):
        esm, a, pseudo, door, rock, far = self.build()
        refs, stats = convert_world.build_cell_refs(esm, [a])
        self.assertEqual([r.form_id for r in refs[a.form_id]], [1, 2])
        self.assertIn(door, refs[a.form_id])
        self.assertEqual(stats["reassigned"], 1)

    def test_reference_is_never_duplicated(self):
        esm, a, pseudo, door, rock, far = self.build()
        refs, stats = convert_world.build_cell_refs(esm, [a])
        ids = [r.form_id for group in refs.values() for r in group]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertNotIn(3, ids)  # positioned outside the region

    def test_interior_owner_refs_are_not_rehomed_into_the_exterior(self):
        esm = FakeEsm()
        region = esm.add_cell(Cell(0xA1, -16, 0))
        interior = esm.add_cell(Cell(0xB1, interior=True))
        form = esm.add_form(0x100, "STAT")
        # Same XY as the exterior cell, but owned by an interior cell: it must
        # stay inside the interior and never leak into the world stream.
        inside = esm.add_ref(Ref(5, form, interior.form_id,
                                 *grid_centre(-16, 0)))
        refs, _stats = convert_world.build_cell_refs(esm, [region])
        self.assertNotIn(inside, refs[region.form_id])

    def test_owner_inside_region_but_position_outside_is_kept(self):
        esm = FakeEsm()
        a = esm.add_cell(Cell(0xA1, -16, 0))
        form = esm.add_form(0x100, "STAT")
        ref = esm.add_ref(Ref(4, form, a.form_id, *grid_centre(-40, -40)))
        refs, stats = convert_world.build_cell_refs(esm, [a])
        self.assertEqual([r.form_id for r in refs[a.form_id]], [4])
        self.assertEqual(stats["kept_owner"], 1)


class DoorGraphTests(unittest.TestCase):
    def build_chain(self):
        esm = FakeEsm()
        pseudo = esm.add_cell(Cell(PERSISTENT_CELL, 0, 0))
        region_a = esm.add_cell(Cell(0xA1, -16, 0))
        region_b = esm.add_cell(Cell(0xA2, -15, 0))
        int1 = esm.add_cell(Cell(0xB1, interior=True, edid="Int1"))
        int2 = esm.add_cell(Cell(0xB2, interior=True, edid="Int2"))
        esm.add_cell(Cell(0xC1, -40, -40))

        door_base = esm.add_form(0xD1, "DOOR")
        ax, ay = grid_centre(-16, 0)
        bx, by = grid_centre(-15, 0)
        ox, oy = grid_centre(-40, -40)

        # A → Int1 (door filed in the persistent pseudo-cell)
        d1 = esm.add_ref(Ref(1, door_base, pseudo.form_id, ax, ay,
                             teleport=Teleport(2, ax, ay)))
        # Int1 landing reference
        esm.add_ref(Ref(2, door_base, int1.form_id, ax, ay))
        # Int1 → Int2 (chain) and Int1 → Int1 (same-cell loop)
        esm.add_ref(Ref(3, door_base, int1.form_id, ax, ay + 10,
                        teleport=Teleport(4, ax, ay)))
        esm.add_ref(Ref(4, door_base, int2.form_id, 10.0, 20.0))
        esm.add_ref(Ref(5, door_base, int1.form_id, ax, ay - 10,
                        teleport=Teleport(6, ax, ay - 20)))
        esm.add_ref(Ref(6, door_base, int1.form_id, ax, ay - 20))
        # Int2 → Int1 (cycle) and Int2 → exterior outside the region
        esm.add_ref(Ref(7, door_base, int2.form_id, 10.0, 20.0,
                        teleport=Teleport(3, ax, ay)))
        esm.add_ref(Ref(8, door_base, int2.form_id, 11.0, 20.0,
                        teleport=Teleport(11, ox, oy)))
        esm.add_ref(Ref(11, door_base, pseudo.form_id, ox, oy))
        # Region B shares the destination Int2
        esm.add_ref(Ref(9, door_base, region_b.form_id, bx, by,
                        teleport=Teleport(4, bx, by)))
        # Broken link: destination REFR missing
        esm.add_ref(Ref(10, door_base, region_a.form_id, ax + 30, ay,
                        teleport=Teleport(404, ax, ay)))
        # Same grid in another worldspace must not be picked up
        esm.add_cell(Cell(0xE1, -16, 0, world=OTHER_WORLD))
        return esm, [region_a, region_b], {
            "int1": int1, "int2": int2, "pseudo": pseudo}

    def test_chain_cycle_shared_and_boundary(self):
        esm, cells, ids = self.build_chain()
        refs, _stats = convert_world.build_cell_refs(esm, cells)
        graph = {}
        found = convert_world.collect_interiors(
            esm, cells, refs_by_cell=refs, graph=graph)
        self.assertEqual(set(found), {ids["int1"].form_id,
                                      ids["int2"].form_id})
        # Both interiors were reached from outside, then from each other.
        self.assertGreaterEqual(found[ids["int1"].form_id]["doors"], 2)
        self.assertGreaterEqual(found[ids["int2"].form_id]["doors"], 2)
        kinds = {e["dest_kind"] for e in graph["edges"]}
        self.assertIn("interior", kinds)
        self.assertIn("exterior", kinds)
        self.assertIn("same_cell", kinds)
        # Exactly one interior->exterior edge leaves the region.
        self.assertEqual(len(graph["boundary"]), 1)
        self.assertEqual(graph["boundary"][0]["source_cell"],
                         convert_world._hex(ids["int2"].form_id))
        self.assertEqual(len(graph["unresolved"]), 1)
        self.assertEqual(graph["unresolved"][0]["dest_cell"], None)

    def test_build_cell_refs_picks_only_the_selected_world(self):
        esm, cells, _ids = self.build_chain()
        refs, _stats = convert_world.build_cell_refs(esm, cells)
        positioned = [r for group in refs.values() for r in group]
        other_world_cell = esm.cell_by_formid(0xE1)
        self.assertFalse(any(r.cell_id == other_world_cell.form_id
                             for r in positioned))
        # The persistent door in grid -16,0 belongs to region A, not the
        # other worldspace cell with the same grid.
        self.assertTrue(any(r.form_id == 1 for r in refs[cells[0].form_id]))

    def test_destination_of_persistent_ref_resolves_to_real_grid_cell(self):
        esm, cells, ids = self.build_chain()
        door = esm.ref(8)
        kind, dest = game_data.door_destination(esm, door)
        self.assertEqual(kind, game_data.DOOR_EXTERIOR)
        self.assertNotEqual(dest, PERSISTENT_CELL)
        outside = esm.cell_by_formid(dest)
        self.assertEqual((outside.grid_x, outside.grid_y), (-40, -40))

    def test_interiors_report_lists_edges_and_status(self):
        esm, cells, ids = self.build_chain()
        refs, _stats = convert_world.build_cell_refs(esm, cells)
        graph = {}
        found = convert_world.collect_interiors(
            esm, cells, refs_by_cell=refs, graph=graph)
        report = convert_world.interiors_report(esm, found, graph, [])
        self.assertEqual(len(report), 2)
        int2 = next(r for r in report
                    if r["form_id"] == convert_world._hex(ids["int2"].form_id))
        self.assertEqual(int2["boundary_exits"][0]["dest_kind"], "exterior")
        self.assertFalse(int2["converted"])


class SignatureTests(unittest.TestCase):
    def args(self, **overrides):
        class Args:
            pass
        args = Args()
        for name, value in {
            "world": "WastelandNV", "region": (-22, -4, -13, 4),
            "spawn": None, "spawn_door": "GSDocMitchellHouse",
            "max_texture": 128, "max_normal": 32, "max_detail": 256,
            "max_refs": 0, "max_cells": 0,
            "max_model_triangles": 0, "max_cell_triangles": 0,
            "signatures": None, "no_land": False, "no_water": False,
            "no_normal_maps": True, "no_textures": False,
            "bake_terrain": True, "terrain_bake_size": 128,
            "terrain_tiling": 2.0, "terrain_texture_size": 128,
        }.items():
            setattr(args, name, value)
        for name, value in overrides.items():
            setattr(args, name, value)
        return args

    def signature(self, **overrides):
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(b"esm")
            path = f.name
        try:
            return convert_world.conversion_signature(
                path, self.args(**overrides))
        finally:
            os.unlink(path)

    def test_every_output_flag_changes_the_signature(self):
        base = self.signature()
        for flag, value in (("no_doors", True), ("no_collision", True),
                            ("no_dynamic", True), ("no_npcs", True),
                            ("no_items", True), ("dynamic_visuals", True),
                            ("no_interiors", True), ("no_cell_lod", True),
                            ("no_cell_far", True), ("no_lod", True)):
            self.assertNotEqual(base, self.signature(**{flag: value}), flag)

    def test_region_and_spawn_change_the_signature(self):
        base = self.signature()
        self.assertNotEqual(base, self.signature(region=(-20, -2, -15, 2)))
        self.assertNotEqual(base, self.signature(spawn=(1.0, 2.0, 3.0)))
        self.assertNotEqual(base, self.signature(world="OtherWorld"))


class JournalTests(unittest.TestCase):
    def test_validated_units_are_integrity_checked(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "u.bin")
            with open(path, "wb") as f:
                f.write(b"payload")
            journal = convert_world.Journal(os.path.join(td, "j.json"), "sig")
            journal.validate("cell:0_0", [path])
            self.assertTrue(journal.is_valid("cell:0_0", [path]))
            self.assertEqual(journal.pending(), [])
            with open(path, "ab") as f:
                f.write(b"x")
            self.assertFalse(journal.is_valid("cell:0_0", [path]))
            # ``pending`` reports the journal state; the byte-level check is
            # ``is_valid`` (used by resume) and ``validate_world``.
            self.assertEqual(journal.pending(), [])
            journal.start("cell:0_0")
            self.assertEqual(journal.pending(), ["cell:0_0"])

    def test_signature_mismatch_resets_the_journal(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "j.json")
            first = convert_world.Journal(path, "a")
            first.fail("cell:0_0", "boom")
            second = convert_world.Journal(path, "b")
            self.assertEqual(second.pending(), [])
            self.assertEqual(second.state("cell:0_0"), "planned")

    def test_skipped_unit_is_not_pending(self):
        with tempfile.TemporaryDirectory() as td:
            journal = convert_world.Journal(
                os.path.join(td, "j.json"), "sig")
            journal.skip("cell:0_0:far", "no geometry survived")
            self.assertEqual(journal.pending(), [])
            self.assertTrue(journal.done("cell:0_0:far", []))

    def test_save_json_is_atomic(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.json")
            convert_world.save_json(path, {"a": 1})
            convert_world.save_json(path, {"a": 2})
            self.assertFalse(os.path.exists(path + ".tmp"))
            with open(path, encoding="utf-8") as f:
                self.assertEqual(json.load(f), {"a": 2})


if __name__ == "__main__":
    unittest.main()
