/* Inventory provider interface and the placeholder item set. */

#include <string.h>

#include "pipboy_inventory.h"

static const PipBoyInventoryOps* s_ops;

/* ---- placeholder provider ------------------------------------------------ */

static PipBoyItem s_demo_items[] =
{
    { 1, "10MM PISTOL", "A RELIABLE SIDEARM. WELL WORN.",
      PIPBOY_CAT_WEAPONS, 1, 3.5f, 87, 18, "10MM", true, true },
    { 2, "VARMINT RIFLE", "LONG-RANGE RIFLE WITH A WORN ACTION.",
      PIPBOY_CAT_WEAPONS, 1, 5.0f, 64, 24, ".308", false, false },
    { 3, "COMBAT KNIFE", "BALANCED BLADE. QUIET AND FAST.",
      PIPBOY_CAT_WEAPONS, 1, 1.0f, 92, 12, "-", false, false },
    { 4, "LEATHER ARMOR", "PATCHED HIDE ARMOR WITH METAL PLATES.",
      PIPBOY_CAT_APPAREL, 1, 8.0f, 71, 12, "-", true, false },
    { 5, "JUMPSUIT", "STANDARD ISSUE. LIGHT AND COMFORTABLE.",
      PIPBOY_CAT_APPAREL, 1, 1.0f, 100, 2, "-", false, false },
    { 6, "STIMPAK", "RESTORES 25 HEALTH.",
      PIPBOY_CAT_AID, 3, 0.1f, -1, 25, "-", false, true },
    { 7, "RAD-X", "INCREASES RADIATION RESISTANCE.",
      PIPBOY_CAT_AID, 2, 0.1f, -1, 25, "-", false, false },
    { 8, "PURIFIED WATER", "RESTORES 10 HEALTH.",
      PIPBOY_CAT_AID, 4, 0.5f, -1, 10, "-", false, false },
    { 9, "SCRAP METAL", "SALVAGE. USEFUL AT A WORKBENCH.",
      PIPBOY_CAT_MISC, 12, 1.0f, -1, 1, "-", false, false },
    { 10, "LOCKPICK", "A THIN STEEL PICK.",
      PIPBOY_CAT_MISC, 8, 0.1f, -1, 2, "-", false, false },
    { 11, "10MM ROUND", "STANDARD PISTOL AMMUNITION.",
      PIPBOY_CAT_AMMO, 48, 0.0f, -1, 1, "10MM", false, false },
    { 12, ".308 ROUND", "RIFLE AMMUNITION.",
      PIPBOY_CAT_AMMO, 14, 0.0f, -1, 1, ".308", false, false }
};

#define DEMO_COUNT ((int)(sizeof s_demo_items / sizeof s_demo_items[0]))

static bool demo_matches(const PipBoyItem* item, int category)
{
    if (item->quantity <= 0)
        return false;
    if (category == PIPBOY_CAT_FAVORITES)
        return item->favorite;
    return item->category == category;
}

static int demo_count(int category)
{
    int i, n = 0;
    for (i = 0; i < DEMO_COUNT; ++i)
        if (demo_matches(&s_demo_items[i], category))
            ++n;
    return n;
}

static const PipBoyItem* demo_get(int category, int index)
{
    int i, n = 0;
    if (index < 0)
        return NULL;
    for (i = 0; i < DEMO_COUNT; ++i)
    {
        if (!demo_matches(&s_demo_items[i], category))
            continue;
        if (n == index)
            return &s_demo_items[i];
        ++n;
    }
    return NULL;
}

static PipBoyItem* demo_find(u32 id)
{
    int i;
    for (i = 0; i < DEMO_COUNT; ++i)
        if (s_demo_items[i].id == id)
            return &s_demo_items[i];
    return NULL;
}

static bool demo_equip(u32 id)
{
    PipBoyItem* item = demo_find(id);
    int i;
    if (!item || item->quantity <= 0)
        return false;
    if (item->category == PIPBOY_CAT_AID)
    {
        if (item->quantity <= 0)
            return false;
        --item->quantity;
        return true;
    }
    if (item->category != PIPBOY_CAT_WEAPONS &&
        item->category != PIPBOY_CAT_APPAREL)
        return false;
    if (item->equipped)
        return true;
    for (i = 0; i < DEMO_COUNT; ++i)
        if (s_demo_items[i].category == item->category)
            s_demo_items[i].equipped = false;
    item->equipped = true;
    return true;
}

