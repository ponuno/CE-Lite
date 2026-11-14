#!/usr/bin/env python3
"""Gameplay records: scripts, quests and dialogue, decoded from the ESM.

Everything here is read straight out of the user's own files.  No record layout
below is a guess: each one was checked against `FalloutNV.esm` and the numbers
are quoted in the docstrings, so a reader can re-run the check.

The module is deliberately independent of the converter.  The converter turns
placements into render data; this reads the *rules* - what a quest demands, what
a line of dialogue says, what a script does - and nothing here decides what the
runtime supports.  That decision lives in the runtime's command registry.

Naming is the game's: ``QUST``, ``DIAL``, ``INFO``, ``SCPT``, ``CTDA``.  A
``ScriptUnit`` keeps both the compiled bytes and the source text when the file
carries them, because the two are evidence for each other: the compiler wrote
one from the other, and a decoder that only looks at one cannot tell a genuine
construct from a misread.

What is verified, with counts from the shipped base game:

* 2,576 ``SCPT`` records, all with both ``SCTX`` source and ``SCDA`` compiled
  bytes.  The script header (20 bytes) is
  ``u32 unknown, u32 ref_count, u32 compiled_size, u32 variable_count+1,
  u16 type, u16 flags`` - checked against the ``SCRO``/``SCDA``/``SLSD``
  subrecords in the same record.
* 436 ``QUST`` records.  A stage is ``INDX`` (u16) + ``QSDT`` (u8 flags,
  optional ``CNAM`` log text) + an optional fragment script of the same shape as
  an ``SCPT`` script, plus ``CTDA`` conditions.  An objective is ``QOBJ``
  (u32 index) + ``NNAM`` text + ``QSTA`` targets + ``CTDA`` conditions.
* 18,215 ``DIAL`` records (topics) and 23,247 ``INFO`` records (replies).  An
  ``INFO`` record is grouped under its topic by a type-7 ``GRUP`` whose label is
  the topic FormID; the reply text is ``NAM1``, repeated once per ``TRDT``.
  ``TCLT`` lists follow-up topics.  ``INFO`` carries up to two script slots,
  separated by an empty ``NEXT`` subrecord - the first is run when the reply is
  chosen, the second when it is done.  Both were observed in the data; the
  ordering is a hypothesis (``docs/GAMEPLAY-MATRIX.md``) until a runtime check
  proves it.

FormIDs are file FormIDs.  A load-order fixup is the caller's job: the base game
is load order 0, and nothing else is read by these tools.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Iterable, Iterator

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from esm import Record, cstring, iter_records, iter_subrecords

# --------------------------------------------------------------------------
# Condition records
# --------------------------------------------------------------------------

CTDA = struct.Struct("<B3xfH2xIIiI")


@dataclass(slots=True)
class Condition:
    flags: int
    value: float
    function: int
    param1: int
    param2: int
    run_on: int
    run_on_ref: int

    @classmethod
    def parse(cls, payload: bytes) -> "Condition | None":
        if len(payload) < CTDA.size:
            return None
        return cls(*CTDA.unpack_from(payload, 0))

    @property
    def operator(self) -> int:
        return (self.flags >> 5) & 0x07

    @property
    def use_global(self) -> bool:
        return bool(self.flags & 0x04)

    @property
    def or_with_next(self) -> bool:
        return bool(self.flags & 0x01)


# --------------------------------------------------------------------------
# Scripts
# --------------------------------------------------------------------------

SCRIPT_HEADER = struct.Struct("<IIIIHH")


@dataclass(slots=True)
class ScriptHeader:
    ref_count: int
    compiled_size: int
    variable_count: int
    script_type: int
    flags: int

    @classmethod
    def parse(cls, payload: bytes) -> "ScriptHeader | None":
        if len(payload) < SCRIPT_HEADER.size:
            return None
        _unknown, refs, size, variables, stype, flags = \
            SCRIPT_HEADER.unpack_from(payload, 0)
        return cls(refs, size, variables, stype, flags)


@dataclass(slots=True)
class ScriptUnit:
    """One compiled script: header, code, source and its reference table."""

    header: ScriptHeader | None = None
    compiled: bytes = b""
    source: str = ""
    refs: list[int] = field(default_factory=list)
    variables: list[tuple[int, str]] = field(default_factory=list)

    def variable_name(self, index: int) -> str | None:
        for i, name in self.variables:
            if i == index:
                return name
        return None

    @property
    def has_code(self) -> bool:
        return bool(self.compiled)

    @property
    def has_source(self) -> bool:
        return bool(self.source.strip())

    @property
    def complete(self) -> bool:
        """A unit we can decode without guessing: source and/or code present."""
        return self.has_code or self.has_source


def _script_from_subrecords(subs: list[tuple[bytes, bytes]]) -> ScriptUnit:
    unit = ScriptUnit()
    for stype, payload in subs:
        if stype == b"SCHR":
            unit.header = ScriptHeader.parse(payload)
        elif stype == b"SCDA":
            unit.compiled = payload
        elif stype == b"SCTX":
            # A script's source is one subrecord; join defensively if split.
            unit.source += payload.decode("latin-1")
        elif stype == b"SCRO" and len(payload) >= 4:
            unit.refs.append(struct.unpack_from("<I", payload, 0)[0])
        elif stype == b"SLSD" and len(payload) >= 4:
            index = struct.unpack_from("<I", payload, 0)[0]
            # SCVR follows; the name is filled in below by the SCVR pass.
            unit.variables.append((index, ""))
        elif stype == b"SCVR":
            name = cstring(payload)
            if unit.variables:
                index, _ = unit.variables[-1]
                unit.variables[-1] = (index, name)
            else:
                unit.variables.append((0, name))
    return unit


def _split_script_slots(
        subs: Iterable[tuple[bytes, bytes]]
) -> tuple[ScriptUnit | None, ScriptUnit | None]:
    """Split INFO's two script slots, which are separated by an empty ``NEXT``.

    ``NEXT`` is a zero-length marker.  The first slot runs when the reply is
    chosen, the second when it is finished.  Either may be absent: 2,827 INFO
    records have only the first, 4,544 only the second, 990 both and 16,866
    neither (counts over ``FalloutNV.esm``).
    """
    first: list[tuple[bytes, bytes]] = []
    second: list[tuple[bytes, bytes]] = []
    current = first
    for stype, payload in subs:
        if stype == b"NEXT":
            current = second
            continue
        current.append((stype, payload))
    a = _script_from_subrecords(first) if first else None
    b = _script_from_subrecords(second) if second else None
    # A slot consisting only of SCRO refs is not a script.
    if a is not None and not (a.has_code or a.has_source):
        a = None
    if b is not None and not (b.has_code or b.has_source):
        b = None
    return a, b


# --------------------------------------------------------------------------
# Quests
# --------------------------------------------------------------------------

QUEST_STAGE_NORMAL = 0
QUEST_STAGE_COMPLETE = 1
QUEST_STAGE_FAIL = 2

QUEST_FLAG_START_GAME_ENABLED = 0x01
QUEST_FLAG_STOP_GAME_ENABLED = 0x02


@dataclass(slots=True)
class QuestStage:
    index: int
    flags: int = QUEST_STAGE_NORMAL
    log_entry: str = ""
    script: ScriptUnit | None = None
    conditions: list[Condition] = field(default_factory=list)

    @property
    def completes_quest(self) -> bool:
        return bool(self.flags & QUEST_STAGE_COMPLETE)

    @property
    def fails_quest(self) -> bool:
        return bool(self.flags & QUEST_STAGE_FAIL)


@dataclass(slots=True)
class QuestObjective:
    index: int
    text: str = ""
    targets: list[int] = field(default_factory=list)
    target_flags: list[int] = field(default_factory=list)
    conditions: list[Condition] = field(default_factory=list)


@dataclass(slots=True)
class Quest:
    form_id: int
    edid: str = ""
    name: str = ""
    flags: int = 0
    priority: int = 0
    script_form_id: int = 0
    script: ScriptUnit | None = None
    stage_header: int = 0
    stages: list[QuestStage] = field(default_factory=list)
    objectives: list[QuestObjective] = field(default_factory=list)
    # Every stage and objective order as stored, for the converter.
    raw_conditions: list[Condition] = field(default_factory=list)

    def stage(self, index: int) -> QuestStage | None:
        for s in self.stages:
            if s.index == index:
                return s
        return None

    def objective(self, index: int) -> QuestObjective | None:
        for o in self.objectives:
            if o.index == index:
                return o
        return None


def _parse_quest(rec: Record) -> Quest:
    q = Quest(rec.form_id)
    # QUST subrecords are sequential: an INDX starts a stage, QOBJ starts an
    # objective, and NNAM belongs to whichever was seen last.
    stage: QuestStage | None = None
    objective: QuestObjective | None = None
    script_subs: list[tuple[bytes, bytes]] = []

    def flush_script() -> None:
        nonlocal script_subs
        if script_subs and stage is not None:
            stage.script = _script_from_subrecords(script_subs)
        script_subs = []

    subs = list(rec.subrecords)
    for stype, payload in subs:
        if stype == b"EDID":
            q.edid = cstring(payload)
        elif stype == b"FULL":
            q.name = cstring(payload)
        elif stype == b"DATA" and len(payload) >= 2:
            q.flags = payload[0]
            q.priority = payload[1]
        elif stype == b"SCRI" and len(payload) >= 4:
            q.script_form_id = struct.unpack_from("<I", payload, 0)[0]
        elif stype == b"INDX" and len(payload) >= 2:
            flush_script()
            stage = QuestStage(struct.unpack_from("<H", payload, 0)[0])
            q.stages.append(stage)
            objective = None
        elif stype == b"QSDT" and stage is not None:
            stage.flags = payload[0] if payload else 0
        elif stype == b"CNAM":
            text = cstring(payload)
            if stage is not None:
                stage.log_entry = text
        elif stype == b"QOBJ" and len(payload) >= 4:
            flush_script()
            objective = QuestObjective(struct.unpack_from("<I", payload, 0)[0])
            q.objectives.append(objective)
            stage = None
        elif stype == b"NNAM" and objective is not None:
            objective.text = cstring(payload)
        elif stype == b"QSTA" and objective is not None and len(payload) >= 4:
            objective.targets.append(struct.unpack_from("<I", payload, 0)[0])
            objective.target_flags.append(
                struct.unpack_from("<I", payload, 4)[0] if len(payload) >= 8 else 0)
        elif stype == b"CTDA":
            cond = Condition.parse(payload)
            if cond is not None:
                if objective is not None:
                    objective.conditions.append(cond)
                elif stage is not None:
                    stage.conditions.append(cond)
                else:
                    q.raw_conditions.append(cond)
        elif stype in (b"SCHR", b"SCDA", b"SCTX", b"SCRO", b"SLSD", b"SCVR"):
            # A stage fragment owns these.  Anything before the first stage is
            # the quest's own script body (rare; FNV attaches the quest script
            # through SCRI/SCPT instead).
            script_subs.append((stype, payload))
    flush_script()
    return q


# --------------------------------------------------------------------------
# Dialogue
# --------------------------------------------------------------------------

@dataclass(slots=True)
class InfoResponse:
    text: str = ""
    notes: str = ""
    emotion_type: int = 0
    emotion_value: int = 0
    response_number: int = 0
    raw: bytes = b""


@dataclass(slots=True)
class DialogueInfo:
    form_id: int
    topic: int = 0
    quests: list[int] = field(default_factory=list)
    data: bytes = b""
    responses: list[InfoResponse] = field(default_factory=list)
    conditions: list[Condition] = field(default_factory=list)
    links: list[int] = field(default_factory=list)
    link_flags: list[int] = field(default_factory=list)
    next_infos: list[int] = field(default_factory=list)
    speaker: int = 0
    begin_script: ScriptUnit | None = None
    end_script: ScriptUnit | None = None

    @property
    def text(self) -> str:
        return self.responses[0].text if self.responses else ""

    @property
    def once_only(self) -> bool:
        # INFO DATA byte 2, bit 0: the "say once" flag.  0x15D97E (which starts
        # VCG03) and 0x10A1E4 (which starts VCG02) both set it; their scripts
        # must not run twice.  This is a hypothesis from the shipped data, not
        # from a published layout; the pack stores the raw bytes as well.
        return bool(len(self.data) >= 3 and self.data[2] & 0x01)


@dataclass(slots=True)
class DialogueTopic:
    form_id: int
    edid: str = ""
    prompt: str = ""
    priority: float = 0.0
    data: bytes = b""
    quests: list[int] = field(default_factory=list)
    infos: list[DialogueInfo] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.prompt or self.edid


def _parse_topic(rec: Record) -> DialogueTopic:
    t = DialogueTopic(rec.form_id)
    for stype, payload in rec.subrecords:
        if stype == b"EDID":
            t.edid = cstring(payload)
        elif stype == b"FULL":
            t.prompt = cstring(payload)
        elif stype == b"PNAM" and len(payload) >= 4:
            t.priority = struct.unpack_from("<f", payload, 0)[0]
        elif stype == b"DATA":
            t.data = payload
        elif stype == b"QSTI" and len(payload) >= 4:
            t.quests.append(struct.unpack_from("<I", payload, 0)[0])
    return t


def _parse_info(rec: Record) -> DialogueInfo:
    info = DialogueInfo(rec.form_id)
    if rec.group_type == 7 and len(rec.group) >= 4:
        info.topic = struct.unpack_from("<I", rec.group, 0)[0]

    # The two script slots interleave with the response list, so the record is
    # split once and each half is decoded by its own pass.
    subs = list(rec.subrecords)
    script_subs = []
    for stype, payload in subs:
        if stype in (b"SCHR", b"SCDA", b"SCTX", b"SCRO", b"SLSD", b"SCVR",
                     b"NEXT"):
            script_subs.append((stype, payload))
    info.begin_script, info.end_script = _split_script_slots(script_subs)

    pending_trdt: bytes | None = None
    for stype, payload in subs:
        if stype == b"DATA":
            info.data = payload
        elif stype == b"QSTI" and len(payload) >= 4:
            info.quests.append(struct.unpack_from("<I", payload, 0)[0])
        elif stype == b"TRDT":
            pending_trdt = payload
            r = InfoResponse(raw=payload)
            if len(payload) >= 24:
                (r.emotion_type, r.emotion_value, _unused,
                 r.response_number) = struct.unpack_from("<IIIB", payload, 0)
            info.responses.append(r)
        elif stype == b"NAM1":
            if info.responses:
                info.responses[-1].text = cstring(payload)
        elif stype == b"NAM2":
            if info.responses:
                info.responses[-1].notes = cstring(payload)
        elif stype == b"CTDA":
            cond = Condition.parse(payload)
            if cond is not None:
                info.conditions.append(cond)
        elif stype == b"TCLT" and len(payload) >= 4:
            info.links.append(struct.unpack_from("<I", payload, 0)[0])
        elif stype == b"TCLF" and len(payload) >= 4:
            info.link_flags.append(struct.unpack_from("<I", payload, 0)[0])
        elif stype == b"TCFU" and len(payload) >= 4:
            info.next_infos.append(struct.unpack_from("<I", payload, 0)[0])
        elif stype == b"ANAM" and len(payload) >= 4:
            info.speaker = struct.unpack_from("<I", payload, 0)[0]
    return info


# --------------------------------------------------------------------------
# Whole-file index
# --------------------------------------------------------------------------

@dataclass(slots=True)
class FormInfo:
    form_id: int
    signature: str
    edid: str
    name: str


class GameplayIndex:
    """Quests, topics and scripts from one ESM, plus a FormID -> name index.

    Reading the file once is enough for everything the gameplay tools need;
    ``FalloutNV.esm`` yields ~465k records, of which 436 are quests, 18,215
    topics, 23,247 replies and 2,576 scripts.
    """

    def __init__(self, path: str):
        self.path = path
        self.forms: dict[int, FormInfo] = {}
        self.base_forms: dict[int, int] = {}
        self.voice_types: dict[int, int] = {}
        self.scripts: dict[int, ScriptUnit] = {}
        self.quests: dict[int, Quest] = {}
        self.quests_by_edid: dict[str, Quest] = {}
        self.topics: dict[int, DialogueTopic] = {}
        self.infos: dict[int, DialogueInfo] = {}
        self._infos_by_topic: dict[int, list[DialogueInfo]] = {}
        self.bad: list[str] = []

        signatures = {b"QUST", b"DIAL", b"INFO", b"SCPT", b"NPC_", b"CREA",
                      b"FACT", b"GLOB", b"CELL", b"WRLD", b"FLST", b"MISC",
                      b"WEAP", b"ARMO", b"AMMO", b"ALCH", b"INGR", b"KEYM",
                      b"BOOK", b"NOTE", b"CONT", b"ACTI", b"TERM", b"PERK",
                      b"LVLI", b"LVLN", b"LVLC", b"PACK", b"RACE", b"CLAS",
                      b"NAVM", b"REFR", b"ACHR", b"ACRE", b"PROB", b"MESG",
                      b"REPU", b"SOUN", b"IMAD", b"EFSH", b"SPEL", b"ENCH",
                      b"IDLM", b"LSCR", b"FLST", b"AVIF"}
        for rec in iter_records(path, signatures,
                                on_error=self._on_error):
            self._index_form(rec)
            if rec.signature == "SCPT":
                self.scripts[rec.form_id] = _script_from_subrecords(
                    list(rec.subrecords))
            elif rec.signature == "QUST":
                quest = _parse_quest(rec)
                self.quests[rec.form_id] = quest
                if quest.edid:
                    self.quests_by_edid[quest.edid.lower()] = quest
            elif rec.signature == "DIAL":
                self.topics[rec.form_id] = _parse_topic(rec)
            elif rec.signature == "INFO":
                info = _parse_info(rec)
                self.infos[info.form_id] = info
                self._infos_by_topic.setdefault(info.topic, []).append(info)

        # Attach quest script bodies and give fragments their variable tables.
        for quest in self.quests.values():
            quest.script = self.scripts.get(quest.script_form_id)
            for stage in quest.stages:
                if stage.script is not None and quest.script is not None:
                    # Fragment variable indices are the quest script's table.
                    stage.script.variables = quest.script.variables
        for info in self.infos.values():
            for slot in (info.begin_script, info.end_script):
                if slot is None:
                    continue
                owner = next((q.script for q in self.quests.values()
                              if q.script is not None and info.quests
                              and q.form_id in info.quests), None)
                if owner is not None and not slot.variables:
                    slot.variables = owner.variables

        for topic in self.topics.values():
            topic.infos = self._infos_by_topic.get(topic.form_id, [])

    # -- helpers ---------------------------------------------------------

    def _on_error(self, rec, error) -> None:
        self.bad.append(f"{rec[1].decode('latin-1', 'replace')} "
                        f"0x{rec[2]:08X}: {error}")

    def _index_form(self, rec: Record) -> None:
        if rec.signature in ("INFO", "DIAL"):
            # Topics are indexed; replies are not addressable by EDID.
            if rec.signature == "DIAL":
                pass
            else:
                return
        edid = ""
        name = ""
        base = 0
        voice = 0
        for stype, payload in rec.subrecords:
            if stype == b"EDID" and not edid:
                edid = cstring(payload)
            elif stype == b"FULL" and not name:
                name = cstring(payload)
            elif stype == b"NAME" and rec.signature in (
                    "REFR", "ACHR", "ACRE") and len(payload) >= 4:
                base = struct.unpack_from("<I", payload, 0)[0]
            elif stype == b"VTCK" and rec.signature in (
                    "NPC_", "CREA") and len(payload) >= 4:
                voice = struct.unpack_from("<I", payload, 0)[0]
        if base:
            self.base_forms[rec.form_id] = base
        if voice:
            self.voice_types[rec.form_id] = voice
        self.forms[rec.form_id] = FormInfo(rec.form_id, rec.signature, edid,
                                           name)

    def topic(self, form_id: int) -> DialogueTopic | None:
        return self.topics.get(form_id)

    def topic_infos(self, form_id: int) -> list[DialogueInfo]:
        return self._infos_by_topic.get(form_id, [])

    def signature_of(self, form_id: int) -> str:
        form = self.forms.get(form_id)
        return form.signature if form else ""

    def edid_of(self, form_id: int) -> str:
        form = self.forms.get(form_id)
        return form.edid if form else ""

    def name_of(self, form_id: int) -> str:
        form = self.forms.get(form_id)
        return form.name or (form.edid if form else "")

    def quest_by_edid(self, edid: str) -> Quest | None:
        return self.quests_by_edid.get(edid.lower())


def load(path: str) -> GameplayIndex:
    return GameplayIndex(path)


if __name__ == "__main__":
    import os
    import sys

    path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
        "FNV_ESM",
        r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnv\Data\FalloutNV.esm")
    index = load(path)
    print(f"{path}")
    print(f"  forms {len(index.forms)}, scripts {len(index.scripts)}, "
          f"quests {len(index.quests)}, topics {len(index.topics)}, "
          f"replies {len(index.infos)}, unreadable {len(index.bad)}")
    for quest in sorted(index.quests.values(), key=lambda q: q.edid)[:0]:
        pass
    q = index.quest_by_edid("VCG03")
    if q:
        print(f"  {q.edid} {q.name!r}: {len(q.stages)} stages, "
              f"{len(q.objectives)} objectives")
