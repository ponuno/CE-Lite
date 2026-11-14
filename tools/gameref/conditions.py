#!/usr/bin/env python3
"""The ``CTDA`` condition record: layout, operators, flags, three-valued logic.

A condition is one line of a rule the game evaluates at runtime: "the speaker is
this NPC", "the player's Speech is at least 50", "this quest has reached stage
30".  They hang off dialogue topics, quests, packages, perks, ingestibles and
terminals, and they are the reason a conversation option appears or does not.

This module is the *pure* part: given a condition and a snapshot of the values
it reads, decide whether it holds.  It does not know what an actor is, it does
not run scripts, and it never touches the engine.

## The record

``CTDA`` is 28 bytes:

    +0x00  u8   flags: comparison operator in bits 5..7, plus the bits below
    +0x01  u8[3] padding
    +0x04  f32  comparison value, or the FormID of a global when USE_GLOBAL
    +0x08  u16  function code
    +0x0A  u8[2] padding
    +0x0C  u32  parameter 1
    +0x10  u32  parameter 2
    +0x14  i32  run-on type
    +0x18  u32  run-on reference FormID

## The operators

Six codes, and the mapping is not the obvious one: code 2 is ``>``, not ``<``.
The game's own comparison helper rejects on the *negation* of each case, which
is how the table below was read:

    0  ==      1  !=      2  >      3  >=      4  <      5  <=

A code outside 0..5 is a data error.  The game's helper falls through and
returns true for it, which silently satisfies the condition; this module raises
instead, because "unsupported must not pass" is the whole point of the
three-valued result below.

## Three-valued result

``Verdict.TRUE``, ``Verdict.FALSE`` or ``Verdict.UNSUPPORTED``.  Unsupported
means "this build cannot evaluate it": an unknown function code, a function
whose parameters need engine state we do not have, a global that is not in the
snapshot, a run-on type we cannot resolve.

The game collapses "no evaluator" to *false*.  That is the wrong default for us:
a false condition hides a dialogue option or a quest stage, and the player
cannot tell it apart from a genuine "no".  Propagating UNSUPPORTED lets the
caller choose — fail-open when showing an option, fail-closed when granting a
reward — and makes the gap visible in a report instead of silent.

## Combining

Conditions are ANDed, except that a condition with the OR flag opens a group.
The group takes in every following condition that also has the flag, plus the
first one that does not -- that last condition closes the group and is ORed
into it, not ANDed after it.  Groups are ANDed.

So ``A(OR) B(OR) C`` is ``A or B or C``, and ``A B(OR) C`` is ``A and (B or C)``.
The flag therefore means "or with what follows", not "or with what precedes".

Unknowns propagate: a group that is false but had an unevaluable member is
UNSUPPORTED, not FALSE; a definite false anywhere makes the whole thing FALSE
regardless of unknowns.  An empty list is TRUE.

That last rule is ours, not the engine's.  The engine has its own ``unknown``
flag, set by two specific function codes, and it treats a group holding both a
definitely-false and an unknown member as FALSE.  Our UNSUPPORTED is much
broader -- it means "this build has no evaluator" -- so the engine's rule does
not carry over: ``unknown or false`` is ``unknown``, and reporting FALSE there
would hide a dialogue option the game might show.  The grouping is the engine's;
the three-valued combination is ours.

Source: fnv_decomp ``include/TESConditionItem.h`` (the 28-byte layout and the
flag bits) and ``src/fallout_shared/tescondition.cpp`` (the operator table and
the AND/OR state machine).  The function codes below are identified from the
shipped ESM by ``ctda_probe.py``, not from a name table.  See
``docs/UPSTREAM-fnv_decomp.md``.
"""
from __future__ import annotations

import enum
import struct
from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping, Sequence

# ---------------------------------------------------------------------------
# Record layout
# ---------------------------------------------------------------------------

CTDA = struct.Struct("<B3xfH2xIIiI")
CTDA_SIZE = CTDA.size          # 28

# Flag bits at +0x00.  Bits 5..7 hold the comparison operator.
FLAG_OR = 0x01
FLAG_RUN_ON_TARGET = 0x02
FLAG_USE_GLOBAL = 0x04
FLAG_RUN_ON_REFERENCE = 0x08
OPERATOR_SHIFT = 5
OPERATOR_MASK = 0x07

