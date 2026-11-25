#!/usr/bin/env python3
"""Unit tests for the G5M v3 dynamic-object extraction (no game files needed).

Run with:
    python tools/assets/test_dynamic_objects.py
"""

from __future__ import annotations

import math
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import dynamic_objects
import game_data
import nif as nif_mod


class FakeRef:
    def __init__(self, form_id=0x00100000, base_id=0x00010000,
                 x=0.0, y=0.0, z=0.0, rz=0.0, scale=1.0, flags=0):
        self.form_id = form_id
        self.base_id = base_id
        self.x, self.y, self.z = x, y, z
        self.rx = self.ry = 0.0
        self.rz = rz
        self.scale = scale
        self.flags = flags
        self.teleport = None


class FakeForm:
    def __init__(self, signature="MISC", model="clutter\\can.nif",
                 is_actor=False):
        self.signature = signature
        self.model = model
        self.is_actor = is_actor


def box_shape(dims, translation=(0.0, 0.0, 0.0)):
    m = nif_mod.identity()
    m[0][3], m[1][3], m[2][3] = translation
    return nif_mod.CollisionShape("box", m, dims)


def mesh_shape():
    return nif_mod.CollisionShape("mesh", nif_mod.identity(),
                                  vertices=[0.0, 0.0, 0.0],
                                  indices=[0, 0, 0])


def ref_matrix(ref):
    """Same placement rule as convert_cell.ref_matrix, without the import."""
    m = nif_mod.identity()
    cz, sz = math.cos(ref.rz), math.sin(ref.rz)
    scale = ref.scale if ref.scale else 1.0
    m[0][0], m[0][1] = cz * scale, -sz * scale
    m[1][0], m[1][1] = sz * scale, cz * scale
    m[2][2] = scale
    m[0][3], m[1][3], m[2][3] = ref.x, ref.y, ref.z
    return m


class QuaternionTests(unittest.TestCase):
    def test_identity(self):
        q = dynamic_objects.matrix_to_quaternion(nif_mod.identity())
        self.assertAlmostEqual(q[0], 0.0)
        self.assertAlmostEqual(q[1], 0.0)
        self.assertAlmostEqual(q[2], 0.0)
        self.assertAlmostEqual(q[3], 1.0)

    def test_quarter_turn_about_z(self):
        m = nif_mod.identity()
        m[0][0] = m[1][1] = 0.0
        m[0][1] = -1.0
        m[1][0] = 1.0
        q = dynamic_objects.matrix_to_quaternion(m)
        self.assertAlmostEqual(q[0], 0.0, places=6)
        self.assertAlmostEqual(q[1], 0.0, places=6)
        self.assertAlmostEqual(q[2], math.sqrt(0.5), places=6)
        self.assertAlmostEqual(q[3], math.sqrt(0.5), places=6)

    def test_half_turn_about_x(self):
        m = nif_mod.identity()
        m[1][1] = m[2][2] = -1.0
        q = dynamic_objects.matrix_to_quaternion(m)
        self.assertAlmostEqual(abs(q[0]), 1.0, places=6)
        self.assertAlmostEqual(q[1], 0.0, places=6)
        self.assertAlmostEqual(q[2], 0.0, places=6)
        self.assertAlmostEqual(q[3], 0.0, places=6)

    def test_unit_length(self):
        m = nif_mod.identity()
        m[0][0] = m[1][1] = m[2][2] = 2.5
        q = dynamic_objects.matrix_to_quaternion(m)
        self.assertAlmostEqual(sum(v * v for v in q), 1.0, places=6)


class BoxBodyTests(unittest.TestCase):
    def test_scale_lands_in_half_extents(self):
        ref = FakeRef(x=100.0, y=200.0, z=300.0, scale=2.0)
        world = nif_mod.mat_mul(ref_matrix(ref), nif_mod.identity())
        position, rotation, half = dynamic_objects.box_body(
            world, (4.0, 5.0, 6.0))
        self.assertEqual(position, (100.0, 200.0, 300.0))
        self.assertAlmostEqual(half[0], 8.0)
        self.assertAlmostEqual(half[1], 10.0)
        self.assertAlmostEqual(half[2], 12.0)
        self.assertAlmostEqual(rotation[3], 1.0)

    def test_yaw_becomes_quaternion(self):
        ref = FakeRef(rz=math.pi / 2)
        world = nif_mod.mat_mul(ref_matrix(ref), nif_mod.identity())
        _position, rotation, _half = dynamic_objects.box_body(
            world, (1.0, 1.0, 1.0))
        self.assertAlmostEqual(rotation[2], math.sqrt(0.5), places=6)
        self.assertAlmostEqual(rotation[3], math.sqrt(0.5), places=6)

    def test_degenerate_extent_is_clamped(self):
        world = nif_mod.identity()
        _p, _r, half = dynamic_objects.box_body(world, (0.0, 0.0, 0.0))
        for value in half:
            self.assertGreaterEqual(value, dynamic_objects.MIN_HALF_EXTENT)


