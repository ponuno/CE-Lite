#!/usr/bin/env python3
"""Unit tests for the C3M character format and the outfit resolver.

    python tools/assets/test_c3m.py
"""

from __future__ import annotations

import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import c3m
import capabilities
import nif
import character


def make_character(triangles: int = 2) -> c3m.Character:
    ch = c3m.Character()
    ch.bones.append(c3m.Bone("Scene Root", -1, [1, 0, 0, 0,
                                                0, 1, 0, 0,
                                                0, 0, 1, 0]))
    ch.bones.append(c3m.Bone("Bip01 Pelvis", 0, [1, 0, 0, 0,
                                                 0, 1, 0, 0,
                                                 0, 0, 1, 70.0]))
    mesh = c3m.Mesh("body", "textures/armor/test.dds")
    for i in range(triangles + 2):
        mesh.vertices.append(((float(i), 0.0, float(i * 2)),
                              (0.0, 0.0), (0.0, 0.0, 1.0),
                              (1, c3m.UNUSED_BONE, c3m.UNUSED_BONE,
                               c3m.UNUSED_BONE),
                              (255, 0, 0, 0)))
    for i in range(triangles):
        mesh.indices.extend((i, i + 1, i + 2))
    ch.meshes.append(mesh)
    return ch


class BoneTests(unittest.TestCase):
    def test_accepts_4x4_and_flattens_to_3x4(self):
        bone = c3m.Bone("x", 0, [[1, 0, 0, 5], [0, 1, 0, 6], [0, 0, 1, 7],
                                 [0, 0, 0, 1]])
        self.assertEqual(len(bone.local), 12)
        self.assertEqual(bone.local[3], 5)
        self.assertEqual(bone.local[11], 7)

    def test_accepts_flat_list(self):
        bone = c3m.Bone("x", 0, list(range(12)))
        self.assertEqual(bone.local, list(range(12)))


class RoundTripTests(unittest.TestCase):
    def test_header_and_bones_survive(self):
        ch = make_character()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.c3m")
            c3m.write_c3m(path, ch)
            back = c3m.read_c3m(path)
        self.assertEqual(len(back.bones), 2)
        self.assertEqual(back.bones[0].name, "Scene Root")
        self.assertEqual(back.bones[0].parent, -1)
        self.assertEqual(back.bones[1].name, "Bip01 Pelvis")
        self.assertEqual(back.bones[1].parent, 0)
        self.assertAlmostEqual(back.bones[1].local[11], 70.0, places=3)

    def test_vertices_survive_quantisation(self):
        ch = make_character()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.c3m")
            c3m.write_c3m(path, ch)
            back = c3m.read_c3m(path)
        self.assertEqual(back.vertex_count, ch.vertex_count)
        self.assertEqual(back.triangle_count, ch.triangle_count)
        for original, restored in zip(ch.meshes[0].vertices,
                                      back.meshes[0].vertices):
            for k in range(3):
                # 8 steps per world unit, so half a step is the worst case.
                self.assertLess(abs(original[0][k] - restored[0][k]), 0.07)
            self.assertEqual(original[3], restored[3])
            self.assertEqual(original[4], restored[4])

    def test_texture_table_is_deduplicated(self):
        ch = make_character()
        ch.meshes.append(c3m.Mesh("hat", "textures/armor/test.dds"))
        ch.meshes[1].vertices = list(ch.meshes[0].vertices)
        ch.meshes[1].indices = list(ch.meshes[0].indices)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.c3m")
            c3m.write_c3m(path, ch)
            back = c3m.read_c3m(path)
        self.assertEqual(back.textures, ["textures/armor/test.dds"])
        self.assertEqual(len(back.meshes), 2)

    def test_bad_magic_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bad.c3m")
            with open(path, "wb") as f:
                f.write(b"XXXX" + b"\0" * 64)
            with self.assertRaises(c3m.C3mError):
                c3m.read_c3m(path)

    def test_truncated_file_is_rejected(self):
        ch = make_character()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.c3m")
            c3m.write_c3m(path, ch)
            with open(path, "rb") as f:
                data = f.read()
            with open(path, "wb") as f:
                f.write(data[:c3m.HEADER.size + 4])
            with self.assertRaises(c3m.C3mError):
                c3m.read_c3m(path)


