# Save/load and persistent world state

Stage-5 gameplay state is persisted in a versioned `CES1` file.  The save layer
is platform-neutral (the host tests run without libctru) and independent from
the renderer and the physics solver.

## 1. Files

```text
sdmc:/3ds/fnv/saves/
  slot0.sav  slot1.sav  slot2.sav  autosave.sav
  slot0.tmp  slot1.tmp  slot2.tmp  autosave.tmp
  slot0.bak  slot1.bak  slot2.bak  autosave.bak
```

Temporary and backup files stay in the save directory; the game `Data` folder
is never written.

## 2. CES1 format

Little-endian header (44 bytes):

| offset | type | field |
|---:|---|---|
| 0 | `char[4]` | `CES1` |
| 4 | `u32` | format version (1) |
| 8 | `u32` | header size (44) |
| 12 | `u32` | flags (reserved) |
| 16 | `u32` | game id (`FNV` + 0) |
| 20 | `u32` | world id |
| 24 | `u64` | save timestamp |
| 32 | `u32` | payload size |
| 36 | `u32` | payload CRC32 |
| 40 | `u32` | header CRC32 (first 40 bytes) |

Every section is `u32 type, u32 version, u32 size, payload[size]`.  The high
bit of `section_type` means *required*: an unknown required section fails with
`SAVE_BAD_SECTION`; an unknown optional section is skipped when its size is
valid.  Known sections with an unsupported version fail with
`SAVE_BAD_VERSION`.

| section | version | contents |
|---|---:|---|
| `PLAYER` | 1 | FormID, world/cell, position, quaternion, HP/AP/radiation, flags, status effects |
| `INVENTORY` | 1 | base FormID, instance ID, count, condition, equipped/favourite/owned flags |

The runtime inventory/combat bridge (`docs/CHARACTER-CONTROLS.md`) treats an
ammo entry as the reserve.  The loaded magazine is part of `CombatState` and is
not a separate section; a load fills it from the saved reserve.  Weapon
condition is stored in the equipped entry's `condition` field.
| `QUEST` | 1 | quest FormID, stage, completed/failed/active flags |
| `WORLD` | 1 | reference FormID, cell, state flags/value, optional transform |
| `DYNAMIC_OBJECTS` | 1 | logical body state (FormID, cell, flags, state, transform, velocity) |
| `NPCS` | 1 | placed-actor state (FormID, cell, flags including dead, health, position, yaw) |
| `TIME` | 1 | absolute game seconds and day |
| `METADATA` | 1 | level, XP, caps, SPECIAL, play time, location |

The `WORLD` record is 16 bytes for state-only references.  Movable or
physics-driven references set `SAVE_REF_FLAG_HAS_TRANSFORM` and add 28 bytes
(position + quaternion).  Not every visible object is written: callers only
record persistent references or references that differ from their baseline.

Limits are compile-time ceilings (`SAVE_MAX_INVENTORY`,
`SAVE_MAX_WORLD_REFERENCES`, `SAVE_MAX_QUESTS`, `SAVE_MAX_DYNAMIC_OBJECTS`,
`SAVE_MAX_NPCS`).
The reader validates every count against them before touching an output array,
so a corrupted file cannot cause an overrun or unbounded allocation.

## 3. Atomic write

1. build the complete file in the static bounded buffer;
2. write `slotN.tmp`;
3. flush and close;
4. reopen the temporary file, verify size, header, world id, timestamp and
   payload CRC;
5. rename `slotN.sav` to `slotN.bak`;
6. rename `slotN.tmp` to `slotN.sav`.

Any failure keeps the previous valid save, removes the temporary file and
returns a detailed `SaveResult`.  Success is reported only after verification.

## 4. Load

1. open and size-check the file;
2. parse and validate the header and both CRCs;
3. walk sections with bounds checks;
4. build a temporary `GameState`;
5. ask the runtime's `prepare_world` hook to accept the saved world/cell;
6. commit the temporary state atomically;
7. apply the player transform, inventory, world references and dynamic
   objects through `SaveGameHooks`;
8. publish load/save events and notifications.

