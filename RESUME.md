# RESUME: gameplay foundation (G0/G2)

Date: 2026-11-14. Status: **G0 done, G2 foundation done, runtime wiring next**.

Read this before touching gameplay. It says what exists, what is proven, what is
not, and the one next task. The wider programme is
`docs/PLAN-gameplay-core.md`; the licence decision is
`docs/UPSTREAM-GAMEPLAY.md`; the slice is `docs/GOODSPRINGS-SLICE.md`.

## 1. What this session delivered

Python (`tools/gameref/`, 165 tests):

- `esm.py`, `records.py` — read `QUST`, `DIAL`, `INFO`, `SCPT`, `CTDA` from the
  user's ESM, with stage fragments, objectives, reply links, speakers and
  INFO's two script slots.
- `script_source.py` — parse the authored script source (full scripts and
  fragments). 10,147/10,844 units agree with their compiled control flow.
- `bytecode.py` — structural `SCDA` decoder, used as the cross-check.
- `commands.py` — parses `script_host.h`; no duplicate command table.
- `pack.py` — compiles runnable units into a `G6M1` pack.
- `audit.py` — G0 report, `SCRIPT-COVERAGE.json`, Goodsprings closure.

C (`platform/fnvload/`, host tests):

- `script_ir.h`, `script_vm.c` — versioned stack IR and a bounded interpreter
  (fixed stack, 4096 steps, bounds-checked jumps, structured failures).
- `script_host.h/.c` — the implemented command registry (79 commands) and its
  fingerprint.
- `gameplay.h/.c` — G6M loader, canonical quest state, command implementations,
  clock, quest-script tick, structured refusal when the world lacks an
  operation.
- `tests/test_script_vm.c` (51 checks), `tests/test_gameplay.c` (42 checks; with
  `G6M_REAL_PACK` it runs the real Goodsprings scripts, 61 checks).

Docs: `UPSTREAM-GAMEPLAY.md`, `GAMEPLAY-MATRIX.md`, `GOODSPRINGS-SLICE.md`,
`PARITY-REPORT.md`, `PERFORMANCE.md`, `formats/G6M.md`,
`decisions/0001-gameplay-pack.md`, `SCRIPT-COVERAGE.json`.

**Not done:** no runtime wiring, no dialogue pack section, no save of the new
state, no gameplay parity claim.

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

**G6M v2: the dialogue section, plus the condition evaluator it needs.**

1. Add the section to `docs/formats/G6M.md` and `pack.py`: topics (FormID,
   prompt, priority, quests) and INFO records (responses, conditions, links,
   speaker, begin/end script uids).
2. Pack the topics reachable from the Goodsprings quest set (GREETING plus the
   linked conversation graph).
3. Implement `gameplay_eval_condition()` with the three-valued logic from
   `tools/gameref/conditions.py`, using `GmpWorld` callbacks for the facts
   (base form, faction, item count, cell).
4. Implement reply selection and link traversal in `gameplay.c`, then feed the
   existing lower-screen dialogue UI from it in `game.c`.
5. Prove the Sunny campfire chain: original text, `Couldn't hurt.`, `VCG03`
   stage 10, no fixture.

Do not start by wiring `GmpWorld` to `game.c` in isolation: without dialogue the
quests cannot start from play, and the temptation is to add a debug command that
fakes the chain.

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

- 32 of 138 packed units are refused with reasons (unimplemented commands,
  unresolved identifiers, reference-owned variables). Their list is in
  `build/g0/gameplay.g6m.json`; do not hide it.
- Integer/float coercion and integer division are documented hypotheses.
- The VM has no continuations; a script either finishes within its budget or
  stops. That is deliberate for the first gate.
- `GetHealthPercentage`, `GetDestroyed`, `GetPlayerTeammate`,
  `GetFactionRank` are refused rather than approximated.
- AI/audio/image-space commands are accepted no-ops and traced; they are not
  parity (`GAMEPLAY-MATRIX.md`).

## 6. Working-tree caution

The tree contains uncommitted work from other sessions (renderer/LOD/world).
This session's commit contains only the gameplay files listed in §1 and the
docs; it deliberately does not stage `docs/HANDOFF.md`, `game.c`, `npc.c` or
other in-flight files. `docs/HANDOFF.md` still needs a merge of this RESUME
entry by whoever owns those changes.
