/* Lootable containers.  See loot.h for the contract. */

#include <string.h>

#include "loot.h"

typedef struct LootEntry
{
    u32 base_form_id;
    int min_count;
    int max_count;
    u32 weight;
} LootEntry;

/* A corpse carries what its owner was using: ammo, a little aid and
 * occasionally a weapon.  Weights are relative, not percentages. */
static const LootEntry s_corpse_table[] =
{
    { 0x00004241u,  6, 18, 30 },   /* 10MM ROUND */
    { 0x00008ED03u, 6, 18, 20 },   /* 9MM ROUND */
    { 0x00015169u,  1,  1, 25 },   /* STIMPAK */
    { 0x0001519Eu,  1,  2, 20 },   /* NUKA-COLA */
    { 0x00015168u,  1,  1, 10 },   /* RAD-X */
    { 0x00004326u,  1,  1,  8 },   /* COMBAT KNIFE */
    { 0x0000421Cu,  1,  1,  8 },   /* BASEBALL BAT */
};

/* A container is a stash: more ammo, more aid, and the occasional piece of
 * gear. */
static const LootEntry s_container_table[] =
{
    { 0x00004241u, 12, 36, 25 },   /* 10MM ROUND */
    { 0x00004240u, 12, 36, 20 },   /* 5.56MM ROUND */
    { 0x00015169u,  1,  2, 20 },   /* STIMPAK */
    { 0x0001519Eu,  1,  3, 15 },   /* NUKA-COLA */
    { 0x00015167u,  1,  1, 10 },   /* RAD-AWAY */
    { 0x0000434Fu,  1,  1,  8 },   /* 10MM PISTOL */
    { 0x00020423u,  1,  1,  6 },   /* LEATHER ARMOR */
};

static LootContainer s_containers[LOOT_MAX_CONTAINERS];
static int s_count;
static LootContentFn s_provider;

void loot_set_provider(LootContentFn fn)
{
    s_provider = fn;
}

static u32 next_random(u32* state)
{
    *state = (*state * 1664525u) + 1013904223u;
    return *state;
}

void loot_init(void)
{
    memset(s_containers, 0, sizeof s_containers);
    s_count = 0;
    s_provider = NULL;
}

void loot_clear(void)
{
    s_count = 0;
}

int loot_count(void)
{
    return s_count;
}

const LootContainer* loot_at(int index)
{
    if (index < 0 || index >= s_count)
        return NULL;
    return &s_containers[index];
}

LootContainer* loot_find(u32 form_id)
{
    int i;
    if (form_id == 0)
        return NULL;
    for (i = 0; i < s_count; ++i)
        if (s_containers[i].form_id == form_id)
            return &s_containers[i];
    return NULL;
}

/* Weighted pick from a table.  ``roll`` is the raw RNG value. */
static const LootEntry* pick_entry(const LootEntry* table, int count, u32 roll)
{
    u32 total = 0;
    int i;
    for (i = 0; i < count; ++i)
        total += table[i].weight;
    if (total == 0)
        return NULL;
    roll %= total;
    for (i = 0; i < count; ++i)
    {
        if (roll < table[i].weight)
            return &table[i];
        roll -= table[i].weight;
    }
    return &table[count - 1];
}

static void add_item(LootContainer* c, u32 base_form_id, int count)
{
    int i;
    if (count <= 0)
        return;
    /* Stack onto an existing entry so a container never lists the same base
     * object twice. */
    for (i = 0; i < c->count; ++i)
    {
        if (c->items[i].base_form_id == base_form_id)
        {
            c->items[i].count += count;
            return;
        }
    }
    if (c->count >= LOOT_MAX_ITEMS)
        return;
    c->items[c->count].base_form_id = base_form_id;
    c->items[c->count].count = count;
    ++c->count;
}

LootContainer* loot_create(u32 form_id, u32 base_form_id, u32 flags)
{
    LootContainer* c;
    const LootEntry* table;
    int table_count, rolls, i;
    u32 rng;

    if (form_id == 0)
        return NULL;
    c = loot_find(form_id);
    if (c)
        return c;
    if (s_count >= LOOT_MAX_CONTAINERS)
        return NULL;

    c = &s_containers[s_count++];
    memset(c, 0, sizeof *c);
    c->form_id = form_id;
    c->base_form_id = base_form_id;
    c->flags = flags;

    /* Real contents win over the generated ones.  A record that exists but is
     * empty is still authoritative: the player should find nothing, not a
     * rerolled stash. */
    if (s_provider && s_provider(form_id, base_form_id, flags, c->items,
                                 &c->count, &c->caps))
    {
        if (c->count > LOOT_MAX_ITEMS)
            c->count = LOOT_MAX_ITEMS;
        if (c->caps < 0)
            c->caps = 0;
        if (c->count == 0 && c->caps == 0)
            c->flags |= LOOT_FLAG_EMPTY;
        return c;
    }

    rng = (form_id * 2654435761u) | 1u;
    if (flags & LOOT_FLAG_CORPSE)
    {
        table = s_corpse_table;
        table_count = (int)(sizeof s_corpse_table / sizeof s_corpse_table[0]);
        rolls = 1 + (int)(next_random(&rng) % 3u);
        c->caps = (int)(next_random(&rng) % 24u);
    }
    else
    {
        table = s_container_table;
        table_count = (int)(sizeof s_container_table /
                            sizeof s_container_table[0]);
        rolls = 2 + (int)(next_random(&rng) % 3u);
        c->caps = 5 + (int)(next_random(&rng) % 60u);
    }

    for (i = 0; i < rolls; ++i)
    {
        const LootEntry* e = pick_entry(table, table_count, next_random(&rng));
        int span;
        if (!e)
            break;
        span = e->max_count - e->min_count;
        add_item(c, e->base_form_id,
                 e->min_count + (span > 0 ? (int)(next_random(&rng) %
                                                 (u32)(span + 1)) : 0));
    }
    return c;
}

int loot_take(LootContainer* c, int index)
{
    int taken;
    if (!c || index < 0 || index >= c->count)
        return 0;
    taken = c->items[index].count;
    /* Shift the tail down so the list stays dense. */
    if (index + 1 < c->count)
        memmove(&c->items[index], &c->items[index + 1],
                (size_t)(c->count - index - 1) * sizeof c->items[0]);
    --c->count;
    c->items[c->count].base_form_id = 0;
    c->items[c->count].count = 0;
    if (c->count == 0 && c->caps == 0)
        c->flags |= LOOT_FLAG_EMPTY;
    return taken;
}

int loot_take_caps(LootContainer* c)
{
    int caps;
    if (!c)
        return 0;
    caps = c->caps;
    c->caps = 0;
    if (c->count == 0)
        c->flags |= LOOT_FLAG_EMPTY;
    return caps;
}

bool loot_empty(const LootContainer* c)
{
    if (!c)
        return true;
    return c->count == 0 && c->caps == 0;
}

void loot_mark_empty(u32 form_id)
{
    LootContainer* c = loot_find(form_id);
    if (!c)
        return;
    c->count = 0;
    c->caps = 0;
    c->flags |= LOOT_FLAG_EMPTY;
}
