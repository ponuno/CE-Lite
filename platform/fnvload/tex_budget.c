/* Resident texture budget and LRU eviction policy.
 *
 * See tex_budget.h for the contract.  No GPU dependency, so the ordering and
 * the accounting are covered by the host suite.
 */
#include "tex_budget.h"

#include <string.h>

void tex_budget_init(TexBudget* budget, size_t vram_budget,
                     size_t linear_budget)
{
    if (!budget) return;
    memset(budget, 0, sizeof *budget);
    budget->vram_budget = vram_budget;
    budget->linear_budget = linear_budget;
}

void tex_budget_set_budget(TexBudget* budget, size_t vram_budget,
                           size_t linear_budget)
{
    if (!budget) return;
    budget->vram_budget = vram_budget;
    budget->linear_budget = linear_budget;
}

static TexBudgetEntry* find_entry(TexBudget* budget, int id)
{
    if (!budget || id <= 0) return NULL;
    for (int i = 0; i < TEX_BUDGET_MAX_ENTRIES; ++i)
        if (budget->entries[i].id == (u32)id)
            return &budget->entries[i];
    return NULL;
}

static const TexBudgetEntry* find_entry_const(const TexBudget* budget, int id)
{
    if (!budget || id <= 0) return NULL;
    for (int i = 0; i < TEX_BUDGET_MAX_ENTRIES; ++i)
        if (budget->entries[i].id == (u32)id)
            return &budget->entries[i];
    return NULL;
}

int tex_budget_add(TexBudget* budget, size_t vram_bytes, size_t linear_bytes,
                   u8 priority)
{
    if (!budget) return -1;
    for (int i = 0; i < TEX_BUDGET_MAX_ENTRIES; ++i)
    {
        TexBudgetEntry* e = &budget->entries[i];
        if (e->id != 0)
            continue;
        /* Ids are slot index + 1 and never reused while the slot is live, so
         * a stale id from a freed entry cannot alias a new texture. */
        e->id = (u32)(i + 1);
        e->vram_bytes = vram_bytes;
        e->linear_bytes = linear_bytes;
        e->refs = 0;
        e->last_used = ++budget->tick;
        e->pinned = 0;
        e->priority = priority;
        budget->vram_used += vram_bytes;
        budget->linear_used += linear_bytes;
        ++budget->count;
        return (int)e->id;
    }
    return -1;
}

void tex_budget_remove(TexBudget* budget, int id)
{
    TexBudgetEntry* e = find_entry(budget, id);
    if (!e) return;
    if (budget->vram_used >= e->vram_bytes)
        budget->vram_used -= e->vram_bytes;
    else
        budget->vram_used = 0;
    if (budget->linear_used >= e->linear_bytes)
        budget->linear_used -= e->linear_bytes;
    else
        budget->linear_used = 0;
    if (budget->count > 0)
        --budget->count;
    memset(e, 0, sizeof *e);
}

void tex_budget_retain(TexBudget* budget, int id)
{
    TexBudgetEntry* e = find_entry(budget, id);
    if (!e) return;
    ++e->refs;
    e->last_used = ++budget->tick;
}

void tex_budget_release(TexBudget* budget, int id)
{
    TexBudgetEntry* e = find_entry(budget, id);
    if (!e) return;
    if (e->refs > 0)
        --e->refs;
}

void tex_budget_touch(TexBudget* budget, int id)
{
    TexBudgetEntry* e = find_entry(budget, id);
    if (!e) return;
    e->last_used = ++budget->tick;
}

void tex_budget_set_priority(TexBudget* budget, int id, u8 priority)
{
    TexBudgetEntry* e = find_entry(budget, id);
    if (!e) return;
    e->priority = priority;
}

void tex_budget_pin(TexBudget* budget, int id, bool pinned)
{
    TexBudgetEntry* e = find_entry(budget, id);
    if (!e) return;
    e->pinned = pinned ? 1 : 0;
}

bool tex_budget_over(const TexBudget* budget)
{
    if (!budget) return false;
    if (budget->vram_budget && budget->vram_used > budget->vram_budget)
        return true;
    if (budget->linear_budget && budget->linear_used > budget->linear_budget)
        return true;
    return false;
}

bool tex_budget_evictable(const TexBudget* budget, int id)
{
    const TexBudgetEntry* e = find_entry_const(budget, id);
    if (!e) return false;
    return e->refs == 0 && !e->pinned;
}

/* Least valuable first: lower priority, then older last_used. */
static bool less_valuable(const TexBudgetEntry* a, const TexBudgetEntry* b)
{
    if (a->priority != b->priority)
        return a->priority < b->priority;
    return a->last_used < b->last_used;
}

int tex_budget_evict(TexBudget* budget, int* out, int max)
{
    if (!budget || !out || max <= 0)
        return 0;
    if (!tex_budget_over(budget))
        return 0;

    int written = 0;
    /* Repeatedly pick the least valuable evictable entry.  The table is
     * small (256 entries) and eviction is rare, so the quadratic scan is
     * cheaper than maintaining a sorted list. */
    while (written < max && tex_budget_over(budget))
    {
        TexBudgetEntry* best = NULL;
        for (int i = 0; i < TEX_BUDGET_MAX_ENTRIES; ++i)
        {
            TexBudgetEntry* e = &budget->entries[i];
            if (e->id == 0 || e->refs != 0 || e->pinned)
                continue;
            if (!best || less_valuable(e, best))
                best = e;
        }
        if (!best)
        {
            /* Everything left is referenced or pinned.  Record it so the
             * caller can report a budget that cannot be satisfied. */
            ++budget->pinned_skips;
            break;
        }
        out[written++] = (int)best->id;
        /* Account immediately so the loop terminates even if the caller
         * frees later. */
        if (budget->vram_used >= best->vram_bytes)
            budget->vram_used -= best->vram_bytes;
        else
            budget->vram_used = 0;
        if (budget->linear_used >= best->linear_bytes)
            budget->linear_used -= best->linear_bytes;
        else
            budget->linear_used = 0;
        if (budget->count > 0)
            --budget->count;
        ++budget->evictions;
        memset(best, 0, sizeof *best);
    }
    if (tex_budget_over(budget))
        ++budget->over_budget_frames;
    return written;
}

void tex_budget_stats(const TexBudget* budget, TexBudgetStats* out)
{
    if (!out) return;
    memset(out, 0, sizeof *out);
    if (!budget) return;
    out->entries = budget->count;
    out->vram_used = budget->vram_used;
    out->linear_used = budget->linear_used;
    out->vram_budget = budget->vram_budget;
    out->linear_budget = budget->linear_budget;
    out->evictions = budget->evictions;
    out->over_budget_frames = budget->over_budget_frames;
    out->pinned_skips = budget->pinned_skips;
    for (int i = 0; i < TEX_BUDGET_MAX_ENTRIES; ++i)
    {
        const TexBudgetEntry* e = &budget->entries[i];
        if (e->id == 0) continue;
        if (e->refs > 0) ++out->referenced;
        if (e->pinned) ++out->pinned;
    }
}
