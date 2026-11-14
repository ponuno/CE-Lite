# Gameplay matrix: imported / implemented / wired / saved / tested / parity

Status: **honest snapshot**, 2026-11-14. One row per mechanic; a row is not a
claim of parity unless the last column says so.

Legend for the first five columns:

* **imported** — the mechanic's data comes from the user's ESM/BSA. "hand" means
  the runtime has a hard-coded table and the record is not read yet.
* **runtime** — the code that owns the mechanic (platform-neutral module).
* **wired** — reachable from actual play (area or world), not only from a test.
* **saved** — the state survives a CES1 save/load.
* **tested** — host test suite and its status on this tree.

| Mechanic | Imported | Runtime | Wired | Saved | Tested | Original parity |
|---|---|---|---|---|---|---|
| Movement, collision, doors | yes (G5M/W5M/F3M geometry) | `player.c`, `physics*`, `world.c`, `stream.c` | area + world | position via player section | `test_physics`, `test_character` | **no** — our capsule/solver, not FNV physics |
| Weapons, ammo, reload, spread | yes (WEAP/AMMO where converted) | `combat.c`, `item.c`, `item_catalog.c`, `inventory_runtime.c` | area + world | inventory + weapon condition | `test_combat`, `test_pipboy` | **partial** — formulas are ours, not verified against the game |
| Melee | yes (weapon records) | `combat.c` | area + world | weapon condition | `test_combat` | partial |
| Pickups, containers | yes (REFR + CNTO/LVLI) | `loot.c`, `physics_interaction.c`, `item.c` | area + world | `SAVE_REF_PICKED` | `test_loot`, `test_npc` | **partial** — loot tables fall back to our RNG where CNTO is absent |
| Effects (muzzle, tracer, blood) | no | `effects.c` | area + world | no (cosmetic) | `test_effects` | no — presentation only |
| Actor values / health | hand (50 HP actors) | `npc.c`, `game_state.c`, `character.c` | area + world | NPC health | `test_npc` | **no** — no SPECIAL/skills yet |
| Conditions (`CTDA`) | **report only** (`tools/gameref/conditions.py` evaluates a snapshot; `ctda_probe.py` counts the corpus) | none in the runtime | no | no | `tools/gameref/test_conditions.py` (49) | **no** — dialogue/quest conditions are not evaluated in game |
| Death, respawn | n/a | `game_state.c`, `npc.c` | area + world | `dead` cleared on load | `test_npc`, `test_save` | no — our 180-frame respawn is diagnostic |
| NPC bodies, pose, hitboxes | yes (C3M from NPC_/CREA) | `character.c`, `character_set.c`, `hitbox.c` | area + world | no (bodies are assets) | `test_character`, `test_character_set`, `test_hitbox` | partial — procedural pose, not authored KF |
| Hostile melee combat | yes (aggression flags) | `npc.c` | area + world | health/dead | `test_npc`, `test_combat` | partial — no packages or factions |
| Quests | **hand** (`quest.c` ships three Goodsprings tests) | `quest.c` | area + world | `save_quests.c` (stage = completed objectives) | `test_quest` (85) | **none** — the real QUST records are decoded by `tools/gameref/records.py` but not loaded by the runtime |
| Dialogue | **hand** (`dialogue.c` builds a tree from NPC flags) | `dialogue.c`, `top_ui_dialogue.c` | area + world | no | `test_dialogue` | **none** — real DIAL/INFO text, conditions and links are decoded by `tools/gameref/records.py` but not shown |
| Script engine | — | **none in the runtime.** `tools/gameref/script_source.py` parses the original source; `bytecode.py` decodes the compiled units; `audit.py` checks them against each other | no | no | 41 parser + 15 bytecode tests; corpus audit 10,232/10,844 units verified | **not started in C** |
| Factions, reputation | no | none | no | no | — | none |
| AI packages, schedules | no (PACK decoded only by records tooling) | `npc.c` has a fixed wander/attack loop | area + world | position/health | `test_npc` | none |
| Navigation, pathfinding | no | straight-line steering in `npc.c` | area + world | — | `test_npc` | none |
| Barter, services | no | none | no | no | — | none |
| Lockpick, hack, terminals | no | terminal prompt text only (`top_ui*`) | UI only | no | `test_top_ui` | none |
| Time, wait/sleep | no | none | no | no | — | none |
| Crafting | no | none | no | no | — | none |
| VATS | no | tutorial message text only (`top_ui.c`) | UI only | no | `test_top_ui` | none |
| Save/load (CES1) | n/a | `save_game.c` and section modules | area + world | yes | `test_save` (one historical failure under injected rename faults — see `docs/PLAN-gameplay-recovery.md` §3.1) | n/a |

## What this delivery changed

Nothing in the runtime. This delivery is the G0/G2 data foundation:

* `tools/gameref/esm.py` — group-aware ESM reader with compression and `XXXX`.
* `tools/gameref/records.py` — decoders for `SCPT`, `QUST`, `DIAL`, `INFO`,
  `CTDA`, including stage fragments, objective conditions, response links and
  the two INFO script slots.
* `tools/gameref/script_source.py` — parser for the shipped script source,
  fragments included.
* `tools/gameref/bytecode.py` — structural decoder + control-flow counts, used
  to verify the parser against the compiler.
* `tools/gameref/commands.py` — arity for commands the parser must split, and
  the host-command list the C registry must implement.
* `tools/gameref/audit.py` — the G0 report and `SCRIPT-COVERAGE.json`.

The runtime wiring is the next stage and is tracked in
`docs/GOODSPRINGS-SLICE.md` and `RESUME.md`.

## How to reproduce the numbers

```powershell
py -3 -m unittest discover -s tools/gameref -p "test_*.py"
py -3 tools/gameref/audit.py --out build/g0
```

The audit needs `FalloutNV.esm`; `FNV_ESM` overrides the default path. Its
output contains derived facts only and is written under `build/`, never
committed.
