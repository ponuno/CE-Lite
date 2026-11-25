/* Authoritative gameplay state.
 *
 * This module is the single owner of the values the rest of the runtime may
 * persist: player vitals and transform, inventory, equipped flags, world
 * reference overrides, quests, game time and the persistent dynamic-object
 * registry.  The Pip-Boy and top-screen UI read a copied snapshot; they never
 * hold gameplay pointers.
 *
 * The layer is platform-neutral so the host tests can create, modify and
 * inspect a temporary GameState without a renderer, libctru or physics. */
#ifndef FNVLOAD_GAME_STATE_H
#define FNVLOAD_GAME_STATE_H

#include "pipboy_types.h"
#include "pipboy.h"
#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef struct GameState
{
    /* Pip-Boy snapshot source. */
    int level;
    int hp, max_hp;
    int ap, max_ap;
    int xp, xp_next;
    int radiation;
    int ammo_current, ammo_reserve;
    int weapon_condition;
    float game_hours;
    int special[7];
    int caps;
    bool placeholder;
    char location[SAVE_LOCATION_MAX];
    char weapon_name[32];
    char ammo_type[16];
    float pos[3];
    float yaw;
    float pitch;
    bool crouched;
    bool running;
    /* Set when the player's health reaches zero.  The runtime freezes input
     * and respawns; the flag is not persisted, so a load always starts alive. */
    bool dead;
    u32 last_damage_source;
    int cell_gx, cell_gy;
    float distance;
    int doors_used;
    int cells_visited;
    u32 last_warning_frame;

    /* Stable identifiers.  These never change when a cell is streamed in or
     * out, and they are what the save file stores. */
    u32 player_form_id;
    u32 world_id;
    u32 cell_id;
    u32 player_flags;

    /* Calendar.  game_hours is the UI-facing 0..24 value; game_day keeps the
     * date stable across midnight.  play_seconds is time actually played. */
    u32 game_day;
    u32 play_seconds;

    SaveStatusEffect status_effects[SAVE_MAX_STATUS_EFFECTS];
    int status_effect_count;

    SaveInventoryEntry inventory[SAVE_MAX_INVENTORY];
    int inventory_count;
    u32 equipped_weapon;
    u32 equipped_apparel[SAVE_MAX_APPAREL];
    int equipped_apparel_count;

    SaveWorldReference world_refs[SAVE_MAX_WORLD_REFERENCES];
    int world_ref_count;

    SaveQuestState quests[SAVE_MAX_QUESTS];
    int quest_count;

    PersistentObjectState dynamic_objects[SAVE_MAX_DYNAMIC_OBJECTS];
    int dynamic_object_count;

    SaveNpcState npcs[SAVE_MAX_NPCS];
    int npc_count;
} GameState;

typedef enum GameStateEvent
{
    GAME_STATE_EVENT_PLAYER = 0,
    GAME_STATE_EVENT_INVENTORY,
    GAME_STATE_EVENT_WORLD,
    GAME_STATE_EVENT_QUESTS,
    GAME_STATE_EVENT_TIME,
    GAME_STATE_EVENT_DYNAMIC,
    GAME_STATE_EVENT_NPC,
    GAME_STATE_EVENT_LOAD_COMMIT,
    GAME_STATE_EVENT_SAVE_WRITTEN,
    GAME_STATE_EVENT_SAVE_FAILED,
    GAME_STATE_EVENT_LOAD_FAILED,
    GAME_STATE_EVENT_COUNT
} GameStateEvent;

#define GAME_STATE_EVENT_MASK(event) (1u << (u32)(event))

typedef void (*GameStateEventFn)(GameStateEvent event, void* user);

void game_state_init(void);
/* Initializes a caller-owned instance without touching the singleton or the
 * UI.  Used to build a load candidate before an atomic commit. */
void game_state_init_instance(GameState* state);
GameState* game_state(void);
/* Replaces the authoritative state after a fully validated load. */
void game_state_commit(const GameState* state);