class ValidationTests(unittest.TestCase):
    def test_well_formed_character_passes(self):
        report = c3m.validate_character(make_character())
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertEqual(report["measured"]["triangles"], 2)

    def test_out_of_range_index_fails(self):
        ch = make_character()
        ch.meshes[0].indices[0] = 99
        report = c3m.validate_character(ch)
        self.assertEqual(report["status"], "failed")
        self.assertIn("indices_in_range", report["errors"][0])

    def test_non_finite_position_fails(self):
        ch = make_character()
        pos, uv, normal, bones, weights = ch.meshes[0].vertices[0]
        ch.meshes[0].vertices[0] = ((float("inf"), pos[1], pos[2]),
                                    uv, normal, bones, weights)
        report = c3m.validate_character(ch)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("finite_positions" in e for e in report["errors"]))

    def test_invalid_bone_fails(self):
        ch = make_character()
        pos, uv, normal, _bones, weights = ch.meshes[0].vertices[0]
        ch.meshes[0].vertices[0] = (
            pos, uv, normal, (99, c3m.UNUSED_BONE, c3m.UNUSED_BONE,
                              c3m.UNUSED_BONE), weights)
        report = c3m.validate_character(ch)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("bone_indices" in e for e in report["errors"]))

    def test_weights_must_sum_to_255(self):
        ch = make_character()
        pos, uv, normal, bones, _weights = ch.meshes[0].vertices[0]
        ch.meshes[0].vertices[0] = (pos, uv, normal, bones, (250, 0, 0, 0))
        report = c3m.validate_character(ch)
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("weights_normalized" in e
                            for e in report["errors"]))

    def test_runtime_limits_are_hard(self):
        report = c3m.validate_character(
            make_character(), limits={"max_vertices": 1})
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("vertex_count" in e for e in report["errors"]))

    def test_written_file_is_read_back_and_validated(self):
        ch = make_character()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.c3m")
            c3m.write_c3m(path, ch)
            report = c3m.validate_c3m_file(path)
        self.assertEqual(report["status"], "passed", report["errors"])
        self.assertGreater(report["bytes"], 0)


class BuildModeTests(unittest.TestCase):
    def _scene(self):
        scene = nif.Scene()
        scene.skeleton = nif.Skeleton()
        scene.skeleton.add("Scene Root", -1, nif.identity(),
                           nif.identity(), 0)
        scene.skeleton.add("Bip01 Pelvis", 0, nif.identity(),
                           nif.identity(), 1)
        mesh = nif.Mesh()
        mesh.name = "Body"
        mesh.texture = "textures/armor/body.dds"
        side = 20
        for y in range(side + 1):
            for x in range(side + 1):
                mesh.vertices.append((float(x), float(y), 0.0))
                mesh.normals.append((0.0, 0.0, 1.0))
                mesh.uvs.append((x / side, y / side))
        stride = side + 1
        for y in range(side):
            for x in range(side):
                a = y * stride + x
                mesh.indices.extend((a, a + 1, a + stride + 1,
                                     a, a + stride + 1, a + stride))
        mesh.skin = nif.SkinData()
        mesh.skin.weights = [[(0, 1.0)] for _ in mesh.vertices]
        mesh.bone_slots = [0, 1]
        scene.meshes = [mesh]
        return scene

    def _build(self, mode, budget=200):
        scene = self._scene()
        original = character._load_nif
        threshold = character.DECIMATE_THRESHOLD
        character._load_nif = lambda _source: type(
            "Parsed", (), {"scene": lambda self: scene})()
        character.DECIMATE_THRESHOLD = 1
        try:
            return character.build_character(
                b"nif", triangle_budget=budget, mode=mode)
        finally:
            character._load_nif = original
            character.DECIMATE_THRESHOLD = threshold

    def test_preserve_mode_does_not_change_geometry(self):
        built = self._build(character.BUILD_MODE_PRESERVE)
        self.assertEqual(built.triangle_count, 800)
        self.assertEqual(c3m.validate_character(built)["status"], "passed")

    def test_experimental_cluster_is_opt_in(self):
        built = self._build(character.BUILD_MODE_EXPERIMENTAL_CLUSTER)
        self.assertLess(built.triangle_count, 800)
        self.assertEqual(c3m.validate_character(built)["status"], "passed")

    def test_unknown_mode_is_rejected(self):
        with self.assertRaises(ValueError):
            character.normalise_mode("magic")


