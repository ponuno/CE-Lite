#!/usr/bin/env python3
"""Tests for the structural bytecode reader."""
import struct
import unittest

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bytecode


def ins(opcode: int, payload: bytes = b"") -> bytes:
    return struct.pack("<HH", opcode, len(payload)) + payload


def ref_prefix(index: int) -> bytes:
    return struct.pack("<HH", bytecode.OP_REF_PREFIX, index)


class InstructionTest(unittest.TestCase):
    def test_generic_instruction(self):
        data = ins(0x11A3, b"\x03\x00")
        out = list(bytecode.iter_instructions(data))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].opcode, 0x11A3)
        self.assertEqual(out[0].payload, b"\x03\x00")
        self.assertEqual(out[0].offset, 0)
        self.assertEqual(out[0].kind, "command")

    def test_ref_prefix_is_four_bytes(self):
        # ``1c 00 02 00`` is a prefix with a reference index of 2, not an
        # instruction that owns the following bytes.
        data = ref_prefix(2) + ins(0x1002, b"\x02\x00")
        out = list(bytecode.iter_instructions(data))
        self.assertEqual([i.opcode for i in out],
                         [bytecode.OP_REF_PREFIX, 0x1002])
        self.assertEqual(out[0].payload, b"\x02\x00")
        self.assertEqual(out[0].name, "ref_prefix")
        self.assertEqual(out[1].offset, 4)

    def test_begin_header_and_body(self):
        header = struct.pack("<HI", 3, 12) + struct.pack("<H", 1)
        data = (ins(bytecode.OP_BEGIN, header)
                + ins(bytecode.OP_SET, b"x")
                + ins(bytecode.OP_END))
        out = list(bytecode.iter_instructions(data))
        self.assertEqual([i.opcode for i in out],
                         [bytecode.OP_BEGIN, bytecode.OP_SET,
                          bytecode.OP_END])
        self.assertEqual(bytecode.block_events(data), [(3, 12)])

    def test_if_line(self):
        payload = struct.pack("<HH", 7, 4) + b"expr"
        out = list(bytecode.iter_instructions(ins(bytecode.OP_IF, payload)))
        self.assertEqual(out[0].line, 7)

    def test_empty_script(self):
        self.assertEqual(list(bytecode.iter_instructions(b"")), [])

    def test_truncated_raises(self):
        with self.assertRaises(bytecode.BytecodeError):
            list(bytecode.iter_instructions(b"\x16\x00\x10\x00\x01"))
        with self.assertRaises(bytecode.BytecodeError):
            list(bytecode.iter_instructions(b"\x1c\x00"))


class CountTest(unittest.TestCase):
    def test_control_counts(self):
        data = (ins(bytecode.OP_IF, struct.pack("<HH", 1, 0))
                + ins(bytecode.OP_ELSEIF, struct.pack("<HH", 2, 0))
                + ins(bytecode.OP_ELSE, b"\0\0")
                + ins(bytecode.OP_ENDIF)
                + ins(bytecode.OP_SET, b"x"))
        counts = bytecode.count_control(data)
        self.assertEqual(counts["if"], 1)
        self.assertEqual(counts["elseif"], 1)
        self.assertEqual(counts["else"], 1)
        self.assertEqual(counts["endif"], 1)
        self.assertEqual(counts["set"], 1)

    def test_opcode_histogram(self):
        data = ins(0x1000) + ins(0x1000) + ins(0x1001)
        hist = bytecode.opcode_histogram(data)
        self.assertEqual(hist[0x1000], 2)
        self.assertEqual(hist[0x1001], 1)


if __name__ == "__main__":
    unittest.main()
