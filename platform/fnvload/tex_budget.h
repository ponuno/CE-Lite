/* Resident texture budget, LRU ordering and eviction policy.
 *
 * The F3M texture cache used to be refcount-only: a texture lived while a
 * resident cell referenced it and was freed the moment the last reference
 * disappeared.  That is safe but blind.  It cannot answer "how many bytes are
 * resident", "which texture should go first", or "is the budget exceeded".
 *
 * This module owns that policy and nothing else.  It stores no GPU objects:
 * the renderer registers an entry with its byte cost, retains/releases it with
 * the cell lifetime, touches it on bind, and asks for eviction candidates when
 * the budget is exceeded.  Keeping the policy free of citro3d lets the host
 * suite cover the ordering, the pinning and the accounting.
 *
 * Eviction order: lowest priority first, then least recently used.  Entries
 * that are still referenced or pinned are never returned as candidates, so a
 * caller can free every returned id without invalidating a live draw.
 */
#ifndef FNVLOAD_TEX_BUDGET_H
#define FNVLOAD_TEX_BUDGET_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Matches F3M_TEX_CACHE_MAX in render_f3m.c.  The cache can hold more entries
 * than the old 256-entry ceiling; keeping the budget table smaller silently
 * dropped accounting for entries past it (budget_id == -1). */
#define TEX_BUDGET_MAX_ENTRIES 768

/* Priority classes.  Higher survives longer. */
#define TEX_PRIORITY_LOW      0
#define TEX_PRIORITY_NORMAL   64
#define TEX_PRIORITY_HIGH     128
#define TEX_PRIORITY_PINNED   255

typedef struct TexBudgetEntry
{
    u32 id;              /* 0 = free slot */
    size_t vram_bytes;
    size_t linear_bytes;
    int refs;
    u32 last_used;
    u8 pinned;
    u8 priority;
} TexBudgetEntry;

typedef struct TexBudgetStats
{
    int entries;
    int referenced;
    int pinned;
    size_t vram_used;
    size_t linear_used;
    size_t vram_budget;
    size_t linear_budget;
    int evictions;
    int over_budget_frames;
    int pinned_skips;
} TexBudgetStats;

typedef struct TexBudget
{
    TexBudgetEntry entries[TEX_BUDGET_MAX_ENTRIES];
    size_t vram_budget;
    size_t linear_budget;
    size_t vram_used;
    size_t linear_used;
    u32 tick;
    int count;
    int evictions;
    int over_budget_frames;
    int pinned_skips;
} TexBudget;

/* A zero budget means "unlimited" for that pool. */
void tex_budget_init(TexBudget* budget, size_t vram_budget,
                     size_t linear_budget);
void tex_budget_set_budget(TexBudget* budget, size_t vram_budget,
                           size_t linear_budget);

/* Register an entry.  Returns a positive id, or -1 when the table is full. */
int tex_budget_add(TexBudget* budget, size_t vram_bytes, size_t linear_bytes,
                   u8 priority);
void tex_budget_remove(TexBudget* budget, int id);
void tex_budget_retain(TexBudget* budget, int id);
void tex_budget_release(TexBudget* budget, int id);
/* Mark the entry as used now.  Called on every texture bind. */
void tex_budget_touch(TexBudget* budget, int id);
void tex_budget_set_priority(TexBudget* budget, int id, u8 priority);
void tex_budget_pin(TexBudget* budget, int id, bool pinned);

bool tex_budget_over(const TexBudget* budget);
/* True when the entry may be freed right now (unreferenced, not pinned). */
bool tex_budget_evictable(const TexBudget* budget, int id);

/* Fill ``out`` with up to ``max`` ids to free, least valuable first, until
 * the budget would be satisfied.  Returns the number of ids written.  Each
 * returned entry is already removed from the budget, so the caller only has
 * to release the GPU object; a later tex_budget_remove() for the same id is a
 * harmless no-op. */
int tex_budget_evict(TexBudget* budget, int* out, int max);

void tex_budget_stats(const TexBudget* budget, TexBudgetStats* out);

#ifdef __cplusplus
}
#endif

#endif
