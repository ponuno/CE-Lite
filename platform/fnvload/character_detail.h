/* Dialogue-tier character body (D5).
 *
 * The world tier draws a C3M per actor from `characters.idx`.  The dialogue
 * tier loads one higher-detail variant for the current speaker into a separate
 * asset root and adopts it into the same character cache, so there is still
 * one gameplay actor, one pose and one draw.  Nothing here knows about
 * libctru: the caller supplies the cache, the byte budget and the frame clock.
 *
 * Assets are produced ahead of time by tools/assets/character_hq.py.  The
 * `characters_hq.idx` manifest is versioned and carries the appearance/outfit
 * hashes the variant was built from; that is what lets a future outfit-change
 * path invalidate a stale variant instead of drawing the wrong clothes.
 */
#ifndef FNVLOAD_CHARACTER_DETAIL_H
#define FNVLOAD_CHARACTER_DETAIL_H

#include <stdbool.h>

#include "character_set.h"

#ifdef __cplusplus
extern "C" {
#endif

#define CHARACTER_DETAIL_MAX_LINKS 256
#define CHARACTER_DETAIL_ROOT_MAX 256
#define CHARACTER_DETAIL_KEY_MAX (CHARACTER_SET_KEY_MAX + 4)
#define CHARACTER_DETAIL_ERROR_MAX 96
/* Default per-frame SD read budget for one detail body.  A C3M is ~60-200 KiB,
 * so the load takes several frames instead of one long read.  Override with
 * `hqbudget.txt` during measurements. */
#define CHARACTER_DETAIL_BUDGET_DEFAULT (16u * 1024u)

#define CHARACTER_HQ_FLAG_HUMANOID 0x0001u

typedef enum CharacterDetailState
{
    CHARACTER_DETAIL_IDLE = 0,
    CHARACTER_DETAIL_LOADING,
    CHARACTER_DETAIL_READY,
    CHARACTER_DETAIL_FAILED
} CharacterDetailState;

typedef struct CharacterHqLink
{
    u32 base_form_id;
    char key[CHARACTER_SET_KEY_MAX];
    /* Hashes of character.appearance_key() and the outfit model path.  The
     * runtime does not change NPC outfits yet; the values are stored so a
     * change can be detected and the variant invalidated rather than guessed. */
    u32 appearance_hash;
    u32 outfit_hash;
    u16 max_texture;
    u16 flags;
} CharacterHqLink;

typedef struct CharacterHqIndex
{
    int count;
    CharacterHqLink links[CHARACTER_DETAIL_MAX_LINKS];
} CharacterHqIndex;

typedef struct CharacterDetail
{
    CharacterHqIndex index;
    bool index_loaded;

    CharacterDetailState state;
    CharacterStream stream;
    Character staging;
    char root[CHARACTER_DETAIL_ROOT_MAX];
    /* Cache key, prefixed so it can never collide with a world asset key. */
    char hq_key[CHARACTER_DETAIL_KEY_MAX];
    char world_key[CHARACTER_SET_KEY_MAX];
    u32 base_form_id;
    u32 generation;
    int slot;
    const Character* ready_character;

    /* Diagnostics for the D6 report. */
    u32 bytes_total;
    u32 bytes_read;
    u32 steps;
    u32 load_start_ms;
    u32 load_ready_ms;
    u32 vertices;
    u32 indices;
    u32 meshes;
    float head_height;
    bool failure_logged;
    char error[CHARACTER_DETAIL_ERROR_MAX];
} CharacterDetail;

void character_detail_init(CharacterDetail* detail);
/* Release any adopted body and the index. */
void character_detail_free(CharacterDetail* detail, CharacterPool* pool);

/* Reads `characters_hq.idx` (CHQ1).  A missing file is not an error for the
 * caller: the conversation simply uses the world tier. */
bool character_detail_load_index(CharacterDetail* detail, const char* path);
const CharacterHqLink* character_detail_link(const CharacterDetail* detail,
                                             u32 base_form_id);

/* Begin loading the detail variant for `base_form_id`.  `root` is the HQ asset
 * root (the directory containing `characters/`).  Returns false when there is
 * no variant or the file cannot be opened; the caller keeps the world key. */
bool character_detail_request(CharacterDetail* detail, CharacterPool* pool,
                              const char* root, u32 base_form_id,
                              const char* world_key);
/* Advance the load.  Returns 1 when adopted into `pool`, 0 while loading,
 * -1 when failed/idle.  `now_ms` is only used for the time-to-HQ metric. */
int character_detail_step(CharacterDetail* detail, CharacterPool* pool,
                          u32 budget_bytes, u32 now_ms);
/* Abort a load or drop a ready body.  Always safe to call. */
void character_detail_cancel(CharacterDetail* detail, CharacterPool* pool);
bool character_detail_release(CharacterDetail* detail, CharacterPool* pool);
/* True while a detail body is being loaded or is ready. */
bool character_detail_active(const CharacterDetail* detail);
bool character_detail_ready(const CharacterDetail* detail);
/* The cache key to use in place of the world key, or NULL. */
const char* character_detail_key(const CharacterDetail* detail);
const Character* character_detail_character(const CharacterDetail* detail);
/* Bounds-derived head height; 0 when no detail body is ready. */
float character_detail_head_height(const CharacterDetail* detail);
u32 character_detail_generation(const CharacterDetail* detail);
const char* character_detail_error(const CharacterDetail* detail);
/* Invalidate a variant whose outfit/appearance no longer matches.  The next
 * request starts from the world tier. */
void character_detail_invalidate(CharacterDetail* detail, CharacterPool* pool,
                                 u32 base_form_id);

#ifdef __cplusplus
}
#endif

#endif
