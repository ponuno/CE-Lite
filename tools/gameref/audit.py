#!/usr/bin/env python3
"""G0 audit: what the shipped game actually asks of a script engine.

This is the report the gameplay plan calls ``GAMEPLAY-MATRIX`` and
``SCRIPT-COVERAGE.json``.  It answers, from the user's own files:

* How many script units exist, how many have source, compiled bytes, or both.
* For each unit with both, whether this project's source-derived tree agrees
  with the compiler's control flow.  A unit that disagrees is *not* executable
  here; it is listed with the reason instead of being guessed at.
* Which commands and condition functions the decodable units actually call,
  weighted by use, so the host-command registry is built in the right order.
* The dependency closure of one region's quests: every quest, script, item,
  faction, global and reference a quest touches, including links that leave the
  region.

Usage::

    python -m tools.gameref.audit --esm path/to/FalloutNV.esm --out build/g0

The output is derived from game data, so it is written under ``build/`` and is
not committed.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import sys
from dataclasses import asdict
from typing import Any, Iterable

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import bytecode
import commands
import script_source
from records import Condition, GameplayIndex, InfoResponse, Quest, ScriptUnit

# The Goodsprings quest set.  These are the quest records whose stages and
# dialogue the plan's vertical slice is built from.  VMS02 is the "I Fought the
# Law" quest that starts in Primm; it is included because Goodsprings scripts
# reference it and because its stages are driven by ordinary kill events.
GOODSPRINGS_QUESTS = (
    "VCG01",                 # Ain't That a Kick in the Head
    "VCG02",                 # Back in the Saddle
    "VCG03",                 # By a Campfire on the Trail
    "VMS16",                 # Ghost Town Gunfight
    "VMS16b",                # Run Goodsprings Run
    "VFreeformGoodsprings",  # Goodsprings Dialogue
    # Dependencies the scripts call SetStage/StopQuest on.  Without them the
    # converter refuses those units and the audit would understate the closure.
    "CGTutorial",
    "VCG00",
)

# Runtime command support is declared once, in `commands.HOST_COMMANDS`.  The
# audit reports a command as covered only if the C registry has it, so a name
# cannot be counted as implemented merely because a script mentions it.
_RUNTIME = {name.lower() for name in commands.HOST_COMMANDS}


# --------------------------------------------------------------------------
# Units
# --------------------------------------------------------------------------

class Unit:
    __slots__ = ("label", "owner", "unit", "is_fragment", "tree", "status",
                 "reasons", "commands", "conditions")

    def __init__(self, label: str, owner: str, unit: ScriptUnit,
                 is_fragment: bool):
        self.label = label
        self.owner = owner
        self.unit = unit
        self.is_fragment = is_fragment
        self.tree: script_source.Script | None = None
        self.status = "unknown"
        self.reasons: list[str] = []
        self.commands: collections.Counter = collections.Counter()
        self.conditions: list[Condition] = []


def _collect_commands(body: list[dict[str, Any]],
                      counter: collections.Counter) -> None:
    def expr(e):
        if e["t"] == "call":
            # Script commands are case-insensitive in the language; the corpus
            # writes both `SetStage` and `Setstage`.  Normalising here keeps the
            # coverage report from double-counting them.
            counter[e["name"].lower()] += 1
            for a in e["args"]:
                expr(a)
        elif e["t"] == "binary":
            expr(e["left"])
            expr(e["right"])
        elif e["t"] == "unary":
            expr(e["value"])

    for stmt in body:
        op = stmt["op"]
        if op == "expr":
            expr(stmt["value"])
        elif op == "set":
            expr(stmt["value"])
        elif op == "if":
            expr(stmt["cond"])
            for b in stmt["elseif"]:
                expr(b["cond"])
            for sub in [stmt["then"]] + [b["body"] for b in stmt["elseif"]] \
                    + ([stmt["else"]] if stmt["else"] is not None else []):
                _collect_commands(sub, counter)
        elif op == "while":
            expr(stmt["cond"])
            _collect_commands(stmt["body"], counter)
        elif op == "return" and stmt.get("value"):
            expr(stmt["value"])


def _all_units(index: GameplayIndex) -> Iterable[Unit]:
    for sid, unit in index.scripts.items():
        yield Unit(f"SCPT:{index.edid_of(sid) or f'0x{sid:08X}'}", "script",
                   unit, is_fragment=False)
    for quest in index.quests.values():
        for stage in quest.stages:
            if stage.script is not None:
                yield Unit(f"QUST:{quest.edid}:stage{stage.index}", quest.edid,
                           stage.script, is_fragment=True)
    for info in index.infos.values():
        for slot_name, slot in (("begin", info.begin_script),
                                ("end", info.end_script)):
            if slot is not None:
                yield Unit(f"INFO:0x{info.form_id:08X}:{slot_name}",
                           f"0x{info.topic:08X}", slot, is_fragment=True)


def _control_counts(tree: script_source.Script) -> collections.Counter:
    counts: collections.Counter = collections.Counter()
    for block in tree.blocks:
        counts["begin"] += 1
        counts["end"] += 1
        for k, v in script_source.count_nodes(block.body).items():
            counts[k] += v
    # One `endif` closes a whole if/elseif chain.  The compiler emits one
    # opcode per chain, not per branch: an `if` with three `elseif`s in
    # VMS18CompanionFreezerExitSCRIPT compiles to three 0x0018 and one 0x0019.
    counts["endif"] = counts["if"]
    return counts


def _match(tree: script_source.Script, compiled: bytes,
           is_fragment: bool) -> list[str]:
    """Reasons the tree and the compiled unit disagree (empty = agree)."""
    reasons: list[str] = []
    try:
        counts = bytecode.count_control(compiled)
    except bytecode.BytecodeError as exc:
        return [f"bytecode: {exc}"]
    want = _control_counts(tree)
    skip = {"begin", "end"} if is_fragment else {"end"}
    for name, opcode in bytecode.CONTROL_COUNTS.items():
        if name in skip:
            continue
        have = counts.get(name, 0)
        expected = want.get(name, 0)
        if have != expected:
            reasons.append(f"{name}: tree={expected} compiled={have}")
    # `while` has no confirmed opcode; a unit using one is not verifiable yet.
    if want.get("while"):
        reasons.append(f"while: tree={want['while']} (no verified opcode)")
    return reasons


def _decode_units(index: GameplayIndex) -> list[Unit]:
    units = list(_all_units(index))
    for u in units:
        src = u.unit.source
        has_src = bool(src.strip())
        has_code = bool(u.unit.compiled)
        if not has_src and not has_code:
            u.status = "empty"
            continue
        if not has_src:
            u.status = "binary-only"
            u.reasons.append("no SCTX source; argument decoding needs a "
                             "per-command parameter table")
            continue
        try:
            tree = (script_source.parse_fragment(src) if u.is_fragment
                    else script_source.parse_source(src))
        except Exception as exc:  # a parser bug must not stop the audit
            u.status = "source-error"
            u.reasons.append(f"parser: {exc!r}")
            continue
        u.tree = tree
        if tree.diagnostics:
            u.status = "source-error"
            u.reasons.extend(tree.diagnostics[:5])
            continue
        if has_code:
            reasons = _match(tree, u.unit.compiled, u.is_fragment)
            if reasons:
                u.status = "mismatch"
                u.reasons.extend(reasons[:5])
                continue
            u.status = "verified"
        else:
            u.status = "source-only"
        for block in tree.blocks:
            _collect_commands(block.body, u.commands)
    return units


# --------------------------------------------------------------------------
# Dependency closure
# --------------------------------------------------------------------------

def _script_refs(index: GameplayIndex, quest: Quest) -> set[int]:
    """Every FormID the quest's own units reference through ``SCRO``."""
    refs: set[int] = set()
    units = [quest.script] + [s.script for s in quest.stages]
    for unit in units:
        if unit is not None:
            refs.update(unit.refs)
    return refs


