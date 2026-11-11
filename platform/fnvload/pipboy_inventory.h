/* Inventory interface used by the ITEMS screen.
 *
 * The renderer never reaches into player.c or a gameplay array: it talks to
 * this provider vtable.  The placeholder provider below is a stand-in until
 * the gameplay inventory exists; it is marked placeholder=true so the UI can
 * label its values as simulated. */
#ifndef PIPBOY_INVENTORY_H
#define PIPBOY_INVENTORY_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

enum
{
    PIPBOY_CAT_WEAPONS = 0,
    PIPBOY_CAT_APPAREL,
    PIPBOY_CAT_AID,
    PIPBOY_CAT_MISC,
    PIPBOY_CAT_AMMO,
    PIPBOY_CAT_FAVORITES,
    PIPBOY_CAT_COUNT
};

enum
{
    PIPBOY_FILTER_ALL = 0,
    PIPBOY_FILTER_FAVORITES,
    PIPBOY_FILTER_EQUIPPED,
    PIPBOY_FILTER_COUNT
};

enum
{
    PIPBOY_SORT_NAME = 0,
    PIPBOY_SORT_WEIGHT,
    PIPBOY_SORT_VALUE,
    PIPBOY_SORT_COUNT
};

#define PIPBOY_ITEM_VIEW_MAX 64

typedef struct PipBoyItem
{
    u32 id;
    const char* name;
    const char* description;
    int category;
    int quantity;
    float weight;
    int condition;      /* 0..100, -1 = not applicable */
    int value;          /* damage or armor rating */
    const char* ammo_type;
    bool equipped;
    bool favorite;
} PipBoyItem;

typedef struct PipBoyInventoryOps
{
    const char* name;
    bool placeholder;
    int (*count)(int category);
    const PipBoyItem* (*get)(int category, int index);
    bool (*equip)(u32 id);
    bool (*drop)(u32 id);
    bool (*toggle_favorite)(u32 id);
} PipBoyInventoryOps;

void pipboy_inventory_set_ops(const PipBoyInventoryOps* ops);
const PipBoyInventoryOps* pipboy_inventory_ops(void);
const PipBoyInventoryOps* pipboy_inventory_placeholder(void);

const char* pipboy_inventory_category_name(int category);
const char* pipboy_inventory_filter_name(int filter);
const char* pipboy_inventory_sort_name(int sort);

/* Copy the matching items into out, sort them and return the count.  Pure
 * logic, safe to unit test on a host. */
int pipboy_inventory_build_view(const PipBoyInventoryOps* ops, int category,
                                int filter, int sort, PipBoyItem* out,
                                int max);

#ifdef __cplusplus
}
#endif

#endif