class CapabilityTests(unittest.TestCase):
    def test_capabilities_are_conservative(self):
        value = capabilities.build_capabilities()
        self.assertTrue(value["skinned_inspection"]["supported"])
        self.assertTrue(value["c3m_conversion"]["supported"])
        self.assertFalse(
            value["deformation_preserving_simplification"]["supported"])
        self.assertIn("experimental-cluster",
                      value["c3m_conversion"]["modes"])
        self.assertEqual(
            value["c3m_conversion"]["runtime_limits"]["max_vertices"],
            c3m.RUNTIME_MAX_VERTICES)


class DecimateTests(unittest.TestCase):
    def _grid(self, side: int) -> c3m.Mesh:
        mesh = c3m.Mesh("grid", "")
        for y in range(side + 1):
            for x in range(side + 1):
                mesh.vertices.append(((float(x), float(y), 0.0), (0.0, 0.0),
                                      (0.0, 0.0, 1.0),
                                      (0, c3m.UNUSED_BONE, c3m.UNUSED_BONE,
                                       c3m.UNUSED_BONE),
                                      (255, 0, 0, 0)))
        stride = side + 1
        for y in range(side):
            for x in range(side):
                a = y * stride + x
                mesh.indices.extend((a, a + 1, a + stride + 1,
                                     a, a + stride + 1, a + stride))
        return mesh

    def test_reduces_towards_the_budget(self):
        mesh = self._grid(20)          # 800 triangles
        out = c3m.decimate(mesh, 200)
        self.assertLess(out.triangle_count, mesh.triangle_count)
        self.assertLessEqual(out.triangle_count, 400)

    def test_no_op_when_already_small(self):
        mesh = self._grid(4)
        out = c3m.decimate(mesh, 10_000)
        self.assertIs(out, mesh)

    def test_weights_stay_normalised(self):
        mesh = self._grid(20)
        out = c3m.decimate(mesh, 200)
        for _pos, _uv, _n, _bones, weights in out.vertices:
            self.assertLessEqual(abs(sum(weights) - 255), 4)

    def test_degenerate_triangles_are_dropped(self):
        mesh = self._grid(20)
        out = c3m.decimate(mesh, 100)
        for tri in range(0, len(out.indices), 3):
            a, b, c = out.indices[tri:tri + 3]
            self.assertFalse(a == b or b == c or a == c)

    def test_weights_never_land_on_the_unused_bone(self):
        """A cluster must not hand one bone's weight to another.

        Two vertices in the same cell can carry different bones in the same
        influence slot.  Summing by slot used to leave the second vertex's
        weight on whatever bone the first vertex had there -- including the
        unused slot, whose weight the runtime drops, which drags the vertex
        toward the origin and spikes it out of the mesh.
        """
        mesh = c3m.Mesh("mixed", "")
        # Four vertices in one small cell, each weighted to a different bone
        # in the same slot, plus a shared bone in slot 0.
        layout = [(0, 1), (0, 2), (0, 3), (0, 4)]
        for index, (first, second) in enumerate(layout):
            mesh.vertices.append((
                (float(index) * 0.01, 0.0, 0.0), (0.0, 0.0), (0.0, 0.0, 1.0),
                (first, second, c3m.UNUSED_BONE, c3m.UNUSED_BONE),
                (128, 127, 0, 0)))
        mesh.indices.extend((0, 1, 2, 1, 2, 3))
        out = c3m.decimate(mesh, 1)
        for _pos, _uv, _n, bones, weights in out.vertices:
            for bone, weight in zip(bones, weights):
                if weight > 0:
                    self.assertNotEqual(bone, c3m.UNUSED_BONE)
            self.assertLessEqual(abs(sum(weights) - 255), 4)