class ShapeSelectionTests(unittest.TestCase):
    def test_picks_largest_box(self):
        shapes = [box_shape((1.0, 1.0, 1.0)),
                  box_shape((5.0, 5.0, 5.0)),
                  box_shape((2.0, 2.0, 2.0))]
        chosen = dynamic_objects.pick_body_shape(shapes)
        self.assertEqual(chosen.dims, (5.0, 5.0, 5.0))

    def test_ignores_mesh(self):
        self.assertIsNone(dynamic_objects.pick_body_shape([mesh_shape()]))

    def test_empty(self):
        self.assertIsNone(dynamic_objects.pick_body_shape([]))


class MassTests(unittest.TestCase):
    def test_volume_times_density(self):
        mass = dynamic_objects.mass_for((5.0, 5.0, 5.0), 0.01)
        self.assertAlmostEqual(mass, 10.0)

    def test_clamped_low(self):
        mass = dynamic_objects.mass_for((0.1, 0.1, 0.1), 0.001)
        self.assertAlmostEqual(mass, dynamic_objects.MIN_MASS)

    def test_clamped_high(self):
        mass = dynamic_objects.mass_for((100.0, 100.0, 100.0), 1.0)
        self.assertAlmostEqual(mass, dynamic_objects.MAX_MASS)


class BuildDynamicTests(unittest.TestCase):
    def test_misc_body(self):
        ref = FakeRef(x=10.0, y=20.0, z=30.0)
        form = FakeForm("MISC")
        body = dynamic_objects.build_dynamic(
            ref, form, [box_shape((4.0, 4.0, 4.0))], ref_matrix(ref))
        self.assertIsNotNone(body)
        self.assertEqual(body.form_id, ref.form_id)
        self.assertEqual(body.base_form_id, ref.base_id)
        self.assertEqual(body.body_type, game_data.BODY_DYNAMIC)
        self.assertEqual(body.shape_type, game_data.SHAPE_BOX)
        self.assertEqual(body.position, (10.0, 20.0, 30.0))
        self.assertEqual(body.half_extents, (4.0, 4.0, 4.0))
        self.assertEqual(body.material, dynamic_objects.MATERIAL_DEFAULT)
        self.assertEqual(body.interaction_flags,
                         game_data.ACTION_PICKUP | game_data.ACTION_THROW |
                         game_data.ACTION_PUSH)
        self.assertTrue(body.flags & game_data.FLAG_PICKUP)
        self.assertTrue(body.flags & game_data.FLAG_THROW)
        self.assertTrue(body.flags & game_data.FLAG_PUSH)
        self.assertFalse(body.flags & game_data.FLAG_PERSISTENT)
        self.assertGreater(body.mass, 0.0)

    def test_persistent_flag(self):
        ref = FakeRef()
        body = dynamic_objects.build_dynamic(
            ref, FakeForm("MISC"), [box_shape((2.0, 2.0, 2.0))],
            ref_matrix(ref), persistent=True)
        self.assertTrue(body.flags & game_data.FLAG_PERSISTENT)

    def test_static_signature_rejected(self):
        ref = FakeRef()
        self.assertIsNone(dynamic_objects.build_dynamic(
            ref, FakeForm("STAT"), [box_shape((2.0, 2.0, 2.0))],
            ref_matrix(ref)))

    def test_actor_rejected(self):
        ref = FakeRef()
        self.assertIsNone(dynamic_objects.build_dynamic(
            ref, FakeForm("MISC", is_actor=True),
            [box_shape((2.0, 2.0, 2.0))], ref_matrix(ref)))

    def test_mesh_only_model_rejected(self):
        ref = FakeRef()
        self.assertIsNone(dynamic_objects.build_dynamic(
            ref, FakeForm("MISC"), [mesh_shape()], ref_matrix(ref)))

    def test_no_shapes_rejected(self):
        ref = FakeRef()
        self.assertIsNone(dynamic_objects.build_dynamic(
            ref, FakeForm("MISC"), [], ref_matrix(ref)))

    def test_material_by_signature(self):
        ref = FakeRef()
        body = dynamic_objects.build_dynamic(
            ref, FakeForm("WEAP"), [box_shape((2.0, 2.0, 2.0))],
            ref_matrix(ref))
        self.assertEqual(body.material, dynamic_objects.MATERIAL_METAL)
        density, friction, restitution = dynamic_objects.material_properties(
            dynamic_objects.MATERIAL_METAL)
        self.assertAlmostEqual(body.friction, friction)
        self.assertAlmostEqual(body.restitution, restitution)

    def test_container_is_not_pickable(self):
        ref = FakeRef()
        body = dynamic_objects.build_dynamic(
            ref, FakeForm("CONT"), [box_shape((8.0, 8.0, 8.0))],
            ref_matrix(ref))
        self.assertFalse(body.flags & game_data.FLAG_PICKUP)
        self.assertTrue(body.flags & game_data.FLAG_PUSH)
        self.assertTrue(body.interaction_flags & game_data.ACTION_ACTIVATE)


