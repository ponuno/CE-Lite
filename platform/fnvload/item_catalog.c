/* Item catalog.  See item_catalog.h for the contract. */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "item_catalog.h"
#include "item.h"
#include "plat.h"

#define ITEM_CATALOG_MAGIC "I5M1"
#define ITEM_CATALOG_VERSION 1u
#define ITEM_CATALOG_HEADER_SIZE 12u
#define ITEM_CATALOG_ENTRY_SIZE 40u

static ItemCatalogEntry s_entries[ITEM_CATALOG_MAX];
static int s_count;

static u32 read_u32(const u8* p)
{
    return (u32)p[0] | ((u32)p[1] << 8) | ((u32)p[2] << 16) |
           ((u32)p[3] << 24);
}

static float read_f32(const u8* p)
{
    u32 bits = read_u32(p);
    float value;
    memcpy(&value, &bits, sizeof value);
    return value;
}

void item_catalog_free(void)
{
    s_count = 0;
}

int item_catalog_count(void)
{
    return s_count;
}

const ItemCatalogEntry* item_catalog_at(int index)
{
    if (index < 0 || index >= s_count)
        return NULL;
    return &s_entries[index];
}

const ItemCatalogEntry* item_catalog_find(u32 base_form_id)
{
    int i;
    if (base_form_id == 0)
        return NULL;
    for (i = 0; i < s_count; ++i)
        if (s_entries[i].base_form_id == base_form_id)
            return &s_entries[i];
    return NULL;
}

bool item_catalog_load(const char* path)
{
    FILE* f;
    u8 header[ITEM_CATALOG_HEADER_SIZE];
    u8 row[ITEM_CATALOG_ENTRY_SIZE];
    u32 count, i;

    item_catalog_free();
    if (!path)
        return false;
    f = fopen(path, "rb");
    if (!f)
    {
        plat_log("item: no catalog at %s; using the built-in table\n", path);
        return false;
    }
    if (fread(header, 1, sizeof header, f) != sizeof header ||
        memcmp(header, ITEM_CATALOG_MAGIC, 4) != 0 ||
        read_u32(header + 4) != ITEM_CATALOG_VERSION)
    {
        plat_log("item: %s: bad catalog header\n", path);
        fclose(f);
        return false;
    }
    count = read_u32(header + 8);
    if (count > ITEM_CATALOG_MAX)
    {
        plat_log("item: %s: %u entries, clamping to %d\n", path,
                 (unsigned)count, ITEM_CATALOG_MAX);
        count = ITEM_CATALOG_MAX;
    }
    for (i = 0; i < count; ++i)
    {
        ItemCatalogEntry* entry = &s_entries[s_count];
        if (fread(row, 1, sizeof row, f) != sizeof row)
            break;
        entry->base_form_id = read_u32(row);
        entry->value = (int)read_u32(row + 4);
        entry->weight = read_f32(row + 8);
        entry->flags = read_u32(row + 12);
        memcpy(entry->name, row + 16, ITEM_CATALOG_NAME_MAX);
        entry->name[ITEM_CATALOG_NAME_MAX - 1] = '\0';
        if (entry->base_form_id == 0)
            continue;
        ++s_count;
    }
    fclose(f);
    plat_log("item: catalog %s: %d entries\n", path, s_count);
    return s_count > 0;
}

/* Category for a catalog row.  The catalog carries the base-object signature
 * as a flag word, which is a far better hint than the physics material the
 * fallback path has to use. */
static u32 catalog_category(const ItemCatalogEntry* entry)
{
    if (entry->flags & ITEM_CATALOG_WEAPON)
        return ITEM_WEAPON;
    if (entry->flags & ITEM_CATALOG_AMMO)
        return ITEM_AMMO;
    if (entry->flags & ITEM_CATALOG_AID)
        return ITEM_AID;
    if (entry->flags & ITEM_CATALOG_APPAREL)
        return ITEM_APPAREL;
    return ITEM_MISC;
}

int item_catalog_apply(void)
{
    int added = 0;
    int i;
    item_registry_init();
    for (i = 0; i < s_count; ++i)
    {
        const ItemCatalogEntry* entry = &s_entries[i];
        ItemDef def;
        u32 category;
        /* A hand-written definition carries combat stats the catalog does not,
         * so it wins. */
        if (item_registry_find(entry->base_form_id))
            continue;
        category = catalog_category(entry);
        memset(&def, 0, sizeof def);
        def.base_form_id = entry->base_form_id;
        def.category = category;
        def.value = entry->value > 0 ? (u32)entry->value : 1u;
        def.weight = entry->weight > 0.0f ? entry->weight : 0.1f;
        def.pickup_count = 1;
        def.condition = category == ITEM_APPAREL ? 100.0f : -1.0f;
        if (category == ITEM_WEAPON)
        {
            def.flags = ITEM_FLAG_EQUIPPABLE | ITEM_FLAG_MELEE;
            def.damage = 8.0f;
            def.fire_delay = 0.5f;
            def.range = 96.0f;
        }
        else if (category == ITEM_AID)
        {
            def.flags = ITEM_FLAG_CONSUMABLE;
            def.effect_amount = 10;
        }
        else if (category == ITEM_AMMO)
        {
            def.pickup_count = 12;
        }
        snprintf(def.name, sizeof def.name, "%s", entry->name);
        snprintf(def.ammo_type, sizeof def.ammo_type, "-");
        if (item_registry_register(&def))
            ++added;
    }
    if (added)
        plat_log("item: %d catalog definitions registered\n", added);
    return added;
}
