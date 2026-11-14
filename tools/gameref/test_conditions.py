#!/usr/bin/env python3
"""Unit tests for the CTDA condition core.

Run with:
    python tools/gameref/test_conditions.py
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(
    __file__.replace("\\", "/"))))

import conditions as c

BASE = 0x000A0A0A
OTHER = 0x000B0B0B


def cond(function, operator=0, value=1.0, flags=0, param1=0, param2=0,
         run_on=c.RUN_ON_SELF, reference=0):
    return c.Condition(function=function, operator=operator, value=value,
                       flags=flags, param1=param1, param2=param2,
                       run_on=run_on, reference=reference)


def true_item():
    """is_base_form against the subject's own base form."""
    return cond(72, param1=BASE)


def false_item():
    return cond(72, param1=OTHER)


def unknown_item():
    return cond(999)


def snapshot(**kwargs):
    return c.Snapshot(subject=c.Subject(base_form=BASE), **kwargs)


class OperatorTests(unittest.TestCase):
    def test_all_six_operators(self):
        self.assertTrue(c.compare(0, 1.0, 1.0))
        self.assertFalse(c.compare(0, 1.0, 2.0))
        self.assertTrue(c.compare(1, 1.0, 2.0))
        self.assertFalse(c.compare(1, 1.0, 1.0))
        self.assertTrue(c.compare(2, 2.0, 1.0))
        self.assertFalse(c.compare(2, 1.0, 2.0))
        self.assertTrue(c.compare(3, 2.0, 2.0))
        self.assertFalse(c.compare(3, 1.0, 2.0))
        self.assertTrue(c.compare(4, 1.0, 2.0))
        self.assertFalse(c.compare(4, 2.0, 1.0))
        self.assertTrue(c.compare(5, 2.0, 2.0))
        self.assertFalse(c.compare(5, 2.0, 1.0))

    def test_operator_two_is_greater_than(self):
        # The mapping is not the obvious one; code 2 is '>', not '<'.
        self.assertEqual(c.OPERATORS[2], ">")
        self.assertEqual(c.OPERATORS[4], "<")

    def test_out_of_range_operator_raises(self):
        # The game's helper falls through and returns true here, which would
        # silently satisfy the condition.
        for code in (6, 7, -1):
            with self.assertRaises(c.ConditionError):
                c.compare(code, 1.0, 1.0)

    def test_out_of_range_operator_is_unsupported_not_true(self):
        verdict = c.evaluate_item(cond(72, operator=6, param1=BASE),
                                  snapshot())
        self.assertIs(verdict, c.Verdict.UNSUPPORTED)


class RecordTests(unittest.TestCase):
    def test_size(self):
        self.assertEqual(c.CTDA_SIZE, 28)

    def test_round_trip(self):
        payload = c.CTDA.pack(0xE1, 42.5, 74, 0x1234, 0x5678, 2, 0x9ABC)
        item = c.Condition.from_bytes(payload)
        self.assertEqual(item.flags, 0xE1)
        self.assertEqual(item.value, 42.5)
        self.assertEqual(item.function, 74)
        self.assertEqual(item.param1, 0x1234)
        self.assertEqual(item.param2, 0x5678)
        self.assertEqual(item.run_on, 2)
        self.assertEqual(item.reference, 0x9ABC)

    def test_short_payload_raises(self):
        with self.assertRaises(c.ConditionError):
            c.Condition.from_bytes(b"\x00" * 27)

    def test_operator_comes_from_the_top_three_bits(self):
        for code in range(6):
            item = c.Condition.from_bytes(
                c.CTDA.pack(code << 5, 0.0, 72, 0, 0, 0, 0))
            self.assertEqual(item.operator, code)
            self.assertEqual(item.operator_name, c.OPERATORS[code])

    def test_flag_bits(self):
        item = c.Condition.from_bytes(
            c.CTDA.pack(c.FLAG_OR | c.FLAG_USE_GLOBAL, 0.0, 72, 0, 0, 0, 0))
        self.assertTrue(item.is_or)
        self.assertTrue(item.uses_global)
        self.assertFalse(item.flags & c.FLAG_RUN_ON_TARGET)

    def test_operator_name_for_garbage(self):
        self.assertEqual(cond(72, operator=7).operator_name, "?7")

    def test_describe_names_the_function(self):
        text = cond(74, param1=0x1234).describe()
        self.assertIn("fn 74 global_value", text)
        self.assertIn("p1=0x00001234", text)
        self.assertIn("run_on=self", text)

    def test_describe_shows_a_global_right_hand_side(self):
        text = cond(72, flags=c.FLAG_USE_GLOBAL, value=float(0x200)).describe()
        self.assertIn("global 0x00000200", text)

    def test_parse_skips_short_payloads(self):
        good = c.CTDA.pack(0, 1.0, 72, BASE, 0, 0, 0)
        items = c.parse([good, b"\x00" * 4, good])
        self.assertEqual(len(items), 2)


