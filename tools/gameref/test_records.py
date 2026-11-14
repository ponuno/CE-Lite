#!/usr/bin/env python3
"""Tests for the QUST/INFO decoders.  Synthetic records, no game files."""
import struct
import unittest

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import records
from esm import Record


def sub(sig: bytes, payload: bytes) -> bytes:
    return struct.pack("<4sH", sig, len(payload)) + payload


def rec(signature: str, form_id: int, subs, group=b"", group_type=0) -> Record:
    return Record(signature, form_id, 0, b"".join(subs), group, group_type)


def ctda(function=72, value=1.0, param1=0, param2=0, flags=0,
         run_on=0, ref=0) -> bytes:
    return struct.pack("<B3xfH2xIIiI", flags, value, function, param1, param2,
                       run_on, ref)


def script(chr_refs=1, variables=0, source=b"", code=b"", refs=()):
    out = [sub(b"SCHR", struct.pack("<IIIIHH", 0, chr_refs, len(code),
                                   variables, 0, 1))]
    if code:
        out.append(sub(b"SCDA", code))
    if source:
        out.append(sub(b"SCTX", source))
    for ref in refs:
        out.append(sub(b"SCRO", struct.pack("<I", ref)))
    return out


class QuestTest(unittest.TestCase):
    def test_stages_objectives_and_fragments(self):
        subs = [
            sub(b"EDID", b"VCG03\0"),
            sub(b"FULL", b"By a Campfire on the Trail\0"),
            sub(b"DATA", bytes([1, 55, 0, 0, 0, 0, 0, 0])),
            sub(b"SCRI", struct.pack("<I", 0x100)),
            # stage 10 with a fragment
            sub(b"INDX", struct.pack("<H", 10)),
            sub(b"QSDT", b"\x00"),
            *script(chr_refs=1, source=b"SetStage VCG03 10\n", code=b"\x39\x10",
                    refs=(0x200,)),
            # stage 255, completes the quest
            sub(b"INDX", struct.pack("<H", 255)),
            sub(b"QSDT", b"\x01"),
            *script(source=b"StopQuest VCG03\n"),
            # objectives
            sub(b"QOBJ", struct.pack("<I", 10)),
            sub(b"NNAM", b"Find a Broc Flower and a Xander Root.\0"),
            sub(b"QSTA", struct.pack("<II", 0x300, 0x1234)),
            sub(b"CTDA", ctda(function=79, value=1.0, param1=0x300)),
            sub(b"QOBJ", struct.pack("<I", 20)),
            sub(b"NNAM", b"Bring them to Sunny.\0"),
        ]
        q = records._parse_quest(rec("QUST", 0x10, subs))
        self.assertEqual(q.edid, "VCG03")
        self.assertEqual(q.name, "By a Campfire on the Trail")
        self.assertEqual(q.flags, 1)
        self.assertEqual(q.priority, 55)
        self.assertEqual(q.script_form_id, 0x100)
        self.assertEqual(len(q.stages), 2)
        self.assertEqual([s.index for s in q.stages], [10, 255])
        self.assertTrue(q.stages[1].completes_quest)
        self.assertFalse(q.stages[0].completes_quest)
        self.assertEqual(q.stages[0].script.source, "SetStage VCG03 10\n")
        self.assertEqual(q.stages[0].script.refs, [0x200])
        self.assertEqual(q.stages[1].script.source, "StopQuest VCG03\n")
        self.assertEqual(len(q.objectives), 2)
        self.assertEqual(q.objectives[0].text,
                         "Find a Broc Flower and a Xander Root.")
        self.assertEqual(q.objectives[0].targets, [0x300])
        self.assertEqual(len(q.objectives[0].conditions), 1)
        self.assertEqual(q.objectives[0].conditions[0].function, 79)

    def test_objective_boundary_flushes_stage_fragment(self):
        subs = [
            sub(b"EDID", b"Q\0"),
            sub(b"INDX", struct.pack("<H", 5)),
            sub(b"QSDT", b"\x00"),
            *script(source=b"SetStage Q 5\n"),
            sub(b"QOBJ", struct.pack("<I", 1)),
            sub(b"NNAM", b"Objective\0"),
        ]
        q = records._parse_quest(rec("QUST", 1, subs))
        self.assertEqual(len(q.stages), 1)
        self.assertIsNotNone(q.stages[0].script)
        self.assertEqual(q.stages[0].script.source, "SetStage Q 5\n")


