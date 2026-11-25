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
| Conditions (`CTDA`) | yes: raw records in the pack | `gameplay.c` evaluator (12 functions, three-valued) | dialogue + stage scripts | quest vars/globals via `GAMEPLAY` | `test_gameplay`, real-pack chain | **partial** — dialogue conditions work; AI/marker conditions are not wired |
| Death, respawn | n/a | `game_state.c`, `npc.c` | area + world | `dead` cleared on load | `test_npc`, `test_save` | no — our 180-frame respawn is diagnostic |
| NPC bodies, pose, hitboxes | yes (C3M from NPC_/CREA) | `character.c`, `character_set.c`, `hitbox.c` | area + world | no (bodies are assets) | `test_character`, `test_character_set`, `test_hitbox` | partial — procedural pose, not authored KF |
| Hostile melee combat | yes (aggression flags) | `npc.c` | area + world | health/dead | `test_npc`, `test_combat` | partial — no packages or factions |
| Quests | **yes** (QUST from the ESM) | `gameplay.c` (state, stage scripts), `quest.c` (diagnostic) | area + world | yes: `GAMEPLAY` (stage/flags/objectives/vars) | `test_gameplay` (synthetic + real), `test_save` | **partial** — stages, objectives and result scripts from the data; objectives not yet in the Pip-Boy |
| Dialogue | **yes** (DIAL/INFO) | `dialogue.c` (UI) + `gameplay.c` (selection, conditions, result scripts) | area + world | yes: `GAMEPLAY` said-once FormIDs; no mid-dialogue save | `test_dialogue` (96; real pack adds checks), `test_gameplay` | **partial** — original text, choices, links, conditions and result scripts; no voice/lip, no save of the open continuation |
| Dialogue camera | n/a | `dialogue_camera.c`, `game.c`, `world_run.c` | area + world | no (pose only) | `test_dialogue_camera` (40) | **partial** — bounds-derived head target, obstacle fallback; hardware pending |
| Dialogue body tier (HQ) | yes (ESM/BSA → C3M, 512px) | `character_detail.c`, `character_set.c` | area + world | no (derived assets; one body per conversation) | `test_character_detail` (72), `test_character` (111) | **partial** — same skeleton/procedural pose, larger textures; FaceGen morphs/outfit editing not supported |
| Dialogue voice | yes (OGG from `Fallout - Voices1.bsa`) | `dialogue_voice.c`, `audio.c` | area only | no (stream) | `test_dialogue_voice` (32), `test_dialogue` voice hooks | **partial** — original line audio; no lip-sync; world mode has no audio |
| Background scene cache | n/a | none | no | no | — | **refused** — no depth texture in Citro3D/PICA200 path; see `docs/DIALOGUE-CACHE.md` |
| Script engine | yes (`script_source.py`/`records.py` decode source and bytecode; `pack.py` compiles) | `script_vm.c` (IR), `gameplay.c` (quests, host commands, clock), `script_host.c` (registry) | **yes** — `game.c` loads the pack, ticks quests and routes dialogue | quest vars/reputation/XP via `GAMEPLAY` | `test_script_vm` (51), `test_gameplay` (130), corpus audit 10,147/10,844 units verified | **partial** — original units run, but only the implemented command subset |
| Factions, reputation | no | none | no | no | — | none |
| AI packages, schedules | no (PACK decoded only by records tooling) | `npc.c` has a fixed wander/attack loop | area + world | position/health | `test_npc` | none |
| Navigation, pathfinding | no | straight-line steering in `npc.c` | area + world | — | `test_npc` | none |
| Barter, services | no | none | no | no | — | none |
| Lockpick, hack, terminals | no | terminal prompt text only (`top_ui*`) | UI only | no | `test_top_ui` | none |
| Time, wait/sleep | no | none | no | no | — | none |
| Crafting | no | none | no | no | — | none |
| VATS | no | tutorial message text only (`top_ui.c`) | UI only | no | `test_top_ui` | none |
| Save/load (CES1) | n/a | `save_game.c`, section modules, `save_gameplay.c` | area + world | yes (format 2 adds `GAMEPLAY`) | `test_save` (274; historical POSIX rename issue documented in `docs/PLAN-gameplay-recovery.md` §3.1) | n/a |