class EvaluatorTests(unittest.TestCase):
    def test_is_base_form(self):
        self.assertIs(c.evaluate_item(true_item(), snapshot()), c.Verdict.TRUE)
        self.assertIs(c.evaluate_item(false_item(), snapshot()), c.Verdict.FALSE)

    def test_is_voice_type(self):
        snap = c.Snapshot(subject=c.Subject(voice_type=0x111))
        self.assertIs(c.evaluate_item(cond(427, param1=0x111), snap),
                      c.Verdict.TRUE)
        self.assertIs(c.evaluate_item(cond(427, param1=0x222), snap),
                      c.Verdict.FALSE)

    def test_in_faction(self):
        snap = c.Snapshot(subject=c.Subject(factions=frozenset({0x333})))
        self.assertIs(c.evaluate_item(cond(71, param1=0x333), snap),
                      c.Verdict.TRUE)
        self.assertIs(c.evaluate_item(cond(71, param1=0x444), snap),
                      c.Verdict.FALSE)

    def test_in_cell(self):
        snap = c.Snapshot(subject=c.Subject(cell=0x555))
        self.assertIs(c.evaluate_item(cond(67, param1=0x555), snap),
                      c.Verdict.TRUE)
        self.assertIs(c.evaluate_item(cond(67, param1=0x666), snap),
                      c.Verdict.FALSE)

    def test_item_count(self):
        snap = c.Snapshot(subject=c.Subject(inventory={0x777: 3}))
        self.assertIs(c.evaluate_item(cond(47, operator=3, value=3.0,
                                           param1=0x777), snap),
                      c.Verdict.TRUE)
        self.assertIs(c.evaluate_item(cond(47, operator=2, value=3.0,
                                           param1=0x777), snap),
                      c.Verdict.FALSE)
        # An item the subject does not carry counts as zero, not unknown.
        self.assertIs(c.evaluate_item(cond(47, operator=0, value=0.0,
                                           param1=0x888), snap),
                      c.Verdict.TRUE)

    def test_global_value(self):
        snap = c.Snapshot(globals={0x100: 10.0})
        self.assertIs(c.evaluate_item(cond(74, operator=3, value=5.0,
                                           param1=0x100), snap),
                      c.Verdict.TRUE)
        self.assertIs(c.evaluate_item(cond(74, operator=4, value=5.0,
                                           param1=0x100), snap),
                      c.Verdict.FALSE)

    def test_global_value_missing_is_unsupported(self):
        self.assertIs(c.evaluate_item(cond(74, param1=0x100),
                                      c.Snapshot(globals={})),
                      c.Verdict.UNSUPPORTED)
        self.assertIs(c.evaluate_item(cond(74, param1=0x100), c.Snapshot()),
                      c.Verdict.UNSUPPORTED)

    def test_comparison_global(self):
        snap = c.Snapshot(subject=c.Subject(base_form=BASE),
                          globals={0x200: 1.0})
        item = cond(72, flags=c.FLAG_USE_GLOBAL, value=float(0x200),
                    param1=BASE)
        self.assertIs(c.evaluate_item(item, snap), c.Verdict.TRUE)

    def test_comparison_global_missing_is_unsupported(self):
        item = cond(72, flags=c.FLAG_USE_GLOBAL, value=float(0x200),
                    param1=BASE)
        self.assertIs(c.evaluate_item(item, snapshot()), c.Verdict.UNSUPPORTED)

    def test_missing_subject_field_is_unsupported(self):
        # A missing value is not zero.
        self.assertIs(c.evaluate_item(true_item(), c.Snapshot()),
                      c.Verdict.UNSUPPORTED)
        self.assertIs(c.evaluate_item(cond(71, param1=0x333), c.Snapshot()),
                      c.Verdict.UNSUPPORTED)

    def test_unknown_function_is_unsupported(self):
        self.assertIs(c.evaluate_item(unknown_item(), snapshot()),
                      c.Verdict.UNSUPPORTED)

    def test_documented_but_unsupported_functions(self):
        for code in (14, 53, 58, 79, 420, 421, 575, 77):
            self.assertIs(c.evaluate_item(cond(code), snapshot()),
                          c.Verdict.UNSUPPORTED, code)

    def test_run_on_target(self):
        snap = c.Snapshot(subject=c.Subject(base_form=BASE),
                          target=c.Subject(base_form=OTHER))
        item = cond(72, param1=OTHER, run_on=c.RUN_ON_TARGET)
        self.assertIs(c.evaluate_item(item, snap), c.Verdict.TRUE)

    def test_run_on_target_without_target_is_unsupported(self):
        item = cond(72, param1=OTHER, run_on=c.RUN_ON_TARGET)
        self.assertIs(c.evaluate_item(item, snapshot()), c.Verdict.UNSUPPORTED)

    def test_run_on_reference(self):
        snap = c.Snapshot(subject=c.Subject(base_form=BASE),
                          reference=c.Subject(base_form=OTHER))
        item = cond(72, param1=OTHER, run_on=c.RUN_ON_REFERENCE)
        self.assertIs(c.evaluate_item(item, snap), c.Verdict.TRUE)

    def test_unresolvable_run_on_is_unsupported(self):
        for run_on in (c.RUN_ON_COMBAT_TARGET, c.RUN_ON_LINKED_REFERENCE, 9):
            item = cond(72, param1=BASE, run_on=run_on)
            self.assertIs(c.evaluate_item(item, snapshot()),
                          c.Verdict.UNSUPPORTED, run_on)


