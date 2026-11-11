/* Save slots, atomic replacement and the runtime bridge.
 *
 * The slot API is independent from UI rendering.  The game loop installs
 * SaveGameHooks so player, inventory, world and physics can be restored in a
 * controlled order after a fully validated file has been committed.
 *
 * Files live in a dedicated directory (never the game Data folder):
 *
 *   sdmc:/3ds/fnv/saves/slot0.sav
 *   sdmc:/3ds/fnv/saves/slot1.sav
 *   sdmc:/3ds/fnv/saves/slot2.sav
 *   sdmc:/3ds/fnv/saves/autosave.sav
 *
 * Writes go to slotN.tmp, are flushed, reopened and verified, then replace
 * the previous file.  The previous file is kept as slotN.bak when the
 * platform supports the rename. */
#ifndef FNVLOAD_SAVE_GAME_H
#define FNVLOAD_SAVE_GAME_H

#include "save_format.h"

#ifdef __cplusplus
extern "C" {
#endif

#define SAVE_SLOT_COUNT 3
#define SAVE_SLOT_AUTOSAVE (-1)
#define SAVE_SLOT_INVALID (-2)
#define SAVE_DIR_DEFAULT "sdmc:/3ds/fnv/saves"
#define SAVE_EXT ".sav"
#define SAVE_TMP_EXT ".tmp"
#define SAVE_BAK_EXT ".bak"

typedef struct SaveGameHooks
{
    void* user;
    /* Return true when the destination world/cell is ready for the player and
     * persistent references.  Called before the commit; a failure keeps the
     * current GameState intact. */
    bool (*prepare_world)(void* user, u32 world_id, u32 cell_id);
    void (*apply_player)(void* user, const SavePlayerState* player);
    void (*apply_inventory)(void* user, int count);
    void (*apply_world)(void* user, int count);
    /* Called once per persistent object after the commit.  The physics layer
     * creates or updates the body here. */
    void (*restore_dynamic)(void* user, const PersistentObjectState* object);
    /* Pipeline-independent notification; the runtime maps it to the Pip-Boy
     * toast and the top-screen HUD. */
    void (*notify)(void* user, const char* text, bool error);
} SaveGameHooks;

void save_game_set_root(const char* root);
const char* save_game_root(void);
void save_game_set_hooks(const SaveGameHooks* hooks);
const SaveGameHooks* save_game_hooks(void);
void save_game_set_clock(u64 (*clock)(void));
/* Upper bound for one save file.  Defaults to SAVE_MAX_FILE_SIZE; a value of
 * 0 restores the default.  The static build buffer never grows. */
void save_game_set_max_file_size(u32 size);
u32 save_game_max_file_size(void);
void save_game_set_verbose(bool verbose);

/* Slot API.  The _result forms return a detailed status and leave the current
 * state untouched on failure. */
bool save_game_write(int slot);
bool save_game_load(int slot);
bool save_game_delete(int slot);
int save_game_list(SaveInfo* out, int capacity);
bool save_game_exists(int slot);

SaveResult save_game_write_result(int slot);
SaveResult save_game_load_result(int slot);
SaveResult save_game_delete_result(int slot);
SaveResult save_game_read_info(int slot, SaveInfo* out);

/* Slot helpers for diagnostics and UI; no file access. */
const char* save_game_slot_name(int slot);
bool save_game_slot_path(int slot, const char* extension, char* out,
                         u32 out_size);

#ifdef __cplusplus
}
#endif

#endif
