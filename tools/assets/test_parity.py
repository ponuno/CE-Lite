"""Tests for the small parity harness (no game files required)."""

import math
import unittest

import parity


def record(ref, rx=0.0, ry=0.0, rz=0.0, x=0.0, y=0.0, z=0.0,
           state="enabled", representation="static", physics="static_shape"):
    return {
        "reference": ref,
        "source": {"position": [x, y, z], "rotation": [rx, ry, rz],
                   "scale": 1.0},
        "state": state,
        "state_supported": True,
        "representation": representation,
        "representation_reason": "model",
        "physics": physics,
        "model": "meshes/test.nif",
    }


def with_matrix(record, matrix):
    out = dict(record)
    out["world_matrix"] = matrix
    return out


class TransformContract(unittest.TestCase):
    def test_new_matrix_passes_old_zyx_matrix_fails(self):
        base = record("0x00000001", rx=0.4, ry=-1.2, rz=2.9)
        new = with_matrix(base, parity.engine_matrix(base))
        old = with_matrix(base, parity.zyx_ccw_matrix(base))
        new_check = parity.check_transforms({"0x1": new})
        old_check = parity.check_transforms({"0x1": old})
        self.assertEqual(new_check["failures"], 0)
        self.assertEqual(old_check["failures"], 1)
        self.assertEqual(old_check["old_convention_failures"], 1)

    def test_z_rotation_is_clockwise(self):
        base = record("0x00000002", rz=math.pi / 2)
        m = parity.engine_matrix(base)
        # (1,0,0) -> (0,-1,0); matrix 1 = m[0][1], matrix 4 = m[1][0].
        self.assertAlmostEqual(m[1], 1.0, places=6)
        self.assertAlmostEqual(m[4], -1.0, places=6)


class KeyedComparison(unittest.TestCase):
    def test_missing_extra_and_changed(self):
        a = record("0x1")
        b = record("0x2")
        old = {"0x1": a, "0x2": b}
        new = {"0x1": dict(a, state="parent_disabled"), "0x3": a}
        result = parity.compare_keyed(old, new)
        self.assertEqual(result["missing"], ["0x2"])
        self.assertEqual(result["extra"], ["0x3"])
        self.assertEqual(result["changed"][0]["fields"], ["state"])


class Linkage(unittest.TestCase):
    def test_inactive_with_physics_is_a_problem(self):
        bad = record("0x1", state="initially_disabled",
                     representation="inactive", physics="static_shape")
        result = parity.check_linkage({"0x1": bad})
        self.assertEqual(result["problem_count"], 1)

    def test_dynamic_requires_body(self):
        good = record("0x1", representation="dynamic_candidate",
                      physics="body")
        result = parity.check_linkage({"0x1": good})
        self.assertEqual(result["problem_count"], 0)


if __name__ == "__main__":
    unittest.main()