class CombiningTests(unittest.TestCase):
    def test_empty_list_is_true(self):
        self.assertIs(c.evaluate([], snapshot()), c.Verdict.TRUE)

    def test_single_items(self):
        self.assertIs(c.evaluate([true_item()], snapshot()), c.Verdict.TRUE)
        self.assertIs(c.evaluate([false_item()], snapshot()), c.Verdict.FALSE)
        self.assertIs(c.evaluate([unknown_item()], snapshot()),
                      c.Verdict.UNSUPPORTED)

    def test_plain_items_are_anded(self):
        self.assertIs(c.evaluate([true_item(), true_item()], snapshot()),
                      c.Verdict.TRUE)
        self.assertIs(c.evaluate([true_item(), false_item()], snapshot()),
                      c.Verdict.FALSE)

    def test_definite_false_beats_unknown(self):
        self.assertIs(c.evaluate([unknown_item(), false_item()], snapshot()),
                      c.Verdict.FALSE)
        self.assertIs(c.evaluate([false_item(), unknown_item()], snapshot()),
                      c.Verdict.FALSE)

    def test_two_unknowns_stay_unknown(self):
        self.assertIs(c.evaluate([unknown_item(), unknown_item()], snapshot()),
                      c.Verdict.UNSUPPORTED)

    def test_or_group_of_two(self):
        # A(OR) B is A or B: the closing item is part of the group.
        self.assertIs(c.evaluate([cond(72, flags=c.FLAG_OR, param1=BASE),
                                  false_item()], snapshot()),
                      c.Verdict.TRUE)
        self.assertIs(c.evaluate([cond(72, flags=c.FLAG_OR, param1=OTHER),
                                  false_item()], snapshot()),
                      c.Verdict.FALSE)

    def test_consecutive_or_items_share_one_group(self):
        # A(OR) B(OR) C is A or B or C, not A and (B or C).
        items = [cond(72, flags=c.FLAG_OR, param1=OTHER),
                 cond(72, flags=c.FLAG_OR, param1=OTHER),
                 true_item()]
        self.assertIs(c.evaluate(items, snapshot()), c.Verdict.TRUE)

    def test_or_group_after_a_plain_item(self):
        # A B(OR) C is A and (B or C).
        items = [true_item(),
                 cond(72, flags=c.FLAG_OR, param1=OTHER),
                 true_item()]
        self.assertIs(c.evaluate(items, snapshot()), c.Verdict.TRUE)
        items = [true_item(),
                 cond(72, flags=c.FLAG_OR, param1=OTHER),
                 false_item()]
        self.assertIs(c.evaluate(items, snapshot()), c.Verdict.FALSE)

    def test_plain_item_after_a_closed_group_is_anded(self):
        # A(OR) B C is (A or B) and C.
        items = [cond(72, flags=c.FLAG_OR, param1=BASE),
                 false_item(),
                 false_item()]
        self.assertIs(c.evaluate(items, snapshot()), c.Verdict.FALSE)

    def test_trailing_open_group(self):
        self.assertIs(c.evaluate([cond(72, flags=c.FLAG_OR, param1=BASE)],
                                 snapshot()), c.Verdict.TRUE)
        self.assertIs(c.evaluate([cond(72, flags=c.FLAG_OR, param1=OTHER)],
                                 snapshot()), c.Verdict.FALSE)

    def test_false_group_with_an_unknown_member_is_unsupported(self):
        # Deliberate divergence: the engine's own 'unknown' flag makes this
        # group FALSE.  Our UNSUPPORTED means "no evaluator", so 'unknown or
        # false' stays unknown rather than hiding the option.
        self.assertIs(c.evaluate([cond(999, flags=c.FLAG_OR), false_item()],
                                 snapshot()), c.Verdict.UNSUPPORTED)
        self.assertIs(c.evaluate([cond(72, flags=c.FLAG_OR, param1=OTHER),
                                  unknown_item()], snapshot()),
                      c.Verdict.UNSUPPORTED)

    def test_true_group_hides_its_unknown_member(self):
        self.assertIs(c.evaluate([cond(999, flags=c.FLAG_OR), true_item()],
                                 snapshot()), c.Verdict.TRUE)

    def test_definite_false_group_beats_unknown_elsewhere(self):
        items = [unknown_item(),
                 cond(72, flags=c.FLAG_OR, param1=OTHER),
                 false_item()]
        self.assertIs(c.evaluate(items, snapshot()), c.Verdict.FALSE)


