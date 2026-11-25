# Character controls, items and gunplay

Status: **implemented in the stage-5 playable slice**. Canonical for the
player controller, item pickups, weapons, ammo and the runtime inventory.

Related documents:

- `docs/PHYSICS.md` - dynamic bodies, pickups and the grab/throw path.
- `docs/NPC.md` - actor capsules, damage and death.
- `docs/TOP-UI.md` - crosshair, prompts, hit marker and ammo HUD.
- `docs/PIPBOY.md` - the ITEMS screen and the provider vtable.
- `docs/SAVE.md` - CES1 inventory, player and world-reference sections.

---

## 1. Controls

The map follows the original game's action set where the 3DS has a matching
input.  The reference for the action semantics is the FNV decompilation
(`momusdigital/fnv_decomp`):

- `src/staging/blk_00920000_od.cpp` - the player control update: actions 0-3
  are movement, 4 attack, 5 activate, 6 aim/block, 7 draw/holster, 8 crouch,
  9 run, 12 jump and 18 reload; `PlayerCharacter_ForcePhysicsGrabDrop()` and
  `PlayerCharacter_HandlePhysicsGrab()` are the grab path.
- `src/fallout_shared/combatformulas.cpp` - `GetWeaponHealthConditionMultiplier`
  (0x00646d00) and the weapon/ammo damage path.
- `include/WeaponProperties.h` - `m_fMinimumSpread`,
  `m_fAttackShotsPerSecond`, `m_fMinimumRange`, `m_fMaximumRange`,
  `m_ucProjectileCount`, `m_fMinimumSemiAutomaticFireDelay`.
- `src/fallout_shared/tesobjectweap.cpp` - `GetDamageForActor` and the
  projectile-count/ammo relationship.

No decompiled code is copied.  The implementation uses the observable
behaviour and the few formulas that are unambiguous.

| Input | Action |
|---|---|
| Circle Pad | Move; a partial stick walks, a full stick runs at walk speed |
| C-stick | Look (New 3DS) |
| D-pad | Look on Old 3DS; quick actions on New 3DS (see below) |
| A | Interact: take an item, open a door, talk, activate |
| B | Jump |
| X | Toggle crouch |
| Y tap | Reload |
| Y hold | Sprint |
| L (hold) | Aim / block. Slower look, slower movement, tighter spread |
| R | Attack: fire a ranged weapon, swing a melee weapon, punch when unarmed |
| ZL | Grab / drop the targeted throwable prop |
| ZR | Weapon bash (ranged) or a second melee trigger |
| D-pad Up | Draw / holster the equipped weapon (New 3DS) |
| D-pad Down | Reload (New 3DS) |
| D-pad Left/Right | Previous / next weapon (New 3DS) |
| START | Pause / settings |
| SELECT | Exit |
| Touchscreen | Pip-Boy tabs, menus and inventory actions |

`D-pad` quick actions are enabled only when `APT_CheckNew3DS()` reports a New
3DS, because that is the model with a C-stick for looking.  On an Old 3DS the
D-pad keeps the look function and the ZL/ZR-only actions are unavailable.

In the per-cell world path (`worldgame.txt`) the same `L/R/Y/ZR` mapping is
used; `ZL` cycles the equipped weapon because that path has no dynamic-body
grab simulation, and `A` takes a pickable `G5mDynamic` record.

A held prop turns `R` into a throw; `ZL` drops it without throwing.  This keeps
the old physics interaction contract while `A` is now inventory pickup.

---

## 2. Modules

| File | Responsibility |
|---|---|
| `player.c/.h` | Capsule movement, analog speed, crouch, sprint, aim and lock-on-free camera |
| `item.c/.h` | Bounded item catalog: names, categories, weapon stats, ammo links |
| `combat.c/.h` | Equipped weapon, clip/reserve, fire rate, spread, condition, reload, shots |
| `inventory_runtime.c/.h` | GameState inventory <-> item catalog <-> combat <-> Pip-Boy provider |
| `top_ui.c` | Hit marker and the existing ammo/condition HUD |
| `game.c` | Input mapping, world ray resolution, pickup, save/sync |

The modules are platform-neutral except `game.c` and `world_run.c`, which are the
3DS bridges.  `item`, `combat` and `inventory_runtime` are covered by
`tests/test_combat.c` on the host.

The M5 per-cell world path (`world_run.c`, `worldonly.txt` + `worldgame.txt`)
has its own streaming combat bridge.  It ray-tests the resident `G5mCell`
doors, dynamic bodies and actor records directly, because that path has no
`PhysicsWorld` or `NpcWorld`.  It shares the same `CombatState`, item catalog,
inventory and Pip-Boy provider.  In this path A takes a pickable body and R
fires; the visual mesh of a picked body remains part of the merged cell F3M
until the cell is reconverted.  The world `.game` sidecars must contain the
dynamic/NPC sections for there to be anything to pick up or shoot.

