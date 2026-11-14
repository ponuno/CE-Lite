#!/usr/bin/env python3
"""Reading a compiled FNV script unit (``SCDA``) structurally.

The bytecode is a sequence of ``u16 opcode, u16 payload_length, payload``
records, with two exceptions that the data pins down:

* ``0x001C`` is a fixed four-byte "the next command runs on this reference"
  prefix: ``u16 opcode, u16 reference_index``.  Treating its reference index as
  a length desynchronises the whole stream (it was what made the first version
  of this reader lose 99% of the file), so it is handled before the generic
  case.
* A ``0x0010`` begin-block's payload is its *header* and the block body follows
  the payload.  A linear walk therefore enters the body naturally.

The control opcodes below are named from evidence, not from a table: in every
script that has source, the number and order of these instructions match the
``if``/``elseif``/``else``/``endif``/``set``/``begin``/``end`` keywords in the
source.  ``tools/gameref/audit.py`` checks that correspondence over the whole
corpus and refuses to run a unit whose counts disagree.

What this module does *not* do is decode command arguments.  Their encoding is
declared per command (``SetAV`` writes a raw actor-value index, ``AddItem``
writes a typed reference), and no permissively licensed table exists.  The
runtime executes the source-derived tree instead; this reader is the check on
it, and the source of the coverage report (which opcodes actually appear).
"""
from __future__ import annotations

import struct
from collections import Counter
from dataclasses import dataclass

# Control opcodes, confirmed by source/bytecode correspondence.
OP_BEGIN = 0x0010
OP_END = 0x0011
OP_SET = 0x0015
OP_IF = 0x0016
OP_ELSE = 0x0017
OP_ELSEIF = 0x0018
OP_ENDIF = 0x0019
OP_RETURN = 0x001D
OP_END_SCRIPT = 0x001E
OP_REF_PREFIX = 0x001C

CONTROL_NAMES = {
    OP_BEGIN: "begin",
    OP_END: "end",
    OP_SET: "set",
    OP_IF: "if",
    OP_ELSE: "else",
    OP_ELSEIF: "elseif",
    OP_ENDIF: "endif",
    OP_RETURN: "return",
    OP_END_SCRIPT: "end_script",
    OP_REF_PREFIX: "ref_prefix",
}


@dataclass(slots=True)
class Instruction:
    opcode: int
    payload: bytes
    offset: int
    raw: bytes

    @property
    def name(self) -> str | None:
        return CONTROL_NAMES.get(self.opcode)

    @property
    def kind(self) -> str:
        if self.opcode in CONTROL_NAMES:
            return "control"
        return "command" if self.opcode >= 0x1000 else "small"

    @property
    def line(self) -> int | None:
        """Source line for if/elseif payloads (u16 line, u16 expr length)."""
        if self.opcode in (OP_IF, OP_ELSEIF) and len(self.payload) >= 4:
            return struct.unpack_from("<H", self.payload, 0)[0]
        return None


class BytecodeError(Exception):
    pass


def iter_instructions(compiled: bytes):
    """Yield every instruction, or raise if the stream does not parse.

    A stream that ends mid-instruction is damaged; the caller must treat the
    unit as undecodable rather than executing the prefix.
    """
    pos = 0
    n = len(compiled)
    while pos < n:
        if pos + 4 > n:
            raise BytecodeError(f"truncated instruction at {pos}")
        opcode, length = struct.unpack_from("<HH", compiled, pos)
        if opcode == OP_REF_PREFIX:
            if pos + 4 > n:
                raise BytecodeError(f"truncated ref prefix at {pos}")
            yield Instruction(opcode, compiled[pos + 2:pos + 4], pos,
                              compiled[pos:pos + 4])
            pos += 4
            continue
        start = pos + 4
        end = start + length
        if end > n:
            raise BytecodeError(
                f"instruction 0x{opcode:04X} at {pos} claims {length} bytes, "
                f"{n - start} remain")
        yield Instruction(opcode, compiled[start:end], pos, compiled[pos:end])
        pos = end


CONTROL_COUNTS = {
    "begin": OP_BEGIN,
    "end": OP_END,
    "set": OP_SET,
    "if": OP_IF,
    "else": OP_ELSE,
    "elseif": OP_ELSEIF,
    "endif": OP_ENDIF,
}


def count_control(compiled: bytes) -> Counter:
    counts = Counter()
    for ins in iter_instructions(compiled):
        name = CONTROL_NAMES.get(ins.opcode)
        if name is not None:
            counts[name] += 1
        counts[f"opcode_0x{ins.opcode:04X}"] += 1
    return counts


def opcode_histogram(compiled: bytes) -> Counter:
    return Counter(ins.opcode for ins in iter_instructions(compiled))


def block_events(compiled: bytes) -> list[tuple[int, int]]:
    """Return ``(event_type, body_size)`` for every begin-block in a unit."""
    out = []
    for ins in iter_instructions(compiled):
        if ins.opcode != OP_BEGIN or len(ins.payload) < 6:
            continue
        event, size = struct.unpack_from("<HI", ins.payload, 0)
        out.append((event, size))
    return out