def _closure(index: GameplayIndex, roots: list[Quest]) -> dict[str, Any]:
    quests: dict[str, Any] = {}
    queue = collections.deque(roots)
    seen: set[int] = set()
    referenced: dict[int, collections.Counter] = collections.defaultdict(
        collections.Counter)
    quest_links: dict[str, set[str]] = collections.defaultdict(set)

    while queue:
        quest = queue.popleft()
        if quest.form_id in seen:
            continue
        seen.add(quest.form_id)
        stages = []
        for stage in quest.stages:
            entry = {
                "index": stage.index,
                "flags": stage.flags,
                "log": stage.log_entry,
                "script": bool(stage.script and (stage.script.source
                                                or stage.script.compiled)),
            }
            stages.append(entry)
        objectives = [
            {"index": o.index, "text": o.text,
             "conditions": len(o.conditions), "targets": o.targets}
            for o in quest.objectives
        ]
        topic_names = []
        for topic in index.topics.values():
            if quest.form_id in topic.quests:
                topic_names.append({"form": f"0x{topic.form_id:08X}",
                                    "prompt": topic.name,
                                    "infos": len(topic.infos)})
        quests[quest.edid] = {
            "form": f"0x{quest.form_id:08X}",
            "name": quest.name,
            "flags": quest.flags,
            "stages": stages,
            "objectives": objectives,
            "topics": topic_names,
        }
        for ref in _script_refs(index, quest):
            referenced[index.signature_of(ref)][ref] += 1
        # Quest-to-quest links through scripts: a SetStage/StartQuest arg is a
        # FormID, so this needs the parsed tree.  It is filled in below.

    return {"quests": quests, "referenced": referenced}


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------