---

## 3. Item catalog

G5M v5 carries an item *reference* (base FormID plus count), not a name, so the
runtime catalog is the source of names and gameplay values:

- `items.idx` (`I5M1`, see `docs/formats/I5M.md`) is written once per world and
  holds the real `FULL` name, value, weight and category of every base object
  the converted cells reference. `item_catalog_apply()` registers it at load;
- built-in entries cover the common FNV weapons, ammo, chems and armour, keyed
  by their real base FormIDs. A hand-written entry wins over the catalog row,
  because it carries combat stats the catalog does not;
- a scene load registers any remaining pickable body with a conservative
  fallback (`SALVAGED JUNK`, `SALVAGED CHEM`, ...), so a modded cell still has
  readable pickups;
- a duplicate base FormID replaces the existing entry, so scene reloads do not
  grow the table;
- `ITEM_MAX` is 256 and no allocation happens during gameplay.

Container contents are authored, not rolled: `loot.c` asks the game layer for
the G5M v5 container record first and returns it verbatim, including an empty
one. Only a container with no record at all falls back to the random table.

Adding a new known item means adding one row to `item_registry_init()`; no
save or format change is needed.

## 4. Ammo model

- The inventory AMMO entry is the **reserve**.
- The loaded magazine lives in `CombatState.clip`.
- Reload moves rounds from reserve to clip.
- Switching weapons returns the current clip to the reserve before loading the
  new weapon, so a half-full magazine is not lost.
- Picking up an ammo box adds `ItemDef.pickup_count` rounds to the reserve.
- `inventory_runtime_sync_combat()` copies clip/reserve/condition and the
  weapon name into `GameState`, which is what the HUD and save read.

This keeps the existing CES1 inventory section sufficient.  The exact clip
count is not persisted across a save/load; the save stores the reserve and the
equipped flag, and the next load fills the magazine from the reserve.

## 5. Gunplay

`combat_fire()` returns one direction per pellet; it never touches the world.
`game.c` resolves each ray:

1. `npc_raycast_dir()` against live actor capsules;
2. `physics_world_raycast()` against dynamic bodies;
3. the nearer hit wins, a held body is ignored;
4. an actor takes the shot damage and a killed actor grants XP;
5. a body receives `physics_interaction_damage()` plus an impulse.

Damage uses the original weapon condition curve
(`GetWeaponHealthConditionMultiplier`): 1.0 above 75% condition, otherwise
`1 - (0.75 - health) * 0.67`.  Spread grows with the condition penalty and with
heat from consecutive shots; aiming multiplies spread by 0.35.

Semi-automatic weapons require a new press; automatic weapons use the held
trigger.  Spread is deterministic per `CombatState.rng`, so a host test can
reproduce a shot.  Hitscan is used on the 3DS path; the returned `speed` field
is reserved for a future projectile/tracer renderer.

## 6. Pickups and persistence

`A` on a pickable body:

1. finds or registers its `ItemDef`;
2. adds an inventory entry (instance ID = the body's REFR FormID);
3. sets `SAVE_REF_PICKED` on the world reference;
4. removes the body from the physics world.

`physics_load_scene()` skips bodies whose reference has `SAVE_REF_PICKED`, so
the item does not respawn after a reload or a door transition.  Containers and
activators are not removed; they go through the activate path.

## 7. Save/load

The ITEMS provider reads and writes the existing `GameState.inventory` array.
`save_apply_inventory()` calls `inventory_runtime_on_load()`, which:

- reinitialises the combat state;
- seeds the starting kit only when the inventory is empty;
- re-equips the entry with `SAVE_ITEM_FLAG_EQUIPPED`;
- fills the magazine from the reserve.

Weapon condition is stored in the equipped entry's `condition` field.  The
clip is the only combat value that is intentionally not persisted.

## 8. Known limitations

- No weapon or character animation, first-person weapon model or audio.  The
  HUD, the hit marker, the muzzle flash, the tracer and the blood/spark burst
  are the feedback.
- No V.A.T.S., critical hits, limb damage, armour resistance, skill scaling or
  perks.  Damage is the item's base value times the condition curve.
- The item catalog is built in; it does not yet read `WEAP`/`AMMO` DATA from
  the ESM.  A G5M version that carries the fields from `WeaponProperties`
  would remove the hand-authored stats.
- Actors do not shoot back.  A hostile actor closes to `NPC_ATTACK_RANGE` and
  lands a melee strike on the `NPC_ATTACK_INTERVAL` cadence; there is no ranged
  attack, no accuracy roll and no faction reaction.
- The player can die.  Input freezes, a red vignette covers the screen and the
  player respawns at the scene spawn after `DEATH_RESPAWN_FRAMES` (180) or
  immediately on `A`.  There is no death screen, no reload and no penalty.
- The New 3DS is the primary control target.  Old 3DS loses ZL/ZR actions.
