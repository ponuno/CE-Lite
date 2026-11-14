# Parity report: original game vs CELite

Date: 2026-11-14. Status: **data parity only; no runtime parity claimed.**

This file records what has actually been compared. A missing row is not a pass.
The plan's rule applies: a unit test, an imported record or a plausible-looking
screen is not original parity.

## 1. Comparison method

| Level | Method | Evidence |
|---|---|---|
| Script structure | Parse the shipped source into a tree, decode the shipped compiled bytes, compare control-flow counts per unit | `tools/gameref/audit.py`; 10,147/10,844 units agree |
| Script effects | Run the real stage/quest scripts through the C VM with a fake world and assert stages, objectives, variables, items and faction calls | `platform/fnvload/tests/test_gameplay.c` with `G6M_REAL_PACK` |
| Quest data | Compare packed stage count, objective count and texts against the records decoded from the ESM | pack report + `records.py` tests |
| Runtime behaviour | **not compared** — the gameplay pack is not wired into `game.c` | open |

## 2. Script units

From the shipped `FalloutNV.esm`:

| Status | Units | Meaning |
|---|---:|---|
| verified | 10,147 | source tree and compiled control flow agree; executable if the commands resolve |
| mismatch | 8 | source and bytecode disagree; **not executed** |
| source-error | 288 | source does not parse under this grammar; not executed |
| source-only | 169 | no compiled bytes; tree accepted but unverified |
| empty | 231 | nothing to run |
| binary-only | 1 | compiled bytes but no source; not executed |

Goodsprings quest set: 61 verified, 4 source-only, 0 mismatch, 0 source-error.

The 8 mismatches are named in the audit output. They are irregular source such
as `elseif` after `endif` and `set x == 1`. They are reported, not guessed at.

## 3. Stage-script effects observed with the real pack

These came from `G6M_REAL_PACK=build/g0/gameplay.g6m test_gameplay`:

| Quest | Stage | Observed in CELite | Original expectation |
|---|---:|---|---|
| VMS16b | 10 | objective 10 displayed | same text from `NNAM` |
| VMS16b | 20 | objective 20 displayed; one reference enabled | `GoodspringsPowderGangMarker.Enable` |
| VMS16b | 70 | objective 60 completed; items added | `SetObjectiveCompleted 60 1`, `AddItem` lines |
| VMS16b | 100 | all objectives completed; quest stopped | `CompleteAllObjectives`, `StopQuest` |
| VCG03 | 10 | `nHealingPowdersAtStart` written; six references enabled | item count + six `Enable`s |
| VCG02 | 10 | `ForceActiveQuest`; `SetAlly` calls; variable write | same source |
| Sunny dialogue | reply 0x15D97F → 0x15F507 → "Couldn't hurt." → 0x15D97E | original text and choices; VCG03 stage 10 and objective 10 set; VCG02 completed; +50 XP |

What this does *not* show: that the game and CELite produce the same event order
in a live session, that every reply the original shows is offered (89% of the
selected conditions are evaluable, so some are hidden), or that rewards and
inventory end up identical. Those need a capture.

## 4. Known hypotheses (not parity)

| Area | Hypothesis | How it could be wrong |
|---|---|---|
| Integer/float coercion | int stays int; any float promotes; integer division truncates | the engine may promote division to float; untested beyond the slice |
| Quest-script cadence | every 0.25 s while running | the engine's processing interval may differ per quest/flag |
| Timescale | 30 game seconds per real second | a setting, not confirmed for this build |
| INFO script slots | first runs on selection, second when the reply is done | ordering observed in data, not yet in play |
| `AddReputation` | stored as a signed value per faction | the engine's three arguments may mean amount/rank differently |
| Command no-ops | AI/audio/image-space commands are accepted and traced | they have no engine effect here; the matrix says so |
| `SetStage` on a quest outside the pack | refused (script stops) | the original would continue; the pack must include the dependency instead |

## 5. Next comparisons

1. Dialogue: compare the full reply set and order with a capture from the
   original; the text and choices for the Sunny conversation already match the
   records, but hidden replies (unevaluable conditions) must be counted.
2. Inventory and reward after `VMS16b` completion: exact item counts and caps.
3. Stage/event trace from a scripted original session versus CELite's notify
   trace.
4. Save/load: same stage, objective and said-once state after a round trip.

Until then, `docs/GAMEPLAY-MATRIX.md` keeps every mechanic at its current
(non-parity) verdict.
