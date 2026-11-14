#!/usr/bin/env python3
"""Tests for the source-to-IR compiler and its links to the C registry."""
import os
import re
import struct
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import commands
import pack
from records import FormInfo, Quest, ScriptUnit

HERE = os.path.dirname(os.path.abspath(__file__))
IR_HEADER = os.path.join(HERE, "..", "..", "platform", "fnvload", "script_ir.h")


class FakeIndex:
    def __init__(self, forms, quests):
        self.forms = forms
        self.quests = quests
        self.voice_types = {}
        self.base_forms = {}


def make_index():
    forms = {
        0x1000: FormInfo(0x1000, "QUST", "TESTQ", "Test Quest"),
        0x2000: FormInfo(0x2000, "MISC", "TestItem", "Test Item"),
        0x3000: FormInfo(0x3000, "REFR", "TestRef", "Test Ref"),
    }
    quest = Quest(0x1000, edid="TESTQ", name="Test Quest")
    quest.script = ScriptUnit(variables=[(1, "flag"), (3, "count")])
    quests = {0x1000: quest}
    index = FakeIndex(forms, quests)
    return index, quest


class RegistryTest(unittest.TestCase):
    def test_table_is_non_empty_and_unique(self):
        self.assertGreater(len(commands.ENTRIES), 50)
        names = [name.lower() for _enum, name, _lo, _hi in commands.ENTRIES]
        self.assertEqual(len(names), len(set(names)))
        for _enum, _name, lo, hi in commands.ENTRIES:
            self.assertLessEqual(lo, hi)

    def test_lookup_is_case_insensitive(self):
        self.assertEqual(commands.arity("setstage"), 2)
        self.assertEqual(commands.arity("SETSTAGE"), 2)
        self.assertIsNone(commands.arity("NotACommand"))

    def test_command_ids_match_table_order(self):
        for index, (_enum, name, _lo, _hi) in enumerate(commands.ENTRIES):
            self.assertEqual(commands.command_id(name), index)

    def test_ir_constants_match_the_c_header(self):
        with open(IR_HEADER, "r", encoding="utf-8") as f:
            text = f.read()
        opcodes = {}
        for match in re.finditer(r"\bSCRIPT_OP_([A-Z_]+) = (\d+)", text):
            opcodes[match.group(1)] = int(match.group(2))
        for name in ("HALT", "PUSH_INT", "PUSH_FLOAT", "PUSH_STRING",
                     "PUSH_FORM", "PUSH_SELF", "LOAD", "LOAD_MEMBER", "CALL",
                     "BINARY", "UNARY", "STORE", "STORE_MEMBER", "POP",
                     "JUMP_IF_ZERO", "JUMP", "RETURN"):
            self.assertEqual(opcodes[name], getattr(pack, "OP_" + name))

        binops = {}
        for match in re.finditer(r"\bSCRIPT_BINOP_([A-Z_]+) = (\d+)", text):
            binops[match.group(1)] = int(match.group(2))
        names = {"+": "ADD", "-": "SUB", "*": "MUL", "/": "DIV", "%": "MOD",
                 "==": "EQ", "!=": "NE", ">": "GT", ">=": "GE", "<": "LT",
                 "<=": "LE", "&&": "AND", "||": "OR"}
        for symbol, value in pack.BINOPS.items():
            self.assertEqual(binops[names[symbol]], value, symbol)
        self.assertEqual(binops["NEG"], pack.NEG)


class CompileTest(unittest.TestCase):
    def setUp(self):
        self.index, self.quest = make_index()
        self.tables = pack.Tables()
        self.compiler = pack.Compiler(self.index, self.tables)

    def compile(self, source, variables=((1, "flag"), (3, "count"))):
        unit = ScriptUnit(source=source, variables=list(variables))
        return self.compiler.compile_unit(1, "TESTQ:test", "TESTQ", unit,
                                          self.quest, fragment=True)

    def test_set_stage(self):
        result = self.compile("SetStage TESTQ 10\n")
        self.assertTrue(result.runnable, result.reason)
        code = result.code
        self.assertEqual(code[0], pack.OP_PUSH_FORM)
        self.assertEqual(struct.unpack_from("<I", code, 1)[0], 0x1000)
        # PUSH_INT 10 after the 5-byte PUSH_FORM
        self.assertEqual(code[5], pack.OP_PUSH_INT)
        self.assertEqual(struct.unpack_from("<i", code, 6)[0], 10)
        call = 10
        self.assertEqual(code[call], pack.OP_CALL)
        command, argc, flags = struct.unpack_from("<HBB", code, call + 1)
        self.assertEqual(command, commands.command_id("SetStage"))
        self.assertEqual(argc, 2)
        self.assertEqual(flags, 0)
        self.assertEqual(code[-1], pack.OP_HALT)

    def test_member_variable_roundtrip(self):
        result = self.compile("set TESTQ.flag to 1\n")
        self.assertTrue(result.runnable, result.reason)
        code = result.code
        self.assertEqual(code[0], pack.OP_PUSH_INT)
        self.assertEqual(code[5], pack.OP_STORE_MEMBER)
        form, var = struct.unpack_from("<IH", code, 6)
        self.assertEqual(form, 0x1000)
        self.assertEqual(var, 1)

    def test_local_variable(self):
        result = self.compile("set flag to 2\nif flag == 2\nset count to 3\n"
                              "endif\n")
        self.assertTrue(result.runnable, result.reason)
        self.assertIn(pack.OP_STORE, result.code)
        self.assertIn(pack.OP_JUMP_IF_ZERO, result.code)

    def test_condition_with_function(self):
        result = self.compile("if GetItemCount TestItem >= 2\nset flag to 1\n"
                              "endif\n")
        self.assertTrue(result.runnable, result.reason)
        self.assertIn(pack.OP_CALL, result.code)
        self.assertIn(pack.OP_JUMP_IF_ZERO, result.code)

    def test_unsupported_command_is_refused(self):
        result = self.compile("NoSuchCommand TestRef\n")
        self.assertFalse(result.runnable)
        self.assertIn("not implemented", result.reason)

    def test_unresolved_identifier_is_refused(self):
        result = self.compile("SetStage NoSuchQuest 10\n")
        self.assertFalse(result.runnable)
        self.assertIn("unresolved", result.reason)

    def test_wrong_argument_count_is_refused(self):
        result = self.compile("SetStage TESTQ\n")
        self.assertFalse(result.runnable)
        self.assertIn("takes", result.reason)

    def test_actor_value_name_becomes_index(self):
        result = self.compile("SetAV Aggression 2\n")
        self.assertTrue(result.runnable, result.reason)
        # PUSH_INT <index of Aggression (0)>, PUSH_INT 2, CALL, POP
        self.assertEqual(result.code[0], pack.OP_PUSH_INT)
        self.assertEqual(struct.unpack_from("<i", result.code, 1)[0], 0)

    def test_string_table_interning(self):
        a = self.tables.string("same")
        b = self.tables.string("same")
        c = self.tables.string("other")
        self.assertEqual(a, b)
        self.assertNotEqual(a, c)

    def test_while_compiles(self):
        result = self.compile("while flag < 3\nset flag to flag + 1\n"
                              "endwhile\n")
        self.assertTrue(result.runnable, result.reason)
        self.assertEqual(result.code.count(pack.OP_JUMP), 1)
        self.assertIn(pack.OP_JUMP_IF_ZERO, result.code)


if __name__ == "__main__":
    unittest.main()