A failure before step 6 leaves the live `GameState` untouched and returns the
specific error (`SAVE_BAD_CRC`, `SAVE_BAD_SECTION`, `SAVE_MISSING_WORLD`, ...).

## 5. API

```c
bool save_game_write(int slot);
bool save_game_load(int slot);
bool save_game_delete(int slot);
int  save_game_list(SaveInfo* out, int capacity);
bool save_game_exists(int slot);

SaveResult save_game_write_result(int slot);
SaveResult save_game_load_result(int slot);
SaveResult save_game_delete_result(int slot);
SaveResult save_game_read_info(int slot, SaveInfo* out);
```

`SAVE_SLOT_AUTOSAVE` is `-1`; manual slots are `0..2`.  The `_result` forms are
what UI should use when it needs the reason for a failure.

Runtime hooks:

```c
typedef struct SaveGameHooks {
    void* user;
    bool (*prepare_world)(void* user, u32 world_id, u32 cell_id);
    void (*apply_player)(void* user, const SavePlayerState* player);
    void (*apply_inventory)(void* user, int count);
    void (*apply_world)(void* user, int count);
    void (*restore_dynamic)(void* user, const PersistentObjectState* object);
    void (*notify)(void* user, const char* text, bool error);
} SaveGameHooks;
```

## 6. GameState and events

`game_state.h` owns the authoritative values: player vitals/transform, stable
IDs, calendar, inventory/equipped flags, world references, quests and the
dynamic-object registry.  `game_state_build_snapshot()` still produces the
copied Pip-Boy snapshot every frame; no UI code owns gameplay pointers.

`game_state_subscribe()` receives bit-mask-selected events:
`PLAYER`, `INVENTORY`, `WORLD`, `QUESTS`, `TIME`, `DYNAMIC`, `LOAD_COMMIT`,
`SAVE_WRITTEN`, `SAVE_FAILED`, `LOAD_FAILED`.

`game_state_init_instance()` + `game_state_commit()` are the two halves of the
atomic load path: a candidate is built off to the side and copied in only after
every section validated.

## 7. Physics bridge

The persistence layer never includes the solver.  It stores
`PersistentObjectState` records only:

```c
typedef struct PersistentObjectState {
    u32 form_id, base_form_id, cell_id, flags, object_state;
    float position[3];
    float rotation[4];
    float linear_velocity[3];
} PersistentObjectState;
```

Hooks owned by `game_state`:

```c
game_state_register_dynamic_object()
game_state_update_dynamic_object()
game_state_remove_dynamic_object()
game_state_collect_dynamic_objects()
game_state_restore_dynamic_object()
```

`save_physics_bridge.c` adapts `PhysicsWorld` to that registry: export before a
save, restore after a load.  Contact manifolds, broadphase buckets, sleeping
timers and solver caches are never serialized.  A held or grabbed body comes
back as an active free body.

## 8. Runtime integration

`game.c` installs the hooks after `game_state_init()` and maps notifications to
the Pip-Boy toast and the top-screen HUD.  Opened/unlocked doors are recorded by
FormID and cell, so the same door stays open after a save/load.  The player
transform is applied after the world is ready; an invalid or underground spawn
is snapped to the local terrain and reported with `SPAWN CORRECTED`.

For automated runs and hardware soak tests there is a one-shot command file:

```text
sdmc:/3ds/fnv/savecmd.txt
  save 0
  save auto
  load 0
  delete 0
```

The Pip-Boy save/load screen can call the same slot API later; it does not need
to know the file format.

## 9. Tests

Host tests live in `platform/fnvload/tests/test_save.c`:

```sh
make -C platform/fnvload/tests run
```

They cover header/section round trips, player/inventory/quest/world/dynamic
and NPC round trips, CRC and truncation failures, unknown sections, unsupported
versions, unreasonable section sizes, missing references, missing worlds,
corrupt files leaving the live state intact, atomic replacement failure,
no-space, multiple slots, autosave, the save hooks and the dynamic-object
interface.  The malformed `pipboy.cfg` case verifies that settings persistence
and save persistence stay independent.

Hardware validation still has to cover a 30-minute New 3DS session,
interior/exterior transitions, cell unload/reload and memory growth.