static bool demo_drop(u32 id)
{
    PipBoyItem* item = demo_find(id);
    if (!item || item->quantity <= 0)
        return false;
    --item->quantity;
    if (item->quantity <= 0)
        item->equipped = false;
    return true;
}

static bool demo_toggle_favorite(u32 id)
{
    PipBoyItem* item = demo_find(id);
    if (!item)
        return false;
    item->favorite = !item->favorite;
    return true;
}

static const PipBoyInventoryOps s_demo_ops =
{
    "DEMO",
    true,
    demo_count,
    demo_get,
    demo_equip,
    demo_drop,
    demo_toggle_favorite
};

/* ---- provider selection -------------------------------------------------- */

void pipboy_inventory_set_ops(const PipBoyInventoryOps* ops)
{
    s_ops = ops ? ops : &s_demo_ops;
}

const PipBoyInventoryOps* pipboy_inventory_ops(void)
{
    if (!s_ops)
        s_ops = &s_demo_ops;
    return s_ops;
}

const PipBoyInventoryOps* pipboy_inventory_placeholder(void)
{
    return &s_demo_ops;
}

const char* pipboy_inventory_category_name(int category)
{
    switch (category)
    {
    case PIPBOY_CAT_WEAPONS:   return "WEAPONS";
    case PIPBOY_CAT_APPAREL:   return "APPAREL";
    case PIPBOY_CAT_AID:       return "AID";
    case PIPBOY_CAT_MISC:      return "MISC";
    case PIPBOY_CAT_AMMO:      return "AMMO";
    case PIPBOY_CAT_FAVORITES: return "FAVORITES";
    default:                   return "?";
    }
}

const char* pipboy_inventory_filter_name(int filter)
{
    switch (filter)
    {
    case PIPBOY_FILTER_FAVORITES: return "FAVORITES";
    case PIPBOY_FILTER_EQUIPPED:  return "EQUIPPED";
    default:                      return "ALL";
    }
}

const char* pipboy_inventory_sort_name(int sort)
{
    switch (sort)
    {
    case PIPBOY_SORT_WEIGHT: return "WEIGHT";
    case PIPBOY_SORT_VALUE:  return "VALUE";
    default:                 return "NAME";
    }
}

/* ---- view building ------------------------------------------------------- */

static bool passes_filter(const PipBoyItem* item, int filter)
{
    switch (filter)
    {
    case PIPBOY_FILTER_FAVORITES: return item->favorite;
    case PIPBOY_FILTER_EQUIPPED:  return item->equipped;
    default:                      return true;
    }
}

static int compare_items(const PipBoyItem* a, const PipBoyItem* b, int sort)
{
    switch (sort)
    {
    case PIPBOY_SORT_WEIGHT:
        if (a->weight < b->weight) return 1;
        if (a->weight > b->weight) return -1;
        break;
    case PIPBOY_SORT_VALUE:
        if (a->value < b->value) return 1;
        if (a->value > b->value) return -1;
        break;
    default:
        break;
    }
    return strcmp(a->name, b->name);
}

int pipboy_inventory_build_view(const PipBoyInventoryOps* ops, int category,
                                int filter, int sort, PipBoyItem* out,
                                int max)
{
    int i, n, count;
    if (!ops || !out || max <= 0)
        return 0;
    if (category < 0 || category >= PIPBOY_CAT_COUNT)
        category = PIPBOY_CAT_WEAPONS;
    if (filter < 0 || filter >= PIPBOY_FILTER_COUNT)
        filter = PIPBOY_FILTER_ALL;
    if (sort < 0 || sort >= PIPBOY_SORT_COUNT)
        sort = PIPBOY_SORT_NAME;
    count = ops->count ? ops->count(category) : 0;
    n = 0;
    for (i = 0; i < count && n < max; ++i)
    {
        const PipBoyItem* item = ops->get ? ops->get(category, i) : NULL;
        if (!item || item->quantity <= 0 || !passes_filter(item, filter))
            continue;
        out[n++] = *item;
    }
    /* Insertion sort: the view is bounded (PIPBOY_ITEM_VIEW_MAX). */
    for (i = 1; i < n; ++i)
    {
        PipBoyItem key = out[i];
        int j = i - 1;
        while (j >= 0 && compare_items(&out[j], &key, sort) > 0)
        {
            out[j + 1] = out[j];
            --j;
        }
        out[j + 1] = key;
    }
    return n;
}