class VerdictTests(unittest.TestCase):
    def test_truthiness_raises(self):
        for verdict in c.Verdict:
            with self.assertRaises(TypeError):
                bool(verdict)

    def test_identity_comparison_works(self):
        self.assertIs(c.Verdict.TRUE, c.Verdict.TRUE)
        self.assertIsNot(c.Verdict.TRUE, c.Verdict.UNSUPPORTED)


class CoverageTests(unittest.TestCase):
    def test_counts(self):
        items = [true_item(), true_item(), cond(74, param1=0x100),
                 unknown_item()]
        report = c.coverage(items)
        self.assertEqual(report["total"], 4)
        self.assertEqual(report["supported"], 3)
        self.assertEqual(report["unsupported"], 1)
        self.assertEqual(report["by_function"][72], 2)

    def test_empty(self):
        report = c.coverage([])
        self.assertEqual(report["total"], 0)
        self.assertEqual(report["supported"], 0)


class FunctionTableTests(unittest.TestCase):
    def test_supported_codes_have_evaluators(self):
        for code, info in c.FUNCTIONS.items():
            if not info.supported:
                continue
            self.assertTrue(code == 74 or code in c.DEFAULT_REGISTRY, code)

    def test_every_supported_code_has_evidence(self):
        for info in c.FUNCTIONS.values():
            self.assertTrue(info.evidence, info.code)

    def test_function_info_lookup(self):
        self.assertEqual(c.function_info(72).identifier, "is_base_form")
        self.assertIsNone(c.function_info(12345))


if __name__ == "__main__":
    unittest.main()
