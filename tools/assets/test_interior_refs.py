"""Interior ref collection must include ACHR/ACRE actors and filter them."""

import unittest
from types import SimpleNamespace

import convert_world


def ref(form_id, flags=0, parent=None, parent_flags=0):
    return SimpleNamespace(form_id=form_id, base_id=0x100, flags=flags,
                           enable_parent=parent,
                           enable_parent_flags=parent_flags,
                           x=0.0, y=0.0, z=0.0, rx=0.0, ry=0.0, rz=0.0,
                           scale=1.0, teleport=None, cell_id=0xABC)


class FakeEsm:
    def __init__(self, cell, plain, actors):
        self.cell = cell
        self.plain = plain
        self.actors = actors
        self.refs_by_id = {item.form_id: item for item in plain + actors}

    def cell_by_formid(self, form_id):
        return self.cell if form_id == self.cell.form_id else None

    def refs(self, cell):
        return list(self.plain)


class InteriorRefs(unittest.TestCase):
    def test_actors_are_collected_and_disabled_actor_filtered(self):
        cell = SimpleNamespace(form_id=0xABC, edid="Interior",
                               actors=[])
        enabled_actor = ref(3)
        hidden_actor = ref(4, flags=0x800)
        cell.actors = [enabled_actor, hidden_actor]
        esm = FakeEsm(cell, [ref(1)], cell.actors)
        all_refs, active, reports = convert_world.resolve_interior_refs(
            esm, {0xABC: {}})
        self.assertEqual([item.form_id for item in all_refs[0xABC]],
                         [1, 3, 4])
        self.assertEqual([item.form_id for item in active[0xABC]], [1, 3])
        self.assertEqual(len(reports[0xABC].disabled), 1)


if __name__ == "__main__":
    unittest.main()
