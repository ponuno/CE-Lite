#!/usr/bin/env python3
"""Tests for the ESM reader: groups, compression, subrecords, group labels."""
import os
import struct
import tempfile
import unittest
import zlib

import esm


def sub(sig: bytes, payload: bytes) -> bytes:
    if len(payload) > 0xFFFF:
        # XXXX carries the real length; the subrecord's own size field is
        # meaningless and is written as zero.
        return (struct.pack("<4sH", b"XXXX", 4) + struct.pack("<I", len(payload))
                + struct.pack("<4sH", sig, 0) + payload)
    return struct.pack("<4sH", sig, len(payload)) + payload


def record(sig: bytes, form_id: int, body: bytes, flags: int = 0) -> bytes:
    return struct.pack("<4sIIIIHH", sig, len(body), flags, form_id,
                       0, 0, 0) + body


def group(label: bytes, gtype: int, children: bytes) -> bytes:
    size = 24 + len(children)
    return (struct.pack("<4sI4sHH", b"GRUP", size, label, gtype, 0)
            + b"\0" * 8 + children)


class EsmReaderTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "test.esm")

    def tearDown(self):
        self.dir.cleanup()

    def write(self, data: bytes) -> str:
        with open(self.path, "wb") as f:
            f.write(data)
        return self.path

    def test_reads_records_in_groups_with_labels(self):
        topics = group(struct.pack("<I", 0x100), 7,
                       record(b"INFO", 0x200,
                              sub(b"NAM1", b"hello\0")))
        data = (record(b"TES4", 0, b"") + group(b"DIAL", 0,
                record(b"DIAL", 0x100, sub(b"EDID", b"TestTopic\0"))
                + topics))
        self.write(data)
        records = list(esm.iter_records(self.path))
        self.assertEqual([r.signature for r in records], ["TES4", "DIAL", "INFO"])
        info = records[2]
        self.assertEqual(info.group_type, 7)
        self.assertEqual(struct.unpack("<I", info.group)[0], 0x100)

    def test_subrecord_roundtrip_and_xxxx(self):
        big = b"x" * 70000
        body = sub(b"EDID", b"abc\0") + sub(b"SCTX", big)
        self.write(record(b"TEST", 1, body))
        rec = next(esm.iter_records(self.path))
        subs = dict(rec.subrecords)
        self.assertEqual(subs[b"EDID"], b"abc\0")
        self.assertEqual(subs[b"SCTX"], big)
        self.assertEqual(len(subs[b"SCTX"]), 70000)

    def test_compressed_record_is_inflated(self):
        body = sub(b"EDID", b"compressed\0")
        compressed = struct.pack("<I", len(body)) + zlib.compress(body)
        self.write(record(b"TEST", 2, compressed,
                          flags=esm.FLAG_COMPRESSED))
        rec = next(esm.iter_records(self.path))
        self.assertEqual(dict(rec.subrecords)[b"EDID"], b"compressed\0")

    def test_corrupt_compressed_record_is_reported_not_hidden(self):
        body = struct.pack("<I", 100) + b"not zlib"
        self.write(record(b"TEST", 3, body, flags=esm.FLAG_COMPRESSED))
        errors = []
        records = list(esm.iter_records(
            self.path, on_error=lambda rec, err: errors.append((rec, str(err)))))
        self.assertEqual(records, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("zlib", errors[0][1])

    def test_group_size_counts_its_own_header(self):
        # One record inside a group: walking must land exactly at the end.
        inner = record(b"TEST", 4, sub(b"EDID", b"inner\0"))
        data = record(b"TES4", 0, b"") + group(b"TEST", 0, inner)
        self.write(data)
        self.assertEqual(len(list(esm.iter_records(self.path))), 2)

    def test_signature_filter(self):
        data = (record(b"TES4", 0, b"")
                + record(b"QTST", 1, sub(b"EDID", b"q\0"))
                + record(b"OTHR", 2, sub(b"EDID", b"o\0")))
        self.write(data)
        recs = list(esm.iter_records(self.path, {"QTST"}))
        self.assertEqual([r.signature for r in recs], ["QTST"])

    def test_cstring(self):
        self.assertEqual(esm.cstring(b"hello\0world"), "hello")
        self.assertEqual(esm.cstring(b"no-nul"), "no-nul")


if __name__ == "__main__":
    unittest.main()
