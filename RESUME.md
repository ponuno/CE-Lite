# RESUME: gameplay foundation (G0/G2)

Date: 2026-11-14. Status: **G0 done, G2 foundation done, runtime wiring next**.

Read this before touching gameplay. It says what exists, what is proven, what is
not, and the one next task. The wider programme is
`docs/PLAN-gameplay-core.md`; the licence decision is
`docs/UPSTREAM-GAMEPLAY.md`; the slice is `docs/GOODSPRINGS-SLICE.md`.

## 1. What this session delivered

Python (`tools/gameref/`, 165 tests):

- `esm.py`, `records.py` — read `QUST`, `DIAL`, `INFO`, `SCPT`, `CTDA` from the
  user's ESM, with stage fragments, objectives, reply links (`TCLT`),
  continuations (`TCFU`), speakers, voice types and INFO's two script slots.
- `script_source.py` — parse the authored script source (full scripts and
  fragments). 10,147/10,844 units agree with their compiled control flow.
- `bytecode.py` — structural `SCDA` decoder, used as the cross-check.
- `commands.py` — parses `script_host.h`; no duplicate command table.
- `pack.py` — compiles runnable units and selects the dialogue closure into a
  `G6M1` v2 pack.
- `audit.py` — G0 report, `SCRIPT-COVERAGE.json`, Goodsprings closure and
  dialogue condition coverage.

C (`platform/fnvload/`, host tests):

- `script_ir.h`, `script_vm.c` — versioned stack IR and a bounded interpreter
  (fixed stack, 4096 steps, bounds-checked jumps, structured failures).
- `script_host.h/.c` — the implemented command registry and its fingerprint.
- `gameplay.h/.c` — G6M v2 loader, canonical quest and dialogue state, the
  `CTDA` evaluator, host commands, clock, quest-script tick.
- `dialogue.c` — live conversation over the pack; the hand-written tree is
  diagnostic-only when no pack is loaded.
- `game.c` — loads `sdmc:/3ds/fnvviewer/gameplay.g6m`, provides `GmpWorld` over
  the actor pool/inventory, ticks quests, and hands the actor's reference/base
  form to dialogue.
- `tests/test_script_vm.c` (51 checks), `tests/test_gameplay.c` (66 synthetic,
  101 with the real pack), `tests/test_dialogue.c` (53; 59 with the real pack).

Docs: `UPSTREAM-GAMEPLAY.md`, `GAMEPLAY-MATRIX.md`, `GOODSPRINGS-SLICE.md`,
`PARITY-REPORT.md`, `PERFORMANCE.md`, `formats/G6M.md`,
`decisions/0001-gameplay-pack.md`, `SCRIPT-COVERAGE.json`.

**Not done:** no persistence of the imported quest/dialogue state, no Pip-Boy
objectives from the pack, no voice/lip, no crafting, no parity claim.

## 2. Verified on this tree

```powershell
py -3 -m unittest discover -s tools/gameref -p "test_*.py"   # 165 OK
py -3 tools/gameref/audit.py --out build/g0                   # G0 numbers
py -3 tools/gameref/pack.py --out build/g0/gameplay.g6m       # 138 units, 106 runnable
```

```bash
make -C platform/fnvload/tests run
G6M_REAL_PACK=$PWD/build/g0/gameplay.g6m platform/fnvload/tests/test_gameplay
```

The real-pack run proves these original scripts execute: `VMS16b` stages
10/20/70/100 (objectives, enable, AddItem, factions, quest completion), `VCG03`
stage 10 (item-count variable + six enables), `VCG02` stage 10 (ForceActiveQuest,
SetAlly, variable write).

## 3. Next task (one, concrete)

**Persist the imported state in CES1 and show it in the Pip-Boy.**

1. Add a versioned save section for the gameplay module: quest stage, stage
   bits, objective bits, script variables, reputation, XP, the dialogue
   said-once set, and the clock.
2. Keep old CES1 saves loadable: absent section = zeroed gameplay state.
3. Rebuild the DATA tab from `gameplay_quest_at()` instead of the hand-written
   `quest.c` table; keep the old table only as the no-pack fallback.
4. Add a host test for the round trip and a real-pack test that saves after the
   Sunny conversation, reloads, and confirms the reply is not offered again.
5. Then route kill/item/door events into the quest hooks so `VCG02`/`VCG03`
   progress outside dialogue.

Do not start by adding a player-facing debug command that sets stages: the pack
and the dialogue now start `VCG02` from the original reply, so the fixture is
no longer needed for that step.

## 4. Blockers / decisions needed

- **Dialogue UI layout.** The existing `dialogue.c` tree is hand-written; moving
  to topics/replies changes its state machine and the `top_ui_dialogue` renderer.
  Keep the renderer, replace the data source.
- **CES1 save layout.** Quest state is currently the hand-written `quest.c`
  table. Real quests need stage/objective/var persistence; write a new section
  with a version rather than overloading the old one, and keep old saves
  loadable.
- **Reference mapping.** `GmpWorld` needs a FormID -> runtime NPC/ref lookup.
  `npc.c` stores ids; check whether both the base form and the placed reference
  are present before promising `SetEnemy`/`Enable` parity.
- **No licence decision has been made** for GPL-3.0 reuse. Do not import
  NVForever code until `docs/UPSTREAM-GAMEPLAY.md` §1 is updated.

## 5. Known limits of the current code

- 146 of 435 packed script units are refused with reasons (unimplemented
  commands, unresolved identifiers, reference-owned variables); their list is
  in `build/g0/gameplay.g6m.json`. Do not hide it.
- Dialogue condition coverage: 1,329/1,492 conditions (89%), 639/781 replies
  fully evaluable. Unknown functions hide the reply; they do not pass.
- The "said once" flag is a data hypothesis; it is honoured in RAM, not saved.
- Greeting selection is first-passing-in-record-order; the original selector's
  exact ordering is not reproduced.
- Integer/float coercion and integer division are documented hypotheses.
- The VM has no continuations; a script either finishes within its budget or
  stops.
- `GetHealthPercentage`, `GetDestroyed`, `GetPlayerTeammate`,
  `GetFactionRank`, locks/doors, factions and voice-at-runtime are refused
  rather than approximated.
- AI/audio/image-space commands are accepted no-ops and traced; they are not
  parity (`GAMEPLAY-MATRIX.md`).

## 6. Working-tree caution

The tree contains uncommitted work from other sessions (renderer/LOD/world) and
`game.c` is one of those shared files. This session's commit therefore contains
the gameplay data/tooling, the VM/host/quest/dialogue modules, the tests and the
docs, but **not** `game.c` or the two Makefiles: their wiring hunks live in the
working tree next to the in-flight render/world changes and must be committed
with that WIP. A fresh checkout builds the modules and host tests; it does not
load the pack or route dialogue until that wiring is committed.

Also note `docs/HANDOFF.md` has other sessions' uncommitted edits; this RESUME
entry replaces a HANDOFF merge for now.