OPERATORS = ("==", "!=", ">", ">=", "<", "<=")

# Run-on types at +0x14.
RUN_ON_SELF = 0
RUN_ON_TARGET = 1
RUN_ON_REFERENCE = 2
RUN_ON_COMBAT_TARGET = 3
RUN_ON_LINKED_REFERENCE = 4

RUN_ON_NAMES = {
    RUN_ON_SELF: "self",
    RUN_ON_TARGET: "target",
    RUN_ON_REFERENCE: "reference",
    RUN_ON_COMBAT_TARGET: "combat_target",
    RUN_ON_LINKED_REFERENCE: "linked_reference",
}


class ConditionError(ValueError):
    """A condition record that cannot be interpreted at all."""


def compare(operator: int, left: float, right: float) -> bool:
    """Apply a comparison operator code to two numbers.

    Raises ``ConditionError`` for a code outside 0..5 rather than returning
    true, which is what the game's helper does.
    """
    if operator == 0:
        return left == right
    if operator == 1:
        return left != right
    if operator == 2:
        return left > right
    if operator == 3:
        return left >= right
    if operator == 4:
        return left < right
    if operator == 5:
        return left <= right
    raise ConditionError(f"comparison operator {operator} is outside 0..5")


# ---------------------------------------------------------------------------
# The record
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Condition:
    function: int
    operator: int
    value: float = 0.0
    flags: int = 0
    param1: int = 0
    param2: int = 0
    run_on: int = RUN_ON_SELF
    reference: int = 0

    @classmethod
    def from_bytes(cls, payload: bytes) -> "Condition":
        if len(payload) < CTDA_SIZE:
            raise ConditionError(
                f"CTDA is {len(payload)} bytes, expected {CTDA_SIZE}")
        flags, value, function, param1, param2, run_on, reference = \
            CTDA.unpack_from(payload, 0)
        return cls(function=function, operator=(flags >> OPERATOR_SHIFT) & OPERATOR_MASK,
                   value=value, flags=flags, param1=param1, param2=param2,
                   run_on=run_on, reference=reference)

    @property
    def is_or(self) -> bool:
        return bool(self.flags & FLAG_OR)

    @property
    def uses_global(self) -> bool:
        """True when ``value`` is the FormID of a global, not a number."""
        return bool(self.flags & FLAG_USE_GLOBAL)

    @property
    def operator_name(self) -> str:
        if 0 <= self.operator < len(OPERATORS):
            return OPERATORS[self.operator]
        return f"?{self.operator}"

    def describe(self) -> str:
        """One line for a log: ``fn 74 global_value == 1.0 (global 0x00012345)``."""
        info = FUNCTIONS.get(self.function)
        name = info.identifier if info else f"fn{self.function}"
        right = (f"global 0x{int(self.value):08X}" if self.uses_global
                 else f"{self.value:g}")
        return (f"fn {self.function} {name} {self.operator_name} {right} "
                f"p1=0x{self.param1:08X} p2=0x{self.param2:08X} "
                f"run_on={RUN_ON_NAMES.get(self.run_on, self.run_on)}")


# ---------------------------------------------------------------------------
# What a condition reads
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Subject:
    """The values a condition can read from one reference.

    Every field is optional.  A missing value is not zero: it means "this
    snapshot does not know", and the condition that needs it becomes
    UNSUPPORTED rather than silently false.
    """

    base_form: int | None = None
    voice_type: int | None = None
    cell: int | None = None
    factions: frozenset[int] | None = None
    inventory: Mapping[int, int] | None = None
    actor_values: Mapping[int, float] | None = None


@dataclass(frozen=True)
class Snapshot:
    """Everything the evaluator is allowed to look at."""

    subject: Subject = field(default_factory=Subject)
    target: Subject | None = None
    reference: Subject | None = None
    globals: Mapping[int, float] | None = None

    def for_run_on(self, run_on: int) -> Subject | None:
        if run_on == RUN_ON_SELF:
            return self.subject
        if run_on == RUN_ON_TARGET:
            return self.target
        if run_on == RUN_ON_REFERENCE:
            return self.reference
        return None


# ---------------------------------------------------------------------------
# Function codes
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FunctionInfo:
    code: int
    identifier: str
    reads: str
    evidence: str
    supported: bool