void game_state_tick(float dt);
void game_state_set_location(const char* name, float x, float y, float z,
                             float yaw, int gx, int gy);
void game_state_set_position(float x, float y, float z, float yaw,
                             int gx, int gy);
void game_state_set_player_view(float yaw, float pitch);
void game_state_note_door(void);
void game_state_clear_markers(void);
void game_state_add_marker(u32 id, float x, float y, int type,
                           const char* label);
void game_state_build_snapshot(PipBoySnapshot* out);
void game_state_check_warnings(u32 frame);

/* ---- stable identifiers and calendar ------------------------------------ */

void game_state_set_world(u32 world_id, u32 cell_id);
u64 game_state_seconds(void);
void game_state_set_game_time(u64 seconds, u32 day);

/* ---- player / metadata round-trip helpers -------------------------------- */

void game_state_player_to_save(const GameState* state, SavePlayerState* out);
void game_state_player_from_save(GameState* state, const SavePlayerState* in);
void game_state_metadata_to_save(const GameState* state, SaveMetadata* out);
void game_state_metadata_from_save(GameState* state, const SaveMetadata* in);

/* ---- player vitals ------------------------------------------------------- */

/* Applies damage to the player.  Returns true when this hit killed them.
 * Damage is ignored once the player is already dead. */
bool game_state_damage_player(int amount, u32 source_form_id);
void game_state_heal_player(int amount);
bool game_state_player_dead(void);
/* Restores full health and clears the death flag. */
void game_state_revive(void);

/* ---- inventory ----------------------------------------------------------- */

void game_state_inventory_clear(void);
bool game_state_inventory_add(const SaveInventoryEntry* entry);
bool game_state_inventory_remove(u32 instance_id);
SaveInventoryEntry* game_state_inventory_find(u32 instance_id);
bool game_state_inventory_set_equipped(u32 base_form_id, bool equipped);
bool game_state_inventory_toggle_favorite(u32 instance_id);

/* ---- world references ---------------------------------------------------- */

void game_state_world_clear(void);
bool game_state_world_set(const SaveWorldReference* ref);
const SaveWorldReference* game_state_world_find(u32 form_id);
bool game_state_world_remove(u32 form_id);
bool game_state_world_has_flag(u32 form_id, u32 flag);

/* ---- quests -------------------------------------------------------------- */

void game_state_quests_clear(void);
bool game_state_quest_set(u32 quest_form_id, s32 stage, u32 flags);
const SaveQuestState* game_state_quest_find(u32 quest_form_id);

/* ---- persistent dynamic objects ----------------------------------------- */

bool game_state_register_dynamic_object(const PersistentObjectState* state);
bool game_state_update_dynamic_object(const PersistentObjectState* state);
bool game_state_remove_dynamic_object(u32 form_id);
void game_state_clear_dynamic_objects(void);
int game_state_collect_dynamic_objects(PersistentObjectState* out,
                                       int capacity);
bool game_state_restore_dynamic_object(const PersistentObjectState* state);
const PersistentObjectState* game_state_dynamic_find(u32 form_id);

/* ---- placed actors ------------------------------------------------------- */

void game_state_npc_clear(void);
bool game_state_npc_set(const SaveNpcState* npc);
const SaveNpcState* game_state_npc_find(u32 form_id);
/* Mutable view of the same record, for runtime changes (a dialogue reply can
 * turn an NPC hostile).  NULL when the actor has no state yet. */
SaveNpcState* game_state_npc_mutable(u32 form_id);

/* ---- events -------------------------------------------------------------- */

bool game_state_subscribe(GameStateEventFn fn, void* user, u32 event_mask);
void game_state_unsubscribe(GameStateEventFn fn, void* user);
void game_state_emit(GameStateEvent event, const void* data);

#ifdef __cplusplus
}
#endif

#endif