class OutfitTests(unittest.TestCase):
    class _Form:
        def __init__(self, signature, model=None, biped=0):
            self.signature = signature
            self.model = model
            self.biped = biped

    class _Esm:
        def __init__(self, forms):
            self.forms = forms

    def test_first_armo_wins_when_neither_claims_the_body(self):
        esm = self._Esm({1: self._Form("ARMO", "a.nif"),
                         2: self._Form("ARMO", "b.nif")})
        npc = type("Npc", (), {"items": [(1, 1), (2, 1)]})()
        self.assertEqual(character.worn_outfit(esm, npc), "a.nif")

    def test_the_upper_body_slot_beats_inventory_order(self):
        # Easy Pete carries CowboyHat02 (biped 0x602) before
        # OutfitRepublican02 (biped 0x004).
        esm = self._Esm({1: self._Form("ARMO", "hat.nif", 0x602),
                         2: self._Form("ARMO", "outfit.nif", 0x004)})
        npc = type("Npc", (), {"items": [(1, 1), (2, 1)]})()
        self.assertEqual(character.worn_outfit(esm, npc), "outfit.nif")

    def test_non_armor_entries_are_skipped(self):
        esm = self._Esm({1: self._Form("ALCH"), 2: self._Form("ARMO", "b.nif")})
        npc = type("Npc", (), {"items": [(1, 1), (2, 1)]})()
        self.assertEqual(character.worn_outfit(esm, npc), "b.nif")

    def test_missing_armor_returns_none(self):
        esm = self._Esm({})
        npc = type("Npc", (), {"items": [(9, 1)]})()
        self.assertIsNone(character.worn_outfit(esm, npc))

    def test_candidates_put_the_body_first(self):
        esm = self._Esm({1: self._Form("ARMO", "hat.nif", 0x600),
                         2: self._Form("ARMO", "outfit.nif", 0x004)})
        npc = type("Npc", (), {"items": [(1, 1), (2, 1)]})()
        self.assertEqual(character.outfit_candidates(esm, npc),
                         ["outfit.nif", "hat.nif"])


class GoreTests(unittest.TestCase):
    def test_gore_meshes_are_recognised_by_name(self):
        self.assertTrue(character.is_gore_mesh("MeatCapBody:0"))
        self.assertTrue(character.is_gore_mesh("neckmeatcap:0"))
        self.assertTrue(character.is_gore_mesh("meathead:0"))
        self.assertTrue(character.is_gore_mesh("meatneck:0"))
        self.assertFalse(character.is_gore_mesh("upperbody:0"))
        self.assertFalse(character.is_gore_mesh(""))

    def test_gore_meshes_are_recognised_by_texture(self):
        # powdergang02.nif carries Object01:0 and Object04:0, gore caps with
        # generic names that sample textures\gore\meatcapgore01.dds.
        self.assertTrue(character.is_gore_mesh(
            "Object04:0", "textures\\gore\\meatcapgore01.dds"))
        self.assertTrue(character.is_gore_mesh("", "textures/gore/x.dds"))
        self.assertFalse(character.is_gore_mesh(
            "upperbody2:0", "textures\\armor\\powdergang\\powdergang01.dds"))
        self.assertFalse(character.is_gore_mesh(
            "pipboyoff:0", "textures\\armor\\powdergang\\powdergang01.dds"))


class KeyTests(unittest.TestCase):
    def test_key_is_filesystem_safe(self):
        self.assertEqual(character.character_key("Armor\\LeatherArmor\\M\\OutfitM.NIF"),
                         "outfitm")
        self.assertEqual(character.character_key(""), "character")


def make_head_scene(bone_names, texture="textures/characters/male/headhuman.dds"):
    """A stand-in for ``headhuman.nif``: one skinned quad on the last bone."""
    scene = nif.Scene()
    scene.skeleton = nif.Skeleton()
    for name in bone_names:
        scene.skeleton.add(name, 0, nif.identity(), nif.identity(), 0)
    mesh = nif.Mesh()
    mesh.name = "HeadMale"
    mesh.texture = texture
    mesh.vertices = [(0.0, 0.0, 110.0), (1.0, 0.0, 110.0),
                     (1.0, 0.0, 120.0), (0.0, 0.0, 120.0)]
    mesh.normals = [(0.0, -1.0, 0.0)] * 4
    mesh.uvs = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
    mesh.indices = [0, 1, 2, 0, 2, 3]
    mesh.skin = nif.SkinData()
    mesh.skin.weights = [[(len(bone_names) - 1, 1.0)] for _ in range(4)]
    mesh.bone_slots = list(range(len(bone_names)))
    scene.meshes = [mesh]
    return scene