## What this delivery changed

This delivery is D1–D4 of `docs/PLAN-dialogue-completion.md`:

* Full reply lists (32 slots, pack max is 17), scrolling with visible
  position markers, wrapped replies and paged speaker text; reading (L/R) is
  separate from confirming (A).
* Imported quest state, objective masks, variables, reputation, XP, the
  dialogue clock and said-once INFO FormIDs persist in a versioned `GAMEPLAY`
  section. Incompatible/truncated payloads are rejected before commit; loading
  does not run scripts. Saving inside a conversation is refused explicitly.
* `gameplay_tick()` is gated by the pause stack in both game modes; result
  scripts still run synchronously with the world frozen. Speaker death/removal
  closes the conversation and releases its pause reason.
* One-shot dialogue camera in area and world with ray/terrain fallback.
* `test_dialogue` has a synthetic G6M fixture (3 lines, 691-character line, 17
  links), `test_dialogue_camera` is new, and `test_gameplay` covers the
  persistence round trip.

The gameplay pack is now
loaded by `game.c`, quest scripts tick, and the lower-screen conversation is
driven by the shipped topics and replies. It still does **not** show real
objectives in the Pip-Boy, and no row above is full parity.

Python (`tools/gameref/`):

* `esm.py` — group-aware ESM reader with compression and `XXXX`.
* `records.py` — decoders for `SCPT`, `QUST`, `DIAL`, `INFO`, `CTDA`,
  including stage fragments, objective conditions, reply links (`TCLT`),
  continuations (`TCFU`), speakers (`ANAM`), voice types (`VTCK`) and the two
  INFO script slots.
* `script_source.py` — parser for the shipped script source, fragments included.
* `bytecode.py` — structural decoder + control-flow counts, used to verify the
  parser against the compiler.
* `commands.py` — parses the C command table (no second copy) for arity and
  registry fingerprint.
* `pack.py` — compiles source-derived units and selects the dialogue closure
  (GREETING replies for the quests' actors, then `TCLT`/`TCFU` links).
* `audit.py` — the G0 report, `SCRIPT-COVERAGE.json`, the Goodsprings closure
  and dialogue condition coverage.

C (`platform/fnvload/`):

* `script_ir.h` — the IR contract and its version.
* `script_host.h/.c` — the command registry and its fingerprint.
* `script_vm.c` — the bounded interpreter.
* `gameplay.h/.c` — pack loader (v2), canonical quest and dialogue state,
  condition evaluator, host commands, clock, quest tick.
* `dialogue.c` — live conversation mode over `gameplay`; the hand-written tree
  is used only when no pack is loaded.
* `game.c` — loads `sdmc:/3ds/fnvviewer/gameplay.g6m`, supplies `GmpWorld` over
  the actor pool and inventory, ticks quests, and passes the actor's reference
  and base form to dialogue.
* `tests/test_script_vm.c`, `tests/test_gameplay.c`, `tests/test_dialogue.c` —
  host tests; the gameplay and dialogue tests also run against the real pack
  when `G6M_REAL_PACK` points at one.

## How to reproduce the numbers

```powershell
py -3 -m unittest discover -s tools/gameref -p "test_*.py"
py -3 tools/gameref/audit.py --out build/g0
py -3 tools/gameref/pack.py --out build/g0/gameplay.g6m
```

The audit and pack need `FalloutNV.esm`; `FNV_ESM` overrides the default path.
Their output contains derived facts only and is written under `build/`, never
committed.

The C tests take the pack as an environment variable so CI does not need the
game files:

```bash
G6M_REAL_PACK=$PWD/build/g0/gameplay.g6m \
    platform/fnvload/tests/test_gameplay
G6M_REAL_PACK=$PWD/build/g0/gameplay.g6m \
    platform/fnvload/tests/test_dialogue
```
