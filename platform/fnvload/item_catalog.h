/* Item catalog: names, values and weights for the base objects a world uses.
 *
 * The G5M sidecars carry item references only -- a base FormID and a count --
 * because that is all the runtime needs to move a stack around.  The built-in
 * table in item.c knows a couple of dozen hand-written entries; everything else
 * would read "MISC ITEM" in the Pip-Boy.  ``items.idx`` (written by
 * tools/assets/item_index.py) fills that gap with one row per base object the
 * converted cells actually reference.
 *
 * The catalog is optional: a world built with --no-items, or an older build,
 * simply has no file and the built-in table stays authoritative.
 *
 * Data flow:
 *
 *   world_load()          -> item_catalog_load(<dir>/items.idx)
 *   item_load_scene()     -> item_catalog_apply()  (registers into item.c)
 *   item_registry_find()  -> the merged table
 */
#ifndef FNVLOAD_ITEM_CATALOG_H
#define FNVLOAD_ITEM_CATALOG_H

#include <3ds.h>
#include <stdbool.h>

#ifdef __cplusplus
extern "C" {
#endif

#define ITEM_CATALOG_NAME_MAX 24
#define ITEM_CATALOG_MAX 4096

/* On-disk entry flags.  Must match tools/assets/item_index.py. */
#define ITEM_CATALOG_WEAPON 0x1u
#define ITEM_CATALOG_AID 0x2u
#define ITEM_CATALOG_APPAREL 0x4u
#define ITEM_CATALOG_AMMO 0x8u

typedef struct ItemCatalogEntry
{
    u32 base_form_id;
    int value;
    float weight;
    u32 flags;
    char name[ITEM_CATALOG_NAME_MAX];
} ItemCatalogEntry;

/* Reads ``path``.  Returns false and leaves the catalog empty when the file is
 * missing or malformed; that is not an error, it just means the built-in table
 * is used. */
bool item_catalog_load(const char* path);
void item_catalog_free(void);
int item_catalog_count(void);
const ItemCatalogEntry* item_catalog_at(int index);
const ItemCatalogEntry* item_catalog_find(u32 base_form_id);

/* Registers every catalog row into the item registry.  Rows whose base object
 * already has a hand-written definition are left alone: the hand-written one
 * carries combat stats the catalog does not.  Returns how many were added. */
int item_catalog_apply(void);

#ifdef __cplusplus
}
#endif

#endif
