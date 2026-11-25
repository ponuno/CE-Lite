"""Tests for the initial enable-state resolver (XESP + 0x800)."""

import unittest
from types import SimpleNamespace

import ref_state


def ref(form_id, flags=0, parent=None, parent_flags=0, x=0.0, y=0.0, z=0.0):
    return SimpleNamespace(form_id=form_id, base_id=0x100, flags=flags,
                           enable_parent=parent,
                           enable_parent_flags=parent_flags,
                           x=x, y=y, z=z)


def esm_of(*refs):
    return SimpleNamespace(refs_by_id={r.form_id: r for r in refs})


class ResolveOwnFlag(unittest.TestCase):
    def test_plain_ref_is_enabled(self):
        state = ref_state.resolve_ref(esm_of(), ref(1))
        self.assertTrue(state.enabled)
        self.assertEqual(state.reason, ref_state.ENABLED)

    def test_initially_disabled(self):
        state = ref_state.resolve_ref(esm_of(), ref(1, flags=0x800))
        self.assertFalse(state.enabled)
        self.assertEqual(state.reason, ref_state.DISABLED_INITIAL)

    def test_parent_state_wins_over_own_disabled_flag(self):
        # Observed engine rule: under an enable parent the child's own 0x800
        # does not decide.  The parent is enabled, so the child is active.
        parent = ref(1)
        child = ref(2, flags=0x800, parent=1)
        state = ref_state.resolve_ref(esm_of(parent, child), child)
        self.assertTrue(state.enabled)
        self.assertEqual(state.reason, ref_state.ENABLED)
        self.assertTrue(state.own_disabled_ignored)

    def test_deleted_is_never_enabled(self):
        state = ref_state.resolve_ref(esm_of(), ref(1, flags=0x20))
        self.assertFalse(state.enabled)
        self.assertEqual(state.reason, ref_state.DISABLED_DELETED)


class ResolveParent(unittest.TestCase):
    def test_enabled_parent(self):
        parent = ref(1)
        child = ref(2, parent=1)
        state = ref_state.resolve_ref(esm_of(parent, child), child)
        self.assertTrue(state.enabled)
        self.assertEqual(state.depth, 1)

    def test_disabled_parent_disables_child(self):
        parent = ref(1, flags=0x800)
        child = ref(2, parent=1)
        state = ref_state.resolve_ref(esm_of(parent, child), child)
        self.assertFalse(state.enabled)
        self.assertEqual(state.reason, ref_state.DISABLED_PARENT)

    def test_opposite_state_flips(self):
        parent_disabled = ref(1, flags=0x800)
        child = ref(2, parent=1, parent_flags=ref_state.XESP_OPPOSITE)
        state = ref_state.resolve_ref(esm_of(parent_disabled, child), child)
        self.assertTrue(state.enabled)

        parent_enabled = ref(3)
        child2 = ref(4, parent=3, parent_flags=ref_state.XESP_OPPOSITE)
        state = ref_state.resolve_ref(esm_of(parent_enabled, child2), child2)
        self.assertFalse(state.enabled)

    def test_three_level_chain(self):
        a = ref(1, flags=0x800)
        b = ref(2, parent=1, parent_flags=ref_state.XESP_OPPOSITE)  # enabled
        c = ref(3, parent=2)                                        # enabled
        state = ref_state.resolve_ref(esm_of(a, b, c), c)
        self.assertTrue(state.enabled)
        self.assertEqual(state.depth, 2)


class Unsupported(unittest.TestCase):
    def test_missing_parent_kept_and_reported(self):
        child = ref(2, parent=0xDEAD)
        state = ref_state.resolve_ref(esm_of(child), child)
        self.assertTrue(state.enabled)
        self.assertFalse(state.supported)
        self.assertEqual(state.reason, ref_state.UNSUPPORTED_MISSING)

    def test_cycle_is_bounded_and_conservatively_disabled(self):
        a = ref(1, parent=2)
        b = ref(2, parent=1)
        state = ref_state.resolve_ref(esm_of(a, b), a)
        self.assertFalse(state.enabled)
        self.assertFalse(state.supported)
        self.assertEqual(state.reason, ref_state.UNSUPPORTED_CYCLE)

    def test_depth_limit_is_conservatively_disabled(self):
        refs = []
        for i in range(ref_state.MAX_PARENT_DEPTH + 5):
            refs.append(ref(i + 1, parent=(i + 2) if i + 1 < 40 else None))
        state = ref_state.resolve_ref(esm_of(*refs), refs[0])
        self.assertFalse(state.enabled)
        self.assertFalse(state.supported)
        self.assertIn(state.reason, (ref_state.UNSUPPORTED_DEPTH,
                                     ref_state.UNSUPPORTED_CYCLE))


class FilterCells(unittest.TestCase):
    def test_split_keeps_unsupported(self):
        good = ref(1)
        hidden = ref(2, flags=0x800)
        orphan = ref(3, parent=0xBAD)
        esm = esm_of(good, hidden, orphan)
        active, report = ref_state.filter_cells(
            esm, {0xABC: [good, hidden, orphan]})
        self.assertEqual([r.form_id for r in active[0xABC]], [1, 3])
        self.assertEqual(len(report.disabled), 1)
        self.assertEqual(len(report.unsupported), 1)
        self.assertEqual(report.counts[ref_state.DISABLED_INITIAL], 1)

    def test_entry_has_lookup_data(self):
        hidden = ref(7, flags=0x800, x=1.5, y=-2.0, z=3.0)
        _active, report = ref_state.filter_refs(esm_of(hidden), [hidden],
                                                cell_id=0x1234)
        entry = report.disabled[0]
        self.assertEqual(entry["ref_id"], "0x00000007")
        self.assertEqual(entry["cell"], "0x00001234")
        self.assertEqual(entry["position"], [1.5, -2.0, 3.0])


if __name__ == "__main__":
    unittest.main()
