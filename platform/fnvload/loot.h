/* Lootable containers: corpses and world containers.
 *
 * Contents come from one of two places.  When the world data carries the
 * container's real CNTO stacks (G5M v5), the installed provider hands them
 * over and they are used verbatim.  Otherwise the runtime generates them
 * deterministically from the reference's FormID, so the same corpse yields the
 * same items on every run and in the host tests, and a save/load does not
 * reroll it.
 *
 * The module is platform-neutral: it owns a bounded pool of containers and
 * never touches the renderer, the inventory or the UI.  game.c decides what a
 * taken item becomes.
 *
 * Data flow:
 *
 *   npc death / container activate  ->  loot_create()
 *   loot_take() / loot_take_caps()  ->  game.c adds to the inventory
 *   loot_collect_save() / loot_apply_save()  <->  CES1 world references
 */
#ifndef FNVLOAD_LOOT_H
#define FNVLOAD_LOOT_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define LOOT_MAX_ITEMS 8
#define LOOT_MAX_CONTAINERS 64

#define LOOT_FLAG_CORPSE 0x0001u
#define LOOT_FLAG_OPENED 0x0002u
#define LOOT_FLAG_EMPTY 0x0004u

typedef struct LootItem
{
    u32 base_form_id;
    int count;
} LootItem;

typedef struct LootContainer
{
    u32 form_id;          /* the reference the player interacts with */
    u32 base_form_id;     /* the container/corpse base object */
    u32 flags;
    LootItem items[LOOT_MAX_ITEMS];
    int count;
    int caps;
} LootContainer;

/* Authored contents for one container or corpse.  Returns true when the world
 * data has a record for ``form_id``; ``out`` then holds up to LOOT_MAX_ITEMS
 * stacks, ``*out_count`` how many, and ``*out_caps`` the authored caps (0 when
 * the record carries none).  Returning false falls back to the deterministic
 * table. */
typedef bool (*LootContentFn)(u32 form_id, u32 base_form_id, u32 flags,
                              LootItem* out, int* out_count, int* out_caps);

/* Installs the content provider.  loot_init() clears it, so install after
 * loot_init().  Passing NULL restores the deterministic tables. */
void loot_set_provider(LootContentFn fn);

void loot_init(void);
void loot_clear(void);
int loot_count(void);
const LootContainer* loot_at(int index);
LootContainer* loot_find(u32 form_id);

/* Finds the container for ``form_id``, or creates and fills it from the
 * FormID.  An existing container is returned untouched, so a save/load does
 * not reroll its contents.  A corpse gets fewer, cheaper items than a
 * container.  Returns NULL when the pool is full and the FormID is new. */
LootContainer* loot_create(u32 form_id, u32 base_form_id, u32 flags);

/* Removes one stack and returns how many were in it (0 for a bad index). */
int loot_take(LootContainer* container, int index);
/* Removes and returns the caps. */
int loot_take_caps(LootContainer* container);
bool loot_empty(const LootContainer* container);

/* Marks a container as already emptied, so a save/load does not refill it. */
void loot_mark_empty(u32 form_id);

#ifdef __cplusplus
}
#endif

#endif