class InfoTest(unittest.TestCase):
    def test_responses_links_and_two_script_slots(self):
        subs = [
            sub(b"DATA", bytes([0, 0, 1, 0])),
            sub(b"QSTI", struct.pack("<I", 0x500)),
            sub(b"TRDT", struct.pack("<III", 0, 50, 0) + b"\x01" + b"\0" * 11),
            sub(b"NAM1", b"First line.\0"),
            sub(b"TRDT", struct.pack("<III", 0, 50, 0) + b"\x02" + b"\0" * 11),
            sub(b"NAM1", b"Second line.\0"),
            sub(b"CTDA", ctda(function=72, param1=0x600)),
            sub(b"TCLT", struct.pack("<I", 0x700)),
            sub(b"SCHR", struct.pack("<IIIIHH", 0, 1, 4, 0, 0, 1)),
            sub(b"SCDA", b"\x15\x00\x00\x00"),
            sub(b"SCTX", b"CompleteQuest VCG02\n"),
            sub(b"SCRO", struct.pack("<I", 0x800)),
            sub(b"NEXT", b""),
            sub(b"SCHR", struct.pack("<IIIIHH", 0, 1, 4, 0, 0, 1)),
            sub(b"SCDA", b"\x39\x10\x00\x00"),
            sub(b"SCTX", b"SetStage VCG03 10\n"),
            sub(b"SCRO", struct.pack("<I", 0x900)),
            sub(b"ANAM", struct.pack("<I", 0xA00)),
        ]
        info = records._parse_info(rec("INFO", 0x42, subs,
                                       group=struct.pack("<I", 0x15D97A),
                                       group_type=7))
        self.assertEqual(info.topic, 0x15D97A)
        self.assertEqual(info.quests, [0x500])
        self.assertEqual([r.text for r in info.responses],
                         ["First line.", "Second line."])
        self.assertEqual(info.responses[1].response_number, 2)
        self.assertEqual(info.links, [0x700])
        self.assertEqual(len(info.conditions), 1)
        self.assertEqual(info.begin_script.source, "CompleteQuest VCG02\n")
        self.assertEqual(info.begin_script.refs, [0x800])
        self.assertEqual(info.end_script.source, "SetStage VCG03 10\n")
        self.assertEqual(info.end_script.refs, [0x900])
        self.assertEqual(info.speaker, 0xA00)

    def test_malformed_condition_is_skipped(self):
        subs = [sub(b"QSTI", struct.pack("<I", 1)), sub(b"CTDA", b"\0" * 10)]
        info = records._parse_info(rec("INFO", 1, subs))
        self.assertEqual(info.conditions, [])


class ScriptUnitTest(unittest.TestCase):
    def test_header_fields_and_variables(self):
        subs = [
            sub(b"SCHR", struct.pack("<IIIIHH", 0, 6, 180, 3, 1, 1)),
            sub(b"SCDA", b"\x1d\0\0\0"),
            sub(b"SCTX", b"scn X\nshort a\nshort b\n"),
            sub(b"SLSD", struct.pack("<I", 1) + b"\0" * 20),
            sub(b"SCVR", b"a\0"),
            sub(b"SLSD", struct.pack("<I", 3) + b"\0" * 20),
            sub(b"SCVR", b"b\0"),
        ]
        unit = records._script_from_subrecords(
            list(rec("SCPT", 1, subs).subrecords))
        self.assertEqual(unit.header.ref_count, 6)
        self.assertEqual(unit.header.compiled_size, 180)
        self.assertEqual(unit.header.variable_count, 3)
        self.assertTrue(unit.has_code)
        self.assertTrue(unit.has_source)
        self.assertEqual(unit.variables, [(1, "a"), (3, "b")])
        self.assertEqual(unit.variable_name(3), "b")
        self.assertIsNone(unit.variable_name(2))


if __name__ == "__main__":
    unittest.main()