# Only the codes whose meaning the shipped data pins down are marked supported.
# Each entry records how it was identified, so a later reader can re-check it
# instead of trusting the name.  Frequencies are from ctda_probe.py over
# FalloutNV.esm: 67,880 CTDA subrecords, 143 distinct function codes.
FUNCTIONS: dict[int, FunctionInfo] = {
    72: FunctionInfo(
        72, "is_base_form", "subject's base form",
        "18,675 uses; param1 resolves to NPC_/CREA/TACT; compared to 1 with == "
        "in 18,443 of them", True),
    427: FunctionInfo(
        427, "is_voice_type", "subject's voice type",
        "16,981 uses; param1 always resolves to VTYP; returns 0 or 1", True),
    71: FunctionInfo(
        71, "in_faction", "subject's faction membership",
        "3,535 uses; param1 always resolves to FACT; compared to 1 with == in "
        "3,451 of them", True),
    74: FunctionInfo(
        74, "global_value", "a game global",
        "2,844 uses; param1 always resolves to GLOB; comparison values and "
        "operators vary, which is what reading a global looks like", True),
    47: FunctionInfo(
        47, "item_count", "subject's inventory",
        "1,035 uses; param1 resolves to MISC/ALCH/KEYM/WEAP; compared with "
        "every operator, values 0..100", True),
    67: FunctionInfo(
        67, "in_cell", "subject's cell",
        "795 uses; param1 always resolves to CELL; compared to 1 with == in "
        "588 of them", True),
    # Identified but not evaluable from a snapshot, or not identified at all.
    14: FunctionInfo(
        14, "actor_value_read", "an actor value",
        "1,555 uses; param1 is a small index in the actor-value range (29, 32, "
        "37, 40, 43).  Which of the several actor-value reads it is -- current, "
        "base or permanent -- is not decidable from the data", False),
    53: FunctionInfo(
        53, "reference_check", "two references",
        "830 uses; param1 and param2 resolve to ACHR/ACRE/REFR, but the "
        "comparison values are 0..3, so this is not a distance", False),
    58: FunctionInfo(
        58, "quest_state", "a quest",
        "1,014 uses; param1 resolves to QUST, param2 is always 0.  GetStage, "
        "GetQuestRunning and GetQuestCompleted all have this shape", False),
    79: FunctionInfo(
        79, "quest_stage", "a quest and a stage",
        "9,444 uses; param1 resolves to QUST, param2 is 1..94, but the "
        "comparison values reach 3, which a 0/1 stage-done check cannot", False),
    420: FunctionInfo(
        420, "quest_flag_a", "a quest and a number",
        "1,050 uses; param1 resolves to QUST, param2 is 10..200 in steps of 10, "
        "compared to 0 or 1", False),
    421: FunctionInfo(
        421, "quest_flag_b", "a quest and a number",
        "792 uses; same shape as 420 with a different frequency profile", False),
    575: FunctionInfo(
        575, "reputation", "a reputation form",
        "1,598 uses; param1 resolves to REPU, param2 is 0..3", False),
    77: FunctionInfo(
        77, "no_parameter_check", "nothing",
        "546 uses; no parameters, comparison values 10..50 with > and >=.  "
        "Several parameterless functions fit", False),
}


def function_info(code: int) -> FunctionInfo | None:
    return FUNCTIONS.get(code)


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------

# An evaluator returns the number the condition compares against, or None when
# the snapshot does not carry what it needs.
Evaluator = Callable[[Subject, Condition], float | None]


def _is_base_form(subject: Subject, condition: Condition) -> float | None:
    if subject.base_form is None:
        return None
    return 1.0 if subject.base_form == condition.param1 else 0.0


def _is_voice_type(subject: Subject, condition: Condition) -> float | None:
    if subject.voice_type is None:
        return None
    return 1.0 if subject.voice_type == condition.param1 else 0.0


def _in_faction(subject: Subject, condition: Condition) -> float | None:
    if subject.factions is None:
        return None
    return 1.0 if condition.param1 in subject.factions else 0.0


def _in_cell(subject: Subject, condition: Condition) -> float | None:
    if subject.cell is None:
        return None
    return 1.0 if subject.cell == condition.param1 else 0.0


def _item_count(subject: Subject, condition: Condition) -> float | None:
    if subject.inventory is None:
        return None
    return float(subject.inventory.get(condition.param1, 0))