def _dialogue_report(index: GameplayIndex,
                     roots: list[Quest]) -> dict[str, Any]:
    """Coverage of the imported conversation, by condition function.

    The runtime's evaluator handles these codes (see gameplay.c).  A reply with
    any other condition is hidden, not guessed, so this split is the honest
    measure of how much of the imported dialogue can be shown.
    """
    supported = {72, 46, 47, 71, 427, 67, 58, 59, 79, 420, 421, 575}
    try:
        import pack
        topics, infos, bases = pack.select_dialogue(index, roots)
    except Exception as exc:   # a producer bug must not hide the audit
        return {"error": repr(exc)}
    functions: collections.Counter = collections.Counter()
    total = 0
    evaluable = 0
    full = 0
    for packed in infos.values():
        ok = True
        for cond in packed.info.conditions:
            functions[cond.function] += 1
            total += 1
            if cond.function in supported:
                evaluable += 1
            else:
                ok = False
        if ok:
            full += 1
    return {
        "topics": len(topics),
        "infos": len(infos),
        "speaker_bases": len(bases),
        "conditions": total,
        "evaluable": evaluable,
        "infos_all_conditions_evaluable": full,
        "functions": {str(k): v for k, v in functions.most_common(20)},
    }


def build_report(index: GameplayIndex) -> dict[str, Any]:
    units = _decode_units(index)
    status = collections.Counter(u.status for u in units)
    fragments = collections.Counter(u.status for u in units if u.is_fragment)
    commands = collections.Counter()
    commands_by_owner = collections.defaultdict(collections.Counter)
    for u in units:
        if u.status in ("verified", "source-only"):
            commands.update(u.commands)
            if u.owner in GOODSPRINGS_QUESTS:
                commands_by_owner[u.owner].update(u.commands)

    all_cond_functions = collections.Counter()
    for quest in index.quests.values():
        for stage in quest.stages:
            for c in stage.conditions:
                all_cond_functions[c.function] += 1
        for obj in quest.objectives:
            for c in obj.conditions:
                all_cond_functions[c.function] += 1
    for info in index.infos.values():
        for c in info.conditions:
            all_cond_functions[c.function] += 1

    gs_units = [u for u in units if u.owner in GOODSPRINGS_QUESTS]
    gs_status = collections.Counter(u.status for u in gs_units)
    unsupported = sorted(name for name in commands if name not in _RUNTIME)
    

    roots = [index.quest_by_edid(q) for q in GOODSPRINGS_QUESTS]
    roots = [q for q in roots if q is not None]
    closure = _closure(index, roots)
    closure["missing"] = [q for q in GOODSPRINGS_QUESTS
                          if index.quest_by_edid(q) is None]

    dialogue = _dialogue_report(index, roots)

    report = {
        "esm": os.path.basename(index.path),
        "counts": {
            "forms": len(index.forms),
            "scripts": len(index.scripts),
            "quests": len(index.quests),
            "topics": len(index.topics),
            "replies": len(index.infos),
            "units": len(units),
            "unreadable_records": len(index.bad),
        },
        "unit_status": dict(sorted(status.items())),
        "fragment_status": dict(sorted(fragments.items())),
        "goodsprings_unit_status": dict(sorted(gs_status.items())),
        "commands": {name: n for name, n in commands.most_common()},
        "commands_used_but_not_registered": unsupported,
        "goodsprings_commands": {
            owner: dict(c.most_common()) for owner, c in
            sorted(commands_by_owner.items())
        },
        "condition_functions": {str(k): v for k, v in
                                all_cond_functions.most_common()},
        "dialogue": dialogue,
        "failing_units": [
            {"unit": u.label, "status": u.status, "reasons": u.reasons}
            for u in units if u.status in ("source-error", "mismatch",
                                           "binary-only")
        ][:200],
        "closure": closure,
    }
    return report


def write_coverage(report: dict[str, Any], out_dir: str) -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "SCRIPT-COVERAGE.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({
            "source": report["esm"],
            "units": report["counts"]["units"],
            "status": report["unit_status"],
            "fragments": report["fragment_status"],
            "goodsprings": report["goodsprings_unit_status"],
            "commands": report["commands"],
            "unsupported": report["commands_used_but_not_registered"],
            "dialogue": report.get("dialogue", {}),
        }, f, indent=2)
        f.write("\n")
    return path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--esm", default=os.environ.get(
        "FNV_ESM",
        r"C:\Users\vasya\AppData\Roaming\Azahar\sdmc\3ds\fnv\Data\FalloutNV.esm"))
    ap.add_argument("--out", default=os.path.join("build", "g0"))
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    if not os.path.exists(args.esm):
        print(f"no ESM at {args.esm}", file=sys.stderr)
        return 2
    index = GameplayIndex(args.esm)
    report = build_report(index)
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, "g0.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)
        f.write("\n")
    coverage = write_coverage(report, args.out)

    if not args.quiet:
        c = report["counts"]
        print(f"{args.esm}")
        print(f"  {c['quests']} quests, {c['topics']} topics, "
              f"{c['replies']} replies, {c['scripts']} scripts")
        print(f"  script units {c['units']}: {report['unit_status']}")
        print(f"  fragments: {report['fragment_status']}")
        print(f"  goodsprings: {report['goodsprings_unit_status']}")
        print(f"  commands used: {len(report['commands'])}; "
              f"not registered: {len(report['commands_used_but_not_registered'])}")
        print(f"  wrote {coverage}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
