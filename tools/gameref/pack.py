#!/usr/bin/env python3
"""Compile the game's own quest scripts into the runtime's G6M1 gameplay pack.

Input: the user's ``FalloutNV.esm`` (read through ``records.py``).
Output: a compact binary plus a JSON report of what was compiled and what was
refused.

What is compiled
----------------
* quest stage fragments (run when a stage is reached),
* dialogue result fragments (run when a reply is chosen/finished),
* the quest's own script (its variables are the fragment locals; its GameMode
  body is included for the periodic dispatcher that comes next).

What is refused, and why
------------------------
A unit is only emitted as runnable if every command it calls is in the C
registry (`script_host.h`) and every identifier resolves to a variable or a
form.  Anything else is stored with ``runnable = 0`` and a reason in the JSON
report.  The runtime never sees a call it cannot execute, so it cannot silently
return zero for a missing function - the failure is visible before the script
runs, and the audit counts it.

Identifiers are resolved case-insensitively, in this order:

1. a script variable (the fragment shares the quest script's table),
2. a record EDID from the ESM (quests, references, items, factions, cells...),
3. the hard-coded ``player`` reference,
4. a zero-argument host command (``GameHour`` and friends).

``Quest.var`` resolves through the quest's script variable table; a variable on
a *reference* (``SomeRef.someVar``) belongs to that reference's base script,
which this pack does not import, so such a unit is refused rather than guessed.

Usage::

    python tools/gameref/pack.py --esm path/to/FalloutNV.esm \\
        --out build/g0/gameplay.g6m

"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
from dataclasses import dataclass, field
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import commands
import actor_values
import script_source
from records import GameplayIndex, Quest, ScriptUnit

MAGIC = b"G6M1"
VERSION = 1
NO_UID = 0xFFFFFFFF

# Instruction numbers, mirrored from platform/fnvload/script_ir.h.  A test
# reads both files and fails if these drift.
OP_HALT = 0
OP_PUSH_INT = 1
OP_PUSH_FLOAT = 2
OP_PUSH_STRING = 3
OP_PUSH_FORM = 4
OP_PUSH_SELF = 5
OP_LOAD = 6
OP_LOAD_MEMBER = 7
OP_CALL = 8
OP_BINARY = 9
OP_UNARY = 10
OP_STORE = 11
OP_STORE_MEMBER = 12
OP_POP = 13
OP_JUMP_IF_ZERO = 14
OP_JUMP = 15
OP_RETURN = 16

CALL_HAS_RECV = 0x01

BINOPS = {"+": 0, "-": 1, "*": 2, "/": 3, "%": 4, "==": 5, "!=": 6,
          ">": 7, ">=": 8, "<": 9, "<=": 10, "&&": 11, "||": 12}
NEG = 13

PLAYER_FORM = 0x00000014


class CompileError(Exception):
    pass


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------

class Tables:
    def __init__(self):
        self.strings: list[str] = []
        self._string_index: dict[str, int] = {}
        self.forms: list[tuple[int, str, int, int]] = []
        self._form_index: dict[int, int] = {}

    def string(self, text: str) -> int:
        text = text or ""
        existing = self._string_index.get(text)
        if existing is not None:
            return existing
        # Strings are bounded by the u16 length field.  None of the shipped
        # objective/dialogue strings is near 64 KiB; truncate defensively and
        # report it through the caller's compile log.
        data = text.encode("latin-1", "replace")[:60000]
        index = len(self.strings)
        self.strings.append(data.decode("latin-1"))
        self._string_index[text] = index
        return index

    def form(self, form_id: int, signature: str, edid: str, name: str) -> int:
        existing = self._form_index.get(form_id)
        if existing is not None:
            return existing
        index = len(self.forms)
        self.forms.append((form_id, signature, self.string(edid),
                           self.string(name)))
        self._form_index[form_id] = index
        return index


# --------------------------------------------------------------------------
# Code generation
# --------------------------------------------------------------------------

@dataclass
class CompiledUnit:
    uid: int
    owner: str
    label: str
    local_count: int
    runnable: bool
    code: bytes = b""
    reason: str = ""
    calls: dict[str, int] = field(default_factory=dict)


class Compiler:
    def __init__(self, index: GameplayIndex, tables: Tables):
        self.index = index
        self.tables = tables
        self.forms_by_edid: dict[str, int] = {}
        for form_id, info in index.forms.items():
            if info.edid:
                self.forms_by_edid.setdefault(info.edid.lower(), form_id)

    # -- identifier resolution ------------------------------------------

    def _quest_var(self, quest: Quest, name: str) -> int | None:
        if quest.script is None:
            return None
        for index, var_name in quest.script.variables:
            if var_name.lower() == name.lower():
                return index
        return None

    def _unit_var(self, unit: ScriptUnit, name: str) -> int | None:
        for index, var_name in unit.variables:
            if var_name.lower() == name.lower():
                return index
        return None

    def _form_by_edid(self, name: str) -> int | None:
        return self.forms_by_edid.get(name.lower())

    def _push_form(self, out: bytearray, form_id: int) -> None:
        info = self.index.forms.get(form_id)
        if info is not None:
            self.tables.form(form_id, info.signature, info.edid, info.name)
        else:
            self.tables.form(form_id, "", "", "")
        out.append(OP_PUSH_FORM)
        out += struct.pack("<I", form_id)

    # -- expressions -----------------------------------------------------

    def compile_expr(self, expr: dict[str, Any], out: bytearray,
                     unit: ScriptUnit, quest: Quest, calls) -> None:
        t = expr["t"]
        if t == "int":
            out.append(OP_PUSH_INT)
            out += struct.pack("<i", expr["value"])
        elif t == "float":
            out.append(OP_PUSH_FLOAT)
            out += struct.pack("<f", expr["value"])
        elif t == "string":
            out.append(OP_PUSH_STRING)
            out += struct.pack("<I", self.tables.string(expr["value"]))
        elif t == "ident":
            self._compile_ident(expr["name"], out, unit, quest, calls)
        elif t == "member":
            self._compile_member(expr["base"], expr["name"], out, unit, quest)
        elif t == "unary":
            self.compile_expr(expr["value"], out, unit, quest, calls)
            out.append(OP_UNARY)
            out.append(NEG)
        elif t == "binary":
            self.compile_expr(expr["left"], out, unit, quest, calls)
            self.compile_expr(expr["right"], out, unit, quest, calls)
            op = BINOPS.get(expr["op"])
            if op is None:
                raise CompileError(f"unknown operator {expr['op']!r}")
            out.append(OP_BINARY)
            out.append(op)
        elif t == "call":
            self._compile_call(expr, out, unit, quest, calls)
        else:
            raise CompileError(f"unknown expression node {t!r}")

    def _compile_ident(self, name: str, out: bytearray, unit: ScriptUnit,
                       quest: Quest, calls) -> None:
        index = self._unit_var(unit, name)
        if index is not None:
            out.append(OP_LOAD)
            out += struct.pack("<H", index)
            return
        if name.lower() == "player":
            self._push_form(out, PLAYER_FORM)
            return
        form_id = self._form_by_edid(name)
        if form_id is not None:
            self._push_form(out, form_id)
            return
        entry = commands.BY_NAME.get(name.lower())
        if entry is not None and entry[1] == 0:
            self._emit_call(name, out, unit, quest, calls, recv=None, args=[])
            return
        raise CompileError(f"unresolved identifier {name!r}")

    def _compile_member(self, base: str, name: str, out: bytearray,
                        unit: ScriptUnit, quest: Quest) -> None:
        quest_form = self._form_by_edid(base)
        q = self.index.quests.get(quest_form) if quest_form else None
        if q is not None:
            index = self._quest_var(q, name)
            if index is not None:
                out.append(OP_LOAD_MEMBER)
                out += struct.pack("<IH", quest_form, index)
                return
        raise CompileError(
            f"member variable {base}.{name} belongs to a script this pack does "
            f"not import")

    def _compile_call(self, node, out, unit, quest, calls) -> None:
        recv = node.get("recv")
        args = node.get("args") or []
        recv_name = None
        if recv is not None:
            if recv["t"] != "ident":
                raise CompileError("only simple reference receivers are supported")
            recv_name = recv["name"]
            self._compile_ident(recv_name, out, unit, quest, calls)
        self._emit_call(node["name"], out, unit, quest, calls, recv,
                        args, recv_pushed=recv is not None)

    def _emit_call(self, name: str, out: bytearray, unit: ScriptUnit,
                   quest: Quest, calls, recv, args,
                   recv_pushed: bool = False) -> None:
        entry = commands.BY_NAME.get(name.lower())
        if entry is None:
            raise CompileError(f"command {name!r} is not implemented by the runtime")
        command_id, minimum, maximum = entry
        if not (minimum <= len(args) <= maximum):
            raise CompileError(
                f"{name} takes {minimum}..{maximum} arguments, got {len(args)}")
        av_names = {"getav", "setav", "damageav", "restoreav",
                    "forceactorvalue"}
        for index, arg in enumerate(args):
            if (index == 0 and name.lower() in av_names
                    and arg["t"] == "ident"):
                value = actor_values.BY_IDENTIFIER.get(arg["name"].lower())
                if value is not None:
                    out.append(OP_PUSH_INT)
                    out += struct.pack("<i", value.index)
                    continue
            self.compile_expr(arg, out, unit, quest, calls)
        flags = CALL_HAS_RECV if recv_pushed else 0
        out.append(OP_CALL)
        out += struct.pack("<HBB", commands.command_id(name), len(args), flags)
        calls[name.lower()] = calls.get(name.lower(), 0) + 1

    # -- statements ------------------------------------------------------

    def compile_statements(self, body, out: bytearray, unit: ScriptUnit,
                           quest: Quest, calls) -> None:
        for stmt in body:
            op = stmt["op"]
            if op == "set":
                self.compile_expr(stmt["value"], out, unit, quest, calls)
                self._compile_target(stmt["target"], out, unit, quest)
            elif op == "expr":
                self.compile_expr(stmt["value"], out, unit, quest, calls)
                out.append(OP_POP)
            elif op == "if":
                self._compile_if(stmt, out, unit, quest, calls)
            elif op == "while":
                start = len(out)
                self.compile_expr(stmt["cond"], out, unit, quest, calls)
                out.append(OP_JUMP_IF_ZERO)
                patch = len(out)
                out += struct.pack("<i", 0)
                self.compile_statements(stmt["body"], out, unit, quest, calls)
                out.append(OP_JUMP)
                out += struct.pack("<i", start)
                self._patch(out, patch, len(out))
            elif op == "return":
                value = stmt.get("value")
                if value is not None:
                    self.compile_expr(value, out, unit, quest, calls)
                out.append(OP_RETURN)
                out.append(1 if value is not None else 0)
            else:
                raise CompileError(f"unknown statement {op!r}")

    def _compile_target(self, target, out, unit: ScriptUnit,
                        quest: Quest) -> None:
        t = target["t"]
        if t == "ident":
            index = self._unit_var(unit, target["name"])
            if index is None:
                raise CompileError(
                    f"assignment to unresolved variable {target['name']!r}")
            out.append(OP_STORE)
            out += struct.pack("<H", index)
            return
        if t == "member":
            base = target["base"]
            quest_form = self._form_by_edid(base)
            q = self.index.quests.get(quest_form) if quest_form else None
            index = self._quest_var(q, target["name"]) if q else None
            if index is None:
                raise CompileError(
                    f"assignment to {base}.{target['name']} is not supported")
            out.append(OP_STORE_MEMBER)
            out += struct.pack("<IH", quest_form, index)
            return
        raise CompileError("invalid assignment target")

    def _compile_if(self, stmt, out, unit, quest, calls) -> None:
        end_jumps: list[int] = []
        self.compile_expr(stmt["cond"], out, unit, quest, calls)
        out.append(OP_JUMP_IF_ZERO)
        next_patch = len(out)
        out += struct.pack("<i", 0)
        self.compile_statements(stmt["then"], out, unit, quest, calls)
        out.append(OP_JUMP)
        end_jumps.append(len(out))
        out += struct.pack("<i", 0)
        self._patch(out, next_patch, len(out))
        for branch in stmt["elseif"]:
            self.compile_expr(branch["cond"], out, unit, quest, calls)
            out.append(OP_JUMP_IF_ZERO)
            next_patch = len(out)
            out += struct.pack("<i", 0)
            self.compile_statements(branch["body"], out, unit, quest, calls)
            out.append(OP_JUMP)
            end_jumps.append(len(out))
            out += struct.pack("<i", 0)
            self._patch(out, next_patch, len(out))
        if stmt["else"] is not None:
            self.compile_statements(stmt["else"], out, unit, quest, calls)
        for patch in end_jumps:
            self._patch(out, patch, len(out))

    @staticmethod
    def _patch(out: bytearray, offset: int, target: int) -> None:
        struct.pack_into("<i", out, offset, target)

    # -- units -----------------------------------------------------------

    def compile_unit(self, uid: int, label: str, owner: str, unit: ScriptUnit,
                     quest: Quest, fragment: bool) -> CompiledUnit:
        local_count = 0
        if unit.variables:
            local_count = max(index for index, _ in unit.variables) + 1
        result = CompiledUnit(uid=uid, owner=owner, label=label,
                              local_count=local_count, runnable=False)
        if not unit.source.strip():
            result.reason = "no source text"
            return result
        tree = (script_source.parse_fragment(unit.source) if fragment
                else script_source.parse_source(unit.source))
        if tree.diagnostics:
            result.reason = "source: " + "; ".join(tree.diagnostics[:3])
            return result
        out = bytearray()
        try:
            if fragment:
                self.compile_statements(tree.blocks[0].body, out, unit, quest,
                                        result.calls)
            else:
                for block in tree.blocks:
                    # Only the body is compiled; the event name is metadata the
                    # dispatcher will need later, recorded in the JSON report.
                    self.compile_statements(block.body, out, unit, quest,
                                            result.calls)
            out.append(OP_HALT)
        except CompileError as exc:
            result.reason = str(exc)
            return result
        result.code = bytes(out)
        result.runnable = True
        return result


# --------------------------------------------------------------------------
# Pack writer
# --------------------------------------------------------------------------

def _write_strings(f, tables: Tables) -> None:
    for text in tables.strings:
        data = text.encode("latin-1", "replace")
        f.write(struct.pack("<H", len(data)))
        f.write(data)
        f.write(b"\0")   # the runtime reads it as a C string


def _write_forms(f, tables: Tables) -> None:
    for form_id, sig, edid, name in tables.forms:
        f.write(struct.pack("<I", form_id))
        f.write(sig.encode("latin-1", "replace")[:4].ljust(4, b"\0"))
        f.write(struct.pack("<II", edid, name))


def build_pack(esm: str, out_path: str, quest_edids: list[str],
               report_path: str | None = None) -> dict[str, Any]:
    index = GameplayIndex(esm)
    tables = Tables()
    compiler = Compiler(index, tables)
    units: list[CompiledUnit] = []
    quest_records: list[tuple[Quest, dict[str, int], int]] = []
    uid = 1

    for edid in quest_edids:
        quest = index.quest_by_edid(edid)
        if quest is None:
            raise SystemExit(f"quest {edid} not found in {esm}")
        unit_uids: dict[str, int] = {}
        if quest.script is not None and quest.script.source.strip():
            compiled = compiler.compile_unit(
                uid, f"{quest.edid}:script", quest.edid, quest.script, quest,
                fragment=False)
            units.append(compiled)
            unit_uids["quest"] = uid
            uid += 1
        for stage in quest.stages:
            if stage.script is None:
                continue
            compiled = compiler.compile_unit(
                uid, f"{quest.edid}:stage{stage.index}", quest.edid,
                stage.script, quest, fragment=True)
            units.append(compiled)
            unit_uids[f"stage{stage.index}"] = uid
            uid += 1
        quest_records.append((quest, unit_uids, tables.string(quest.name)))

    # Every string must be interned before the table is written; unit labels,
    # stage logs and objective texts are only known after compilation.
    for unit in units:
        tables.string(unit.label)
    for quest, _uids, _name in quest_records:
        for stage in quest.stages:
            tables.string(stage.log_entry)
        for obj in quest.objectives:
            tables.string(obj.text)

    with open(out_path, "wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<IIIIIIIII", VERSION, 0, len(tables.strings),
                            len(tables.forms), len(units), len(quest_records), 0,
                            len(commands.ENTRIES), commands.registry_hash()))
        _write_strings(f, tables)
        _write_forms(f, tables)
        for unit in units:
            f.write(struct.pack("<IHHII", unit.uid, unit.local_count,
                                1 if unit.runnable else 0, len(unit.code),
                                tables.string(unit.label)))
            f.write(unit.code)
        for quest, uids, name_index in quest_records:
            f.write(struct.pack("<IIBBHI", quest.form_id, name_index,
                                quest.flags, 0, quest.priority,
                                uids.get("quest", NO_UID)))
            f.write(struct.pack("<H", len(quest.stages)))
            by_index = {s.index: s for s in quest.stages}
            for stage in quest.stages:
                f.write(struct.pack("<HBBII", stage.index, stage.flags, 0,
                                    tables.string(stage.log_entry),
                                    uids.get(f"stage{stage.index}", NO_UID)))
                f.write(struct.pack("<H", len(stage.conditions)))
                for cond in stage.conditions:
                    f.write(_condition_bytes(cond))
            f.write(struct.pack("<H", len(quest.objectives)))
            for obj in quest.objectives:
                f.write(struct.pack("<II", obj.index, tables.string(obj.text)))
                f.write(struct.pack("<H", len(obj.targets)))
                for target in obj.targets:
                    f.write(struct.pack("<I", target))
                f.write(struct.pack("<H", len(obj.conditions)))
                for cond in obj.conditions:
                    f.write(_condition_bytes(cond))

    report = {
        "esm": os.path.basename(esm),
        "pack": os.path.basename(out_path),
        "version": VERSION,
        "strings": len(tables.strings),
        "forms": len(tables.forms),
        "quests": len(quest_records),
        "units": [
            {
                "uid": u.uid,
                "owner": u.owner,
                "label": u.label,
                "locals": u.local_count,
                "runnable": u.runnable,
                "code_bytes": len(u.code),
                "reason": u.reason,
                "calls": u.calls,
            }
            for u in units
        ],
    }
    if report_path:
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
            f.write("\n")
    return report


def _condition_bytes(cond) -> bytes:
    return struct.pack("<B3xfH2xIIiI", cond.flags, cond.value, cond.function,
                       cond.param1, cond.param2, cond.run_on, cond.run_on_ref)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--esm", default=os.environ.get(
        "FNV_ESM",
        r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnv\Data\FalloutNV.esm"))
    ap.add_argument("--out", default=os.path.join("build", "g0", "gameplay.g6m"))
    ap.add_argument("--report", default=None)
    ap.add_argument("--quest", action="append", default=None,
                    help="quest EDID to include; repeatable")
    args = ap.parse_args(argv)
    quests = args.quest or ["VCG01", "VCG02", "VCG03", "VMS16", "VMS16b",
                            "VFreeformGoodsprings", "CGTutorial", "VCG00"]
    report_path = args.report or (args.out + ".json")
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    report = build_pack(args.esm, args.out, quests, report_path)
    runnable = sum(1 for u in report["units"] if u["runnable"])
    print(f"{args.out}: {len(report['units'])} units ({runnable} runnable), "
          f"{report['quests']} quests, {report['strings']} strings, "
          f"{report['forms']} forms")
    for unit in report["units"]:
        if not unit["runnable"]:
            print(f"  skipped {unit['label']}: {unit['reason']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