DEFAULT_REGISTRY: dict[int, Evaluator] = {
    72: _is_base_form,
    427: _is_voice_type,
    71: _in_faction,
    67: _in_cell,
    47: _item_count,
}


class Verdict(enum.Enum):
    TRUE = "true"
    FALSE = "false"
    UNSUPPORTED = "unsupported"

    def __bool__(self) -> bool:
        # Deliberately not "UNSUPPORTED is falsy": a caller that writes
        # `if verdict:` must decide what unsupported means, so this raises.
        raise TypeError(
            "compare against Verdict.TRUE explicitly; UNSUPPORTED is not false")


def evaluate_item(condition: Condition, snapshot: Snapshot,
                  registry: Mapping[int, Evaluator] | None = None) -> Verdict:
    """Evaluate one condition against a snapshot."""
    registry = DEFAULT_REGISTRY if registry is None else registry

    if condition.uses_global:
        if snapshot.globals is None:
            return Verdict.UNSUPPORTED
        right = snapshot.globals.get(int(condition.value))
        if right is None:
            return Verdict.UNSUPPORTED
    else:
        right = condition.value

    # Function 74 reads a global named by param1; it is handled here rather
    # than in the registry because it needs the snapshot's global table.
    if condition.function == 74:
        if snapshot.globals is None:
            return Verdict.UNSUPPORTED
        left = snapshot.globals.get(condition.param1)
        if left is None:
            return Verdict.UNSUPPORTED
    else:
        evaluator = registry.get(condition.function)
        if evaluator is None:
            return Verdict.UNSUPPORTED
        subject = snapshot.for_run_on(condition.run_on)
        if subject is None:
            return Verdict.UNSUPPORTED
        left = evaluator(subject, condition)
        if left is None:
            return Verdict.UNSUPPORTED

    try:
        return Verdict.TRUE if compare(condition.operator, left, right) \
            else Verdict.FALSE
    except ConditionError:
        return Verdict.UNSUPPORTED


def evaluate(conditions: Sequence[Condition], snapshot: Snapshot,
             registry: Mapping[int, Evaluator] | None = None) -> Verdict:
    """Evaluate a condition list: AND of groups, each group ORed.

    A condition with the OR flag opens a group; following conditions join it
    while they carry the flag, and the first one that does not joins it and
    closes it.  Unknowns propagate as described in the module docstring.
    """
    if not conditions:
        # An empty list is vacuously true, which is what the game does.
        return Verdict.TRUE

    groups: list[list[Verdict]] = []
    current: list[Verdict] | None = None
    for condition in conditions:
        verdict = evaluate_item(condition, snapshot, registry)
        if current is None:
            if condition.is_or:
                current = [verdict]
            else:
                groups.append([verdict])
        else:
            current.append(verdict)
            if not condition.is_or:
                groups.append(current)
                current = None
    if current is not None:
        groups.append(current)

    saw_unsupported = False
    for group in groups:
        if Verdict.TRUE in group:
            continue
        if Verdict.UNSUPPORTED in group:
            saw_unsupported = True
            continue
        return Verdict.FALSE
    return Verdict.UNSUPPORTED if saw_unsupported else Verdict.TRUE


def parse(payloads: Iterable[bytes]) -> list[Condition]:
    """Decode a run of ``CTDA`` payloads, skipping ones that are too short."""
    out = []
    for payload in payloads:
        try:
            out.append(Condition.from_bytes(payload))
        except ConditionError:
            continue
    return out


def coverage(conditions: Sequence[Condition],
             registry: Mapping[int, Evaluator] | None = None) -> dict:
    """How many conditions this build can evaluate, by function code.

    Used by the converter to report what it is dropping instead of dropping it
    silently.
    """
    registry = DEFAULT_REGISTRY if registry is None else registry
    supported = 0
    by_function: dict[int, int] = {}
    for condition in conditions:
        by_function[condition.function] = by_function.get(condition.function, 0) + 1
        if condition.function == 74 or condition.function in registry:
            supported += 1
    return {
        "total": len(conditions),
        "supported": supported,
        "unsupported": len(conditions) - supported,
        "by_function": dict(sorted(by_function.items(),
                                   key=lambda kv: -kv[1])),
    }
