/* The actors' skinned bodies: a small cache of loaded C3M assets.
 *
 * An actor's body is not part of the cell geometry.  It is a skinned mesh that
 * has to be posed and skinned on the CPU every frame, so the runtime keeps a
 * handful of them resident and draws each one where its actor stands.
 *
 * Two tables live here:
 *
 *   * the **index** -- ``characters.idx`` maps a base FormID (the ``NPC_`` or
 *     ``CREA`` record) to an asset key, so twenty settlers wearing the same
 *     outfit share one file and one load;
 *   * the **cache** -- the loaded ``Character`` objects, evicted least
 *     recently used first.
 *
 * The module is platform-neutral: it never touches libctru or the renderer, so
 * the host tests can drive it with a synthetic index and a synthetic C3M.
 *
 * Data flow:
 *
 *   world_load()            -> character_set_load_index(<dir>/characters.idx)
 *   character_set_acquire() -> character_load(<dir>/characters/<key>.c3m)
 *   character_pose()        -> the vertex buffer f3m_draw_character() takes
 */
#ifndef FNVLOAD_CHARACTER_SET_H
#define FNVLOAD_CHARACTER_SET_H

#include <stdbool.h>

#include "character.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Most characters resident at once.  The cache is keyed by outfit *and*
 * appearance, so a town of eight settlers with different hair is eight assets;
 * a pool smaller than the town would evict and re-read a C3M from the SD card
 * every frame. */
#define CHARACTER_SET_MAX 16
#define CHARACTER_SET_KEY_MAX 32
#define CHARACTER_SET_ROOT_MAX 256
/* Most base FormIDs the index can map.  One row per distinct actor record. */
#define CHARACTER_SET_INDEX_MAX 256

typedef struct CharacterSetEntry
{
    char key[CHARACTER_SET_KEY_MAX];
    /* Directory the C3M's relative texture paths are resolved against.  The
     * world pool uses the world root; an adopted detail body uses the HQ
     * asset root. */
    char root[CHARACTER_SET_ROOT_MAX];
    Character character;
    u32 last_used;
    /* Frame stamp set by character_set_acquire().  While a frame is being
     * prepared a resident body is pinned: the cache must not evict it, because
     * the caller already holds a pointer to it and to its pose. */
    u32 frame;
    /* Adopted detail bodies stay resident for the whole conversation even if
     * the frame stamp moves on. */
    bool pinned;
    bool used;
} CharacterSetEntry;

typedef struct CharacterSetLink
{
    u32 base_form_id;
    char key[CHARACTER_SET_KEY_MAX];
} CharacterSetLink;

typedef struct CharacterPool
{
    CharacterSetEntry entries[CHARACTER_SET_MAX];
    int count;
    u32 clock;
    u32 frame;
    bool pin_frame;
    CharacterSetLink links[CHARACTER_SET_INDEX_MAX];
    int link_count;
    /* Diagnostics. */
    int loads;
    int failures;
    int evictions;
    int adopts;
    int removals;
} CharacterPool;

void character_set_init(CharacterPool* set);
void character_set_free(CharacterPool* set);

/* Reads ``characters.idx``.  A missing file is not an error: the actors then
 * keep their billboards.  Returns false and leaves the index empty. */
bool character_set_load_index(CharacterPool* set, const char* path);

/* The asset key for a base FormID, or NULL. */
const char* character_set_key_for(const CharacterPool* set, u32 base_form_id);

/* Loads ``<dir>/characters/<key>.c3m`` if it is not resident and returns its
 * slot, or -1.  ``dir`` is the world directory, with or without a trailing
 * slash. */
int character_set_acquire(CharacterPool* set, const char* dir, const char* key);

/* Adopt an already loaded body (the detail tier loads it in chunks first) into
 * the same cache.  The entry is pinned, so ordinary acquires cannot evict it
 * while the conversation still draws it.  `source` is moved and zeroed. */
int character_set_adopt(CharacterPool* set, const char* key, const char* root,
                        Character* source);
/* Unload and clear the entry with `key`.  Returns false when it was absent. */
bool character_set_remove(CharacterPool* set, const char* key);
/* Directory an entry's texture paths are relative to, or NULL. */
const char* character_set_root(const CharacterPool* set, int slot);

/* Start a prepare pass.  Every body acquired until the next call is pinned, so
 * a later acquire cannot evict a slot the caller is still going to draw.  If
 * all slots are pinned and none matches, acquire returns -1: the caller skips
 * that actor for this frame instead of drawing it with another body's meshes.
 * Without this call the pool keeps the plain LRU behaviour the tests use. */
void character_set_begin_frame(CharacterPool* set);

/* The character in ``slot``, or NULL. */
const Character* character_set_at(const CharacterPool* set, int slot);
Character* character_set_at_mut(CharacterPool* set, int slot);

/* The slot holding ``key``, or -1.  Does not load. */
int character_set_find(const CharacterPool* set, const char* key);

#ifdef __cplusplus
}
#endif

#endif
