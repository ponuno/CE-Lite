# Goodsprings slice: original records, route and current state

Status: **in progress**, 2026-11-14. This is the acceptance document for the
Goodsprings vertical slice. It separates what is proven from what is planned;
nothing here is a parity claim.

## 1. Scope

The pack is built from the user's `FalloutNV.esm` and contains the Goodsprings
quest closure:

| EDID | FormID | Title | Stages | Objectives |
|---|---|---:|---:|---:|
| `VCG01` | `0x00104C1C` | Ain't That a Kick in the Head | 38 | 4 |
| `VCG02` | `0x0010A214` | Back in the Saddle | 10 | 9 |
| `VCG03` | `0x0015D912` | By a Campfire on the Trail | 2 | 4 |
| `VMS16` | `0x00104EAE` | Ghost Town Gunfight | 10 | 10 |
| `VMS16b` | `0x0015EC5B` | Run Goodsprings Run | 6 | 8 |
| `VFreeformGoodsprings` | `0x00104C66` | Goodsprings Dialogue | 0 | 0 |
| `CGTutorial` | `0x00059C85` | Chargen tutorial (dependency) | 28 | 0 |
| `VCG00` | `0x00102037` | Chargen (dependency) | 38 | 0 |

Why these: `VCG01`/`VCG02`/`VCG03` are the opening chain, `VMS16`/`VMS16b` are
the two sides of the Powder Ganger showdown, `VFreeformGoodsprings` owns the
town's dialogue, and `CGTutorial`/`VCG00` are the only other quests the scripts
call `SetStage`/`StopQuest` on. Any further dependency is a converter error, not
a silent omission (the pack report lists every refused unit with its reason).

## 2. The intended route

```text
Sunny at the campfire
  → original reply "Couldn't hurt." (INFO 0x15D97E)
  → VCG03 stage 10          [script: count powders, enable herbs/critters]
  → find Broc Flower + Xander Root
  → return to Sunny         [INFO 0x15D97D: objective 20 done, 30 shown]
  → craft Healing Powder at the campfire
  → meet Trudy at the saloon [INFO 0x104C5B: objective 40 done, quest complete]
```

The chain was chosen because it is the smallest Goodsprings quest that exercises
dialogue, a stage script, item counting, objective display, a cell transition
and a reward, without requiring the Powder Ganger AI packages.

## 3. What is verified today

### 3.1 Data

`python tools/gameref/audit.py --out build/g0` over the shipped file:

- 10,147 of 10,844 script units have their source tree checked against the
  compiler's control flow; 8 disagree, 288 sources do not parse, 231 are empty,
  169 are source-only and 1 has bytecode but no source.
- All 61 Goodsprings units that have code are verified; 4 are source-only and
  none are mismatched.
- The 8-quest pack: 435 units, 289 runnable, 401 topics, 781 replies, 1,895
  strings, 180 forms (203 KiB).
- Refused units and reasons are in `build/g0/gameplay.g6m.json`. The main
  reasons are commands this build does not implement (`EnablePlayerControls`,
  `SetTagSkills`, ...), unresolved identifiers from records not in the pack
  (`GetPlayerName`, `VCG01DocGiveMirror`, ...) and reference-owned variables
  (`player.IsSneaking`).

### 3.2 Script execution

`platform/fnvload/tests/test_gameplay` builds a synthetic pack and checks the
loader, VM, quest state, stage recursion, objective bits, item counts, the quest
tick and structured failures. With `G6M_REAL_PACK` pointing at the generated
pack it also runs the original Goodsprings scripts through a fake world:

- `VMS16b` stage 10 displays objective 10; stage 20 displays objective 20 and
  enables `GoodspringsPowderGangMarker`; stage 70 completes objective 60 and
  adds items through `AddItem`; stage 100 completes all objectives and stops the
  quest.
- `VCG03` stage 10 reads `Player.GetItemCount NVHealingPowder`, stores it in
  `VCG03.nHealingPowdersAtStart` and enables the six herb/critter references.
- `VCG02` stage 10 runs `ForceActiveQuest`, `SetAlly` and its variable write.
- The Sunny transition: reply 0x15D97F → `TCFU` 0x15F507 → choice
  "Couldn't hurt." → INFO 0x15D97E. Its end script completes VCG02, awards 50
  XP, displays VCG03 objective 10 and sets stage 10 (the stage script then
  writes the powder count and enables the quest references).

These are the game's real stage scripts, not hand-written equivalents.

### 3.3 Dialogue

`platform/fnvload/tests/test_dialogue` with `G6M_REAL_PACK` opens a live
conversation through the lower-screen path:

```
Cheyenne, stay. Don't worry, she won't bite unless I tell her to.
  1. Doc Mitchell said you could teach me to survive in the desert.
  2. I need to get to Primm. Can you suggest a route?
  3. I'm a little short on caps. I don't suppose there's any work available?
  4. What do you do around here?
```

Selecting the first line plays the original response ("Yeah, I guess there's a
thing or two I could show you...") and starts `VCG02` through the INFO result
script. The texts, choices and links are the shipped records; conditions are
evaluated by the runtime.

Condition coverage for the imported conversation: 1,329 of 1,492 conditions
(89%) are evaluable, covering 639 of 781 replies; a reply with an unevaluable
condition is hidden rather than guessed.

## 4. What is not done

| Step of the route | Blocker |
|---|---|
| Crafting Healing Powder | no crafting system (G6) |
| Finishing `VCG02`'s gecko/bottle steps | the triggers are not routed into the quest state yet; dialogue and stage scripts work |
| Trudy's completion line | reply is packed; reaching it needs the `VCG03` crafting step |
| Save/load of stage/objective/said-once state | not written into CES1 yet; a reload restarts the imported dialogue |
| Pip-Boy objectives from real quests | the DATA tab still reads the hand-written `quest.c` table; imported objectives only raise a top-screen notification |
| Voice, lip and authored animation | not implemented and not claimed |
| NPC death/item events into quests | `GetDead`/`GetItemCount` work through `GmpWorld`, but kills and pickups do not yet call quest hooks (quest GameMode scripts do poll) |

## 5. Development fixture

For unit and host tests only, the slice can be started explicitly:

```c
gameplay_start_quest(0x0015D912);      /* VCG03 */
gameplay_set_stage(0x0015D912, 10);
```

This is a fixture, not evidence that the new-game chain works. It must not be
used during acceptance, and it must not be exposed as a player-facing command.

## 6. Next checkpoints

1. Persist stage/objective/variable/said-once state in CES1 with a new versioned
   section, and show the imported objectives in the Pip-Boy DATA tab.
2. Route kills, item pickups and door transitions into the quest hooks so
   `VCG02`'s gecko steps and `VCG03`'s herb hand-in work without dialogue
   polling.
3. Add the crafting interaction for the campfire (G6) to finish `VCG03`.
4. Exercise the slice in the emulator, capture the trace, and compare it with an
   original screenshot/log before claiming parity.
5. Measure the VM/quest/dialogue tick cost separately from render/physics, per
   `docs/PERFORMANCE.md`.

## 7. Reproduce

```powershell
py -3 tools/gameref/audit.py --out build/g0
py -3 tools/gameref/pack.py --out build/g0/gameplay.g6m
py -3 -m unittest discover -s tools/gameref -p "test_*.py"
```

```bash
make -C platform/fnvload/tests run
G6M_REAL_PACK=$PWD/build/g0/gameplay.g6m platform/fnvload/tests/test_gameplay
```
