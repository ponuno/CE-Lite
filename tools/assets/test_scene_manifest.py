"""Tests for the resolved scene manifest (state + placement + provenance)."""

import json
import os
import tempfile
import unittest
from types import SimpleNamespace

import scene_manifest


def ref(form_id, base_id=0x100, flags=0, parent=None, parent_flags=0,
        x=0.0, y=0.0, z=0.0, rx=0.0, ry=0.0, rz=0.0, scale=1.0,
        teleport=None):
    return SimpleNamespace(form_id=form_id, base_id=base_id, flags=flags,
                           enable_parent=parent,
                           enable_parent_flags=parent_flags, x=x, y=y, z=z,
                           rx=rx, ry=ry, rz=rz, scale=scale,
                           teleport=teleport, cell_id=0xABC)


def form(signature="STAT", model="meshes/test.nif", actor=False):
    return SimpleNamespace(signature=signature, model=model,
                           is_actor=actor, edid="Test", full=None,
                           template_id=0)


class FakeEsm:
    def __init__(self, forms, refs):
        self.forms = forms
        self.refs_by_id = {item.form_id: item for item in refs}

    def form(self, form_id):
        return self.forms.get(form_id)

    def cell_by_formid(self, form_id):
        return None


class FakeGame:
    def __init__(self, models=None):
        self.models = models or {}

    def read_model(self, model):
        key = model.replace("\\", "/").lower()
        if key not in self.models:
            raise FileNotFoundError(model)
        return self.models[key], "Test.bsa", "meshes/" + key.split("/")[-1]


def cell(form_id=0xABC, gx=-18, gy=0, interior=False):
    return SimpleNamespace(form_id=form_id, grid_x=None if interior else gx,
                           grid_y=None if interior else gy,
                           edid="TestCell", is_interior=interior)


class Build(unittest.TestCase):
    def test_enabled_static_has_world_transform_and_model_hash(self):
        r = ref(1, x=10.0, y=-20.0, z=30.0, rz=1.57079632679)
        esm = FakeEsm({0x100: form()}, [r])
        game = FakeGame({"meshes/test.nif": b"NIF"})
        records, stats = scene_manifest.build(
            esm, game, [cell()], {0xABC: [r]})
        self.assertEqual(stats["records"], 1)
        self.assertEqual(stats["active"], 1)
        entry = records[0]
        self.assertEqual(entry["representation"], "static")
        self.assertEqual(entry["state"], "enabled")
        self.assertTrue(entry["state_supported"])
        self.assertEqual(entry["source"]["position"], [10.0, -20.0, 30.0])
        # Rotation is authored in radians, Z-up, and folded into the matrix
        # with the engine convention: +z turns clockwise, (1,0)->(0,-1).
        self.assertAlmostEqual(entry["world_matrix"][0], 0.0, places=5)
        self.assertAlmostEqual(entry["world_matrix"][1], 1.0, places=5)
        self.assertAlmostEqual(entry["world_matrix"][4], -1.0, places=5)
        self.assertEqual(entry["world_matrix"][3], 10.0)
        self.assertEqual(entry["model_source"]["sha256"],
                         "ccbec60334f45e5f12efe01d4973b17e1610cce4c7cac1ee"
                         "745578a544638357")
        self.assertEqual(entry["model_source"]["archive"], "Test.bsa")

    def test_disabled_reference_stays_logical_but_inactive(self):
        r = ref(2, flags=0x800)
        esm = FakeEsm({0x100: form()}, [r])
        records, stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [r]})
        self.assertEqual(stats["inactive"], 1)
        self.assertEqual(records[0]["representation"], "inactive")
        self.assertEqual(records[0]["state"], "initially_disabled")

    def test_opposite_parent_enables_child(self):
        parent = ref(1, flags=0x800)
        child = ref(2, parent=1, parent_flags=0x1)
        esm = FakeEsm({0x100: form()}, [parent, child])
        records, _stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [child]})
        self.assertTrue(records[0]["state_supported"])
        self.assertEqual(records[0]["enable_parent"], "0x00000001")

    def test_missing_parent_is_reported_not_dropped(self):
        r = ref(3, parent=0xDEAD)
        esm = FakeEsm({0x100: form()}, [r])
        records, stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [r]})
        self.assertEqual(stats["unsupported"], 1)
        self.assertFalse(records[0]["state_supported"])
        self.assertEqual(records[0]["state"], "unsupported_missing_parent")

    def test_missing_model_is_provenance_not_a_position_guess(self):
        r = ref(4)
        esm = FakeEsm({0x100: form()}, [r])
        records, stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [r]})
        self.assertEqual(stats["missing_models"], 1)
        self.assertEqual(records[0]["model_source"]["status"], "missing")

    def test_marker_is_excluded_not_static(self):
        r = ref(7)
        esm = FakeEsm({0x100: form(model="meshes/MarkerX.nif")}, [r])
        records, _stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [r]})
        self.assertEqual(records[0]["representation"], "excluded")
        self.assertEqual(records[0]["representation_reason"], "editor_marker")

    def test_armo_uses_ground_world_model(self):
        worn = form(signature="ARMO", model="meshes/armor/outfit.nif")
        worn.world_model = "meshes/armor/go.nif"
        r = ref(8)
        esm = FakeEsm({0x100: worn}, [r])
        records, _stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [r]})
        self.assertEqual(records[0]["model"], "meshes/armor/go.nif")
        self.assertEqual(records[0]["world_model"], "meshes/armor/go.nif")

    def test_xprm_never_draws_base_model(self):
        trigger = form(signature="ACTI", model="meshes/trigger.nif")
        r = ref(9)
        r.primitive = SimpleNamespace(kind=1, x=10.0, y=10.0, z=10.0)
        esm = FakeEsm({0x100: trigger}, [r])
        records, _stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [r]})
        self.assertEqual(records[0]["representation"], "excluded")
        self.assertEqual(records[0]["representation_reason"], "primitive")

    def test_collision_marker_primitive_is_collision_not_visual(self):
        marker = form(signature="STAT", model=None)
        r = ref(10, base_id=0x21)
        r.primitive = SimpleNamespace(kind=1, x=10.0, y=20.0, z=30.0)
        esm = FakeEsm({0x21: marker}, [r])
        records, _stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [r]})
        self.assertEqual(records[0]["representation"],
                         "primitive_collision")
        self.assertEqual(records[0]["physics"], "static_shape")

    def test_actor_is_npc_representation(self):
        r = ref(5)
        esm = FakeEsm({0x100: form(signature="NPC_", actor=True)}, [r])
        records, _stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [r]})
        self.assertEqual(records[0]["representation"], "npc")

    def test_write_is_stable_jsonl(self):
        r = ref(6, x=1.25)
        esm = FakeEsm({0x100: form()}, [r])
        records, _stats = scene_manifest.build(
            esm, FakeGame(), [cell()], {0xABC: [r]})
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "resolved-scene.jsonl")
            scene_manifest.write(path, records)
            with open(path, encoding="utf-8") as handle:
                parsed = [json.loads(line) for line in handle]
            self.assertEqual(parsed[0]["reference"], "0x00000006")
            self.assertEqual(parsed[0]["source"]["position"][0], 1.25)


if __name__ == "__main__":
    unittest.main()