class HeadTests(unittest.TestCase):
    """An outfit NIF has no head, so every humanoid gets the shared one."""

    def setUp(self):
        self.character = make_character()
        self.character.bones.append(c3m.Bone(
            "Bip01 Head", 0, [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 112.0]))
        self.original = character._load_nif

    def tearDown(self):
        character._load_nif = self.original

    def _attach(self, bone_names):
        scene = make_head_scene(bone_names)
        character._load_nif = lambda _source: type(
            "Parsed", (), {"scene": lambda self: scene})()
        return character.attach_head(self.character, b"nif")

    def test_head_is_appended_as_its_own_mesh(self):
        before = len(self.character.meshes)
        self._attach(["Scene Root", "Bip01 Head"])
        self.assertEqual(len(self.character.meshes), before + 1)
        head = self.character.meshes[-1]
        self.assertEqual(head.name, "HeadMale")
        self.assertEqual(head.texture, "textures/characters/male/headhuman.dds")
        self.assertEqual(head.triangle_count, 2)

    def test_bone_slots_are_remapped_onto_the_outfit_skeleton(self):
        self._attach(["Scene Root", "Bip01 Head"])
        head = self.character.meshes[-1]
        head_bone = self.character.bone_index("Bip01 Head")
        self.assertGreaterEqual(head_bone, 0)
        for _pos, _uv, _normal, bones, weights in head.vertices:
            self.assertEqual(bones[0], head_bone)
            self.assertEqual(weights[0], 255)

    def test_an_unknown_bone_falls_back_to_the_head(self):
        # headhuman.nif also carries the clavicles and the spine; an outfit
        # that lacks one of them must not pin those vertices to the feet.
        self._attach(["Scene Root", "Bip01 Spine2", "Bip01 Head"])
        head = self.character.meshes[-1]
        head_bone = self.character.bone_index("Bip01 Head")
        for _pos, _uv, _normal, bones, _weights in head.vertices:
            self.assertEqual(bones[0], head_bone)

    def test_an_outfit_without_a_head_bone_stays_headless(self):
        self.character.bones = [b for b in self.character.bones
                                if b.name != "Bip01 Head"]
        before = len(self.character.meshes)
        self._attach(["Scene Root", "Bip01 Head"])
        self.assertEqual(len(self.character.meshes), before)

    def test_the_head_is_decimated_to_its_own_budget(self):
        scene = make_head_scene(["Scene Root", "Bip01 Head"])
        mesh = scene.meshes[0]
        # A dense grid so the cluster decimator has something to fold.
        mesh.vertices = []
        mesh.normals = []
        mesh.uvs = []
        mesh.indices = []
        for row in range(20):
            for col in range(20):
                mesh.vertices.append((float(col), 0.0, 100.0 + float(row)))
                mesh.normals.append((0.0, -1.0, 0.0))
                mesh.uvs.append((col / 19.0, row / 19.0))
        for row in range(19):
            for col in range(19):
                a = row * 20 + col
                mesh.indices.extend((a, a + 1, a + 21, a, a + 21, a + 20))
        mesh.skin = nif.SkinData()
        mesh.skin.weights = [[(1, 1.0)] for _ in mesh.vertices]
        mesh.bone_slots = [0, 1]
        character._load_nif = lambda _source: type(
            "Parsed", (), {"scene": lambda self: scene})()
        character.attach_head(
            self.character, b"nif", triangle_budget=120,
            mode=character.BUILD_MODE_EXPERIMENTAL_CLUSTER)
        head = self.character.meshes[-1]
        self.assertLess(head.triangle_count, 722)
        self.assertGreater(head.triangle_count, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
