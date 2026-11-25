#!/usr/bin/env python3
"""Unit tests for the batch character build and the ``characters.idx`` index.

    python tools/assets/test_character_batch.py
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import c3m
import character
import character_index


class FakeForm:
    """The slice of ``esm.FormInfo`` the character builder reads."""

    def __init__(self, signature: str, model: str = "", items=(),
                 nifz=(), is_actor: bool = False, biped: int = 0,
                 entries=(), hair_id: int = 0, eyes_id: int = 0,
                 hair_color_id: int = 0, female: bool = False,
                 head_parts=()):
        self.signature = signature
        self.model = model
        self.items = list(items)
        self.nifz = list(nifz)
        self.is_actor = is_actor
        self.biped = biped
        self.entries = list(entries)
        self.hair_id = hair_id
        self.eyes_id = eyes_id
        self.hair_color_id = hair_color_id
        self.female = female
        self.head_parts = list(head_parts)


class FakeEsm:
    def __init__(self, forms: dict[int, FakeForm]):
        self.forms = forms

    def form(self, form_id: int):
        return self.forms.get(form_id)


class FakeRef:
    def __init__(self, base_id: int):
        self.base_id = base_id


class FakeCell:
    def __init__(self, actors=()):
        self.actors = list(actors)


class FakeNpc:
    def __init__(self, base_form_id: int):
        self.base_form_id = base_form_id


class FakeGameCell:
    def __init__(self, npcs=()):
        self.npcs = list(npcs)


def make_character(triangles: int = 2) -> c3m.Character:
    ch = c3m.Character()
    ch.bones.append(c3m.Bone("Scene Root", -1, [1, 0, 0, 0,
                                                0, 1, 0, 0,
                                                0, 0, 1, 0]))
    mesh = c3m.Mesh("body", "textures/armor/test.dds")
    for i in range(triangles + 2):
        mesh.vertices.append(((float(i), 0.0, float(i * 2)),
                              (0.0, 0.0), (0.0, 0.0, 1.0),
                              (0, c3m.UNUSED_BONE, c3m.UNUSED_BONE,
                               c3m.UNUSED_BONE),
                              (255, 0, 0, 0)))
    for i in range(triangles):
        mesh.indices.extend((i, i + 1, i + 2))
    ch.meshes.append(mesh)
    return ch


class BodyModelTests(unittest.TestCase):
    def test_human_body_is_the_worn_outfit(self):
        outfit = FakeForm("ARMO", "Armor\\Republican\\Outfit.NIF", biped=0x004)
        npc = FakeForm("NPC_", "Characters\\_Male\\Skeleton.NIF",
                       items=[(0x100, 1)], is_actor=True)
        esm = FakeEsm({0x100: outfit})
        self.assertEqual(character.body_model(esm, npc),
                         ("Armor\\Republican\\Outfit.NIF",
                          "Characters\\_Male\\Skeleton.NIF"))

    def test_headgear_does_not_win_over_the_outfit(self):
        # Easy Pete's real inventory: CowboyHat02 (biped 0x602) comes first,
        # OutfitRepublican02 (biped 0x004) second.
        hat = FakeForm("ARMO", "Armor\\Hat.NIF", biped=0x602)
        outfit = FakeForm("ARMO", "Armor\\Outfit.NIF", biped=0x004)
        npc = FakeForm("NPC_", "Skeleton.NIF",
                       items=[(0x100, 1), (0x101, 1)], is_actor=True)
        esm = FakeEsm({0x100: hat, 0x101: outfit})
        self.assertEqual(character.body_model(esm, npc)[0], "Armor\\Outfit.NIF")

    def test_human_without_an_outfit_has_no_body(self):
        npc = FakeForm("NPC_", "Skeleton.NIF", is_actor=True)
        self.assertEqual(character.body_model(FakeEsm({}), npc),
                         (None, "Skeleton.NIF"))

    def test_creature_body_is_nifz_relative_to_the_skeleton(self):
        crea = FakeForm("CREA", "Creatures\\Dog\\Skeleton.nif",
                        nifz=["Coyote.NIF"], is_actor=True)
        self.assertEqual(character.body_model(FakeEsm({}), crea),
                         ("Creatures\\Dog\\Coyote.NIF",
                          "Creatures\\Dog\\Skeleton.nif"))

    def test_creature_without_nifz_has_no_body(self):
        crea = FakeForm("CREA", "Creatures\\Dog\\Skeleton.nif", is_actor=True)
        self.assertEqual(character.body_model(FakeEsm({}), crea)[0], None)

    def test_creature_without_a_directory_uses_the_bare_name(self):
        crea = FakeForm("CREA", "Skeleton.nif", nifz=["Dog.NIF"],
                        is_actor=True)
        self.assertEqual(character.body_model(FakeEsm({}), crea)[0], "Dog.NIF")

    def test_a_levelled_outfit_list_is_resolved(self):
        # A Goodsprings settler carries CondOutfitRepublican02, an LVLI whose
        # entries are the real ARMO.
        outfit = FakeForm("ARMO", "Armor\\Republican\\Outfit.NIF", biped=0x004)
        cond = FakeForm("LVLI", entries=[(1, 0x200, 1)])
        npc = FakeForm("NPC_", "Skeleton.NIF", items=[(0x100, 1)],
                       is_actor=True)
        esm = FakeEsm({0x100: cond, 0x200: outfit})
        self.assertEqual(character.body_model(esm, npc)[0],
                         "Armor\\Republican\\Outfit.NIF")

    def test_a_nested_levelled_list_is_resolved(self):
        outfit = FakeForm("ARMO", "Armor\\Outfit.NIF", biped=0x004)
        inner = FakeForm("LVLI", entries=[(1, 0x300, 1)])
        outer = FakeForm("LVLI", entries=[(1, 0x200, 1)])
        npc = FakeForm("NPC_", "Skeleton.NIF", items=[(0x100, 1)],
                       is_actor=True)
        esm = FakeEsm({0x100: outer, 0x200: inner, 0x300: outfit})
        self.assertEqual(character.body_model(esm, npc)[0], "Armor\\Outfit.NIF")

    def test_a_levelled_list_cycle_terminates(self):
        loop = FakeForm("LVLI", entries=[(1, 0x100, 1)])
        npc = FakeForm("NPC_", "Skeleton.NIF", items=[(0x100, 1)],
                       is_actor=True)
        self.assertEqual(character.body_model(FakeEsm({0x100: loop}), npc)[0],
                         None)

    def test_none_form(self):
        self.assertEqual(character.body_model(FakeEsm({}), None), (None, None))


class CollectActorIdsTests(unittest.TestCase):
    def setUp(self):
        self.npc = FakeForm("NPC_", "Skeleton.NIF", is_actor=True)
        self.crea = FakeForm("CREA", "Skeleton.nif", is_actor=True)
        self.item = FakeForm("MISC", "Junk.NIF")
        self.esm = FakeEsm({0x10: self.npc, 0x11: self.crea, 0x12: self.item})

    def test_reads_the_converter_cell_shape(self):
        cells = [FakeCell([FakeRef(0x10), FakeRef(0x11)])]
        self.assertEqual(character.collect_actor_ids(self.esm, cells),
                         [0x10, 0x11])

    def test_reads_the_runtime_cell_shape(self):
        cells = [FakeGameCell([FakeNpc(0x10), FakeNpc(0x11)])]
        self.assertEqual(character.collect_actor_ids(self.esm, cells),
                         [0x10, 0x11])

    def test_drops_non_actors_and_unknown_forms(self):
        cells = [FakeCell([FakeRef(0x12), FakeRef(0x99), FakeRef(0x10)])]
        self.assertEqual(character.collect_actor_ids(self.esm, cells), [0x10])

    def test_deduplicates_across_cells(self):
        cells = [FakeCell([FakeRef(0x10)]), FakeCell([FakeRef(0x10)])]
        self.assertEqual(character.collect_actor_ids(self.esm, cells), [0x10])

    def test_empty(self):
        self.assertEqual(character.collect_actor_ids(self.esm, []), [])


class IndexTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.path = os.path.join(self.dir, "characters.idx")

    def tearDown(self):
        for name in os.listdir(self.dir):
            os.remove(os.path.join(self.dir, name))
        os.rmdir(self.dir)

    def test_round_trip(self):
        rows = [(0x000E4A6C, "republican_02"), (0x00104C1A, "coyote")]
        character_index.write(self.path, rows)
        self.assertEqual(character_index.read(self.path), rows)

    def test_header(self):
        character_index.write(self.path, [(0x10, "a")])
        with open(self.path, "rb") as f:
            data = f.read()
        magic, version, count = struct.unpack_from("<4sHH", data, 0)
        self.assertEqual(magic, b"CHR1")
        self.assertEqual(version, 1)
        self.assertEqual(count, 1)
        self.assertEqual(len(data), 8 + 36)

    def test_zero_form_ids_and_empty_keys_are_dropped(self):
        character_index.write(self.path, [(0, "a"), (0x10, ""), (0x11, "b")])
        self.assertEqual(character_index.read(self.path), [(0x11, "b")])

    def test_long_keys_are_truncated_to_31_bytes(self):
        key = "x" * 60
        character_index.write(self.path, [(0x10, key)])
        self.assertEqual(character_index.read(self.path), [(0x10, "x" * 31)])

    def test_bad_magic_is_rejected(self):
        with open(self.path, "wb") as f:
            f.write(b"XXXX" + struct.pack("<HH", 1, 0))
        with self.assertRaises(ValueError):
            character_index.read(self.path)

    def test_bad_version_is_rejected(self):
        with open(self.path, "wb") as f:
            f.write(b"CHR1" + struct.pack("<HH", 2, 0))
        with self.assertRaises(ValueError):
            character_index.read(self.path)

    def test_truncated_file_is_rejected(self):
        with open(self.path, "wb") as f:
            f.write(b"CHR1")
        with self.assertRaises(ValueError):
            character_index.read(self.path)

    def test_truncated_entry_table_is_rejected(self):
        with open(self.path, "wb") as f:
            f.write(b"CHR1" + struct.pack("<HH", 1, 2))
            f.write(struct.pack("<I", 0x10) + b"a".ljust(32, b"\0"))
        with self.assertRaises(ValueError):
            character_index.read(self.path)


class FakeGame:
    """``GameFiles`` stand-in: serves one NIF and no textures."""

    def __init__(self, models: dict[str, bytes]):
        self.models = models
        self.reads: list[str] = []

    def read_model(self, modl: str):
        self.reads.append(modl)
        if modl not in self.models:
            raise FileNotFoundError(modl)
        return self.models[modl], None, modl

    def read_texture_source(self, path: str):
        return None


class BuildAllTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.outfit = FakeForm("ARMO", "Armor\\Outfit.NIF", biped=0x004)
        self.npc = FakeForm("NPC_", "Skeleton.NIF", items=[(0x100, 1)],
                            is_actor=True)
        self.esm = FakeEsm({0x100: self.outfit, 0x10: self.npc, 0x11: self.npc})

    def tearDown(self):
        for root, dirs, files in os.walk(self.dir, topdown=False):
            for name in files:
                os.remove(os.path.join(root, name))
            for name in dirs:
                os.rmdir(os.path.join(root, name))
        os.rmdir(self.dir)

    def test_actors_sharing_an_outfit_share_one_asset(self):
        game = FakeGame({"Armor\\Outfit.NIF": b"nif"})
        built: list[str] = []

        def fake_build(nif_path, skeleton_path=None, **kwargs):
            built.append(nif_path)
            return make_character()

        original = character.build_character
        character.build_character = fake_build
        try:
            stats: dict = {}
            links = character.build_all(self.esm, game, self.dir,
                                        [0x10, 0x11], stats=stats)
        finally:
            character.build_character = original

        key = character.character_key(r"Armor\Outfit.NIF",
                                      character.appearance_key(self.npc))
        self.assertEqual(links, [(0x10, key), (0x11, key)])
        self.assertEqual(len(built), 1)
        self.assertEqual(stats["assets"], 1)
        self.assertEqual(stats["actors"], 2)
        self.assertEqual(stats["triangles"], 2)
        self.assertTrue(os.path.isfile(
            os.path.join(self.dir, "characters", key + ".c3m")))
        self.assertEqual(character_index.read(
            os.path.join(self.dir, "characters.idx")), links)

    def test_a_missing_model_is_reported_and_skipped(self):
        game = FakeGame({})
        stats: dict = {}
        links = character.build_all(self.esm, game, self.dir, [0x10],
                                    stats=stats)
        self.assertEqual(links, [])
        self.assertEqual(stats["assets"], 0)
        self.assertTrue(any("Outfit.NIF" in e for e in stats["errors"]))

    def test_oversized_preserve_asset_is_an_error_not_a_fallback(self):
        game = FakeGame({"Armor\\Outfit.NIF": b"nif"})
        oversized = c3m.Character()
        oversized.bones.append(c3m.Bone(
            "Scene Root", -1, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0]))
        mesh = c3m.Mesh("body", "textures/armor/test.dds")
        for index in range(c3m.RUNTIME_MAX_VERTICES + 1):
            mesh.vertices.append(((float(index), 0.0, 0.0), (0.0, 0.0),
                                  (0.0, 0.0, 1.0),
                                  (0, c3m.UNUSED_BONE, c3m.UNUSED_BONE,
                                   c3m.UNUSED_BONE), (255, 0, 0, 0)))
        mesh.indices = [0, 1, 2]
        oversized.meshes.append(mesh)

        original = character.build_character
        character.build_character = lambda *args, **kwargs: oversized
        try:
            stats: dict = {}
            links = character.build_all(
                self.esm, game, self.dir, [0x10], stats=stats,
                mode=character.BUILD_MODE_PRESERVE)
        finally:
            character.build_character = original
        self.assertEqual(links, [])
        self.assertEqual(stats["assets"], 0)
        self.assertEqual(stats["mode"], character.BUILD_MODE_PRESERVE)
        self.assertTrue(any("vertex_count" in error
                            for error in stats["errors"]))
        self.assertTrue(stats["review"])
        key = character.character_key(r"Armor\Outfit.NIF",
                                      character.appearance_key(self.npc))
        self.assertFalse(os.path.isfile(
            os.path.join(self.dir, "characters", key + ".c3m")))

    def test_a_broken_nif_is_reported_and_skipped(self):
        game = FakeGame({"Armor\\Outfit.NIF": b"nif"})

        def fake_build(nif_path, skeleton_path=None, **kwargs):
            raise c3m.C3mError("no skeleton")

        original = character.build_character
        character.build_character = fake_build
        try:
            stats: dict = {}
            links = character.build_all(self.esm, game, self.dir, [0x10],
                                        stats=stats)
        finally:
            character.build_character = original
        self.assertEqual(links, [])
        self.assertTrue(any("no skeleton" in e for e in stats["errors"]))

    def test_no_actors_writes_nothing(self):
        game = FakeGame({})
        self.assertEqual(character.build_all(self.esm, game, self.dir, []), [])
        self.assertFalse(os.path.exists(
            os.path.join(self.dir, "characters.idx")))

    def test_a_missing_texture_leaves_the_mesh_untextured(self):
        game = FakeGame({"Armor\\Outfit.NIF": b"nif"})

        def fake_build(nif_path, skeleton_path=None, **kwargs):
            return make_character()

        original = character.build_character
        character.build_character = fake_build
        try:
            character.build_all(self.esm, game, self.dir, [0x10])
        finally:
            character.build_character = original
        key = character.character_key(r"Armor\Outfit.NIF",
                                      character.appearance_key(self.npc))
        loaded = c3m.read_c3m(
            os.path.join(self.dir, "characters", key + ".c3m"))
        self.assertEqual(loaded.meshes[0].texture,
                         "textures/armor/test.dds")


if __name__ == "__main__":
    unittest.main(verbosity=2)
