#!/usr/bin/env python3
"""Tests for script source parsing: statements, expressions, fragments."""
import unittest

import script_source as ss


def parse(text):
    return ss.parse_source(text)


def frag(text):
    return ss.parse_fragment(text)


class HeaderTest(unittest.TestCase):
    def test_name_and_variables(self):
        s = parse("scn MyScript\n\nshort a\nint b\nfloat c\nref d\n")
        self.assertEqual(s.name, "MyScript")
        self.assertEqual(s.variables,
                         [("a", "short"), ("b", "int"), ("c", "float"),
                          ("d", "ref")])
        self.assertEqual(s.diagnostics, [])

    def test_script_name_may_start_with_a_digit(self):
        s = parse("Scn\t12GaCoinShotScript\nbegin OnAdd\nend\n")
        self.assertEqual(s.name, "12GaCoinShotScript")
        self.assertEqual(s.diagnostics, [])


class StatementTest(unittest.TestCase):
    def test_set_and_call(self):
        s = frag("Set VMS16b.bPowderGangAttacking to 1\n"
                 "SetObjectiveDisplayed VMS16b 10 1\n")
        body = s.blocks[0].body
        self.assertEqual(body[0]["op"], "set")
        self.assertEqual(body[0]["target"],
                         {"t": "member", "base": "VMS16b",
                          "name": "bPowderGangAttacking"})
        self.assertEqual(body[0]["value"], {"t": "int", "value": 1, "text": "1"})
        self.assertEqual(body[1]["op"], "expr")
        call = body[1]["value"]
        self.assertEqual(call["t"], "call")
        self.assertEqual(call["name"], "SetObjectiveDisplayed")
        self.assertEqual(len(call["args"]), 3)
        self.assertEqual(call["args"][1], {"t": "int", "value": 10,
                                           "text": "10"})

    def test_if_elseif_else(self):
        s = frag(
            "if a == 1\n"
            "  set x to 1\n"
            "elseif a == 2\n"
            "  set x to 2\n"
            "else\n"
            "  set x to 3\n"
            "endif\n")
        node = s.blocks[0].body[0]
        self.assertEqual(node["op"], "if")
        self.assertEqual(len(node["elseif"]), 1)
        self.assertEqual(len(node["else"]), 1)
        self.assertEqual(s.diagnostics, [])

    def test_empty_else_is_kept_distinct_from_no_else(self):
        s = frag("if a\nelse\nendif\nif b\nendif\n")
        first, second = s.blocks[0].body
        self.assertEqual(first["else"], [])
        self.assertIsNone(second["else"])

    def test_else_if_on_one_line(self):
        s = frag("if a == 1\nset x to 1\nElse if b == 2\nset x to 2\nendif\n")
        node = s.blocks[0].body[0]
        self.assertEqual(len(node["elseif"]), 1)
        self.assertEqual(s.diagnostics, [])

    def test_commas_between_arguments(self):
        s = frag("StartConversation Player, Greeting\n")
        call = s.blocks[0].body[0]["value"]
        self.assertEqual(len(call["args"]), 2)
        self.assertEqual(s.diagnostics, [])

    def test_negative_literal_argument(self):
        s = frag("AddItem Stimpak -5\n")
        call = s.blocks[0].body[0]["value"]
        self.assertEqual(len(call["args"]), 2)
        self.assertEqual(call["args"][1]["t"], "unary")
        self.assertEqual(s.diagnostics, [])

    def test_multiplication_is_not_an_argument_start(self):
        s = frag("set x to (1 + (GetRandomPercent * (4) / 100))\n")
        value = s.blocks[0].body[0]["value"]
        self.assertEqual(value["t"], "binary")
        self.assertEqual(value["op"], "+")
        self.assertEqual(s.diagnostics, [])

    def test_lone_star_argument(self):
        s = frag("ApplyImageSpaceModifier SomeFX *\n")
        call = s.blocks[0].body[0]["value"]
        self.assertEqual(call["args"][1], {"t": "ident", "name": "*"})
        self.assertEqual(s.diagnostics, [])


class ExpressionTest(unittest.TestCase):
    def test_precedence(self):
        s = frag("if a + b * c > d && e == 0\nendif\n")
        cond = s.blocks[0].body[0]["cond"]
        self.assertEqual(cond["op"], "&&")
        self.assertEqual(cond["left"]["op"], ">")
        self.assertEqual(cond["left"]["left"]["op"], "+")
        self.assertEqual(cond["left"]["left"]["right"]["op"], "*")
        self.assertEqual(cond["right"]["op"], "==")

    def test_parentheses(self):
        s = frag("if (a + b) * c\nendif\n")
        cond = s.blocks[0].body[0]["cond"]
        self.assertEqual(cond["op"], "*")
        self.assertEqual(cond["left"]["op"], "+")

    def test_member_call_with_argument(self):
        s = frag("if Player.GetItemCount NVHealingPowder >= 2\nendif\n")
        cond = s.blocks[0].body[0]["cond"]
        call = cond["left"]
        self.assertEqual(call["t"], "call")
        self.assertEqual(call["name"], "GetItemCount")
        self.assertEqual(call["recv"], {"t": "ident", "name": "Player"})
        self.assertEqual(len(call["args"]), 1)

    def test_member_identifier_may_start_with_digit(self):
        s = frag("if REPCONHQFreeform.1stFloorAlarm == 1\nendif\n")
        cond = s.blocks[0].body[0]["cond"]
        self.assertEqual(cond["left"],
                         {"t": "member", "base": "REPCONHQFreeform",
                          "name": "1stFloorAlarm"})

    def test_call_returns_value(self):
        s = frag("if GetObjectiveDisplayed VMS16b 45 == 0\nendif\n")
        cond = s.blocks[0].body[0]["cond"]
        self.assertEqual(cond["left"]["t"], "call")
        self.assertEqual(len(cond["left"]["args"]), 2)


class DiagnosticsTest(unittest.TestCase):
    def test_malformed_source_is_reported_not_raised(self):
        s = frag("set x\nif (a\nset y to 1\n")
        self.assertTrue(s.diagnostics)

    def test_unknown_top_level_is_reported(self):
        s = parse("nonsense here\n")
        self.assertTrue(s.diagnostics)

    def test_elseif_after_endif_is_a_source_error(self):
        s = frag("if a\nset x to 1\nendif\nelseif b\nset x to 2\nendif\n")
        self.assertTrue(s.diagnostics)

    def test_current_loop_is_complete(self):
        s = frag("while a < 5\nset a to a + 1\nendwhile\n")
        self.assertEqual(s.blocks[0].body[0]["op"], "while")
        self.assertEqual(s.diagnostics, [])


class PrinterTest(unittest.TestCase):
    def test_counts(self):
        s = frag("set a to 1\nif b\nset a to 2\nelseif c\nset a to 3\n"
                 "else\nset a to 4\nendif\n")
        counts = ss.count_nodes(s.blocks[0].body)
        self.assertEqual(counts["set"], 4)
        self.assertEqual(counts["if"], 1)
        self.assertEqual(counts["elseif"], 1)
        self.assertEqual(counts["else"], 1)

    def test_print_roundtrip_contains_operators(self):
        s = frag("if a == 1 && b > 2\nset x to a + b\nendif\n")
        text = ss.print_statements(s.blocks[0].body)
        self.assertIn("a == 1", text)
        self.assertIn("&&", text)
        self.assertIn("a + b", text)


if __name__ == "__main__":
    unittest.main()