class AppendTests(unittest.TestCase):
    def test_append_counts(self):
        cell = game_data.GameCell()
        stats = {}
        ref = FakeRef()
        added = dynamic_objects.append_dynamic(
            cell, ref, FakeForm("MISC"), [box_shape((2.0, 2.0, 2.0))],
            ref_matrix(ref), stats=stats)
        self.assertTrue(added)
        self.assertEqual(len(cell.dynamics), 1)
        self.assertEqual(stats["dynamic"], 1)

    def test_append_skips_rejected(self):
        cell = game_data.GameCell()
        stats = {}
        ref = FakeRef()
        added = dynamic_objects.append_dynamic(
            cell, ref, FakeForm("STAT"), [box_shape((2.0, 2.0, 2.0))],
            ref_matrix(ref), stats=stats)
        self.assertFalse(added)
        self.assertEqual(cell.dynamics, [])
        self.assertEqual(stats, {})


class DoorBodyTests(unittest.TestCase):
    def make_door(self, locked=False):
        return game_data.GameDoor(
            form_id=0x00108546, pos=(1.0, 2.0, 3.0), yaw=math.pi / 2,
            aabb=(-10.0, -20.0, 0.0, 10.0, 20.0, 100.0),
            dest_scene=0, dest_cell=0, dest_pos=(0.0, 0.0, 0.0),
            dest_yaw=0.0, locked=locked)

    def test_kinematic_and_non_blocking(self):
        body = dynamic_objects.door_body(self.make_door())
        self.assertEqual(body.body_type, game_data.BODY_KINEMATIC)
        self.assertEqual(body.shape_type, game_data.SHAPE_BOX)
        self.assertTrue(body.flags & game_data.FLAG_DOOR)
        self.assertTrue(body.flags & game_data.FLAG_NO_PLAYER_COLLIDE)
        self.assertFalse(body.flags & game_data.FLAG_LOCKED)
        self.assertEqual(body.mass, 0.0)
        self.assertEqual(body.linked_reference, 0x00108546)
        self.assertEqual(body.interaction_flags,
                         game_data.ACTION_OPEN | game_data.ACTION_ACTIVATE)

    def test_centre_and_half_extents(self):
        body = dynamic_objects.door_body(self.make_door())
        self.assertEqual(body.position, (0.0, 0.0, 50.0))
        self.assertEqual(body.half_extents, (10.0, 20.0, 50.0))

    def test_locked_flag(self):
        body = dynamic_objects.door_body(self.make_door(locked=True))
        self.assertTrue(body.flags & game_data.FLAG_LOCKED)

    def test_yaw_rotation(self):
        body = dynamic_objects.door_body(self.make_door())
        self.assertAlmostEqual(body.rotation[2], math.sqrt(0.5), places=6)
        self.assertAlmostEqual(body.rotation[3], math.sqrt(0.5), places=6)

    def test_append_door_bodies_dedupes(self):
        cell = game_data.GameCell()
        cell.doors.append(self.make_door())
        stats = {}
        self.assertEqual(
            dynamic_objects.append_door_bodies(cell, stats), 1)
        self.assertEqual(
            dynamic_objects.append_door_bodies(cell, stats), 0)
        self.assertEqual(len(cell.dynamics), 1)
        self.assertEqual(stats["doors"], 1)


class ClassificationTests(unittest.TestCase):
    def test_acti_is_not_automatically_movable(self):
        self.assertFalse(dynamic_objects.is_dynamic_form(
            FakeForm("ACTI"), [box_shape((2.0, 2.0, 2.0))]))
        self.assertIsNone(dynamic_objects.build_dynamic(
            FakeRef(), FakeForm("ACTI"), [box_shape((2.0, 2.0, 2.0))],
            ref_matrix(FakeRef())))

    def test_misc_with_box_is_movable(self):
        self.assertTrue(dynamic_objects.is_dynamic_form(
            FakeForm("MISC"), [box_shape((2.0, 2.0, 2.0))]))

    def test_misc_without_box_is_not_movable(self):
        self.assertFalse(dynamic_objects.is_dynamic_form(
            FakeForm("MISC"), [mesh_shape()]))


class PropModelTests(unittest.TestCase):
    def test_body_local_matrix_identity(self):
        import prop_models
        inv = prop_models.body_local_matrix(nif_mod.identity())
        for i in range(4):
            for j in range(4):
                self.assertAlmostEqual(inv[i][j],
                                       1.0 if i == j else 0.0)

    def test_body_local_matrix_removes_translation(self):
        import prop_models
        m = nif_mod.identity()
        m[0][3], m[1][3], m[2][3] = 10.0, -4.0, 2.0
        inv = prop_models.body_local_matrix(m)
        # The box centre is the body origin, so it maps to (0, 0, 0).
        p = nif_mod.transform_point(inv, (10.0, -4.0, 2.0))
        self.assertAlmostEqual(p[0], 0.0)
        self.assertAlmostEqual(p[1], 0.0)
        self.assertAlmostEqual(p[2], 0.0)

    def test_body_local_matrix_removes_rotation(self):
        import prop_models
        m = nif_mod.identity()
        # 90 degrees about Z.
        m[0][0] = m[1][1] = 0.0
        m[0][1] = -1.0
        m[1][0] = 1.0
        inv = prop_models.body_local_matrix(m)
        p = nif_mod.transform_point(inv, (0.0, 5.0, 0.0))
        self.assertAlmostEqual(p[0], 5.0)
        self.assertAlmostEqual(p[1], 0.0)


class RoundTripTests(unittest.TestCase):
    def test_dynamic_survives_g5m(self):
        import tempfile
        cell = game_data.GameCell(form_id=0x000DAEBB, gx=0, gy=0)
        ref = FakeRef(x=1.0, y=2.0, z=3.0, rz=0.5)
        dynamic_objects.append_dynamic(
            cell, ref, FakeForm("MISC"), [box_shape((3.0, 4.0, 5.0))],
            ref_matrix(ref))
        cell.doors.append(game_data.GameDoor(
            form_id=0x00108546, pos=(0.0, 0.0, 0.0), yaw=0.0,
            aabb=(-1.0, -1.0, 0.0, 1.0, 1.0, 2.0),
            dest_scene=0, dest_cell=0, dest_pos=(0.0, 0.0, 0.0),
            dest_yaw=0.0, locked=False))
        dynamic_objects.append_door_bodies(cell)
        scene = game_data.GameScene(form_id=0x000DA726, grid_x=0, grid_y=0)
        scene.cells = [cell]
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "area.game")
            game_data.write_g5m(path, [scene])
            loaded = game_data.read_g5m(path)
        out = loaded[0].cells[0]
        self.assertEqual(len(out.dynamics), 2)
        self.assertEqual(out.dynamics[0].form_id, ref.form_id)
        self.assertEqual(out.dynamics[0].half_extents, (3.0, 4.0, 5.0))
        self.assertEqual(out.dynamics[1].body_type, game_data.BODY_KINEMATIC)
        self.assertTrue(out.dynamics[1].flags & game_data.FLAG_DOOR)


if __name__ == "__main__":
    unittest.main()
