/* Runtime item catalog: names, categories and weapon parameters.
 *
 * The converter only writes a dynamic body (form IDs, shape, material and
 * interaction flags) for a movable reference.  This module turns that into a
 * gameplay item the player can take, stack, equip, fire and drop.  It is
 * platform-neutral: the scene bridge in game.c fills the descriptors from the
 * G5M sidecar, while the host tests register synthetic ones.
 *
 * The catalog is a bounded, append-only table.  Built-in entries cover the
 * common Fallout: New Vegas weapons and consumables; unknown pickups get a
 * conservative generic definition instead of being silently discarded.
 */
#ifndef FNVLOAD_ITEM_H
#define FNVLOAD_ITEM_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define ITEM_MAX 256
#define ITEM_NAME_MAX 32
#define ITEM_AMMO_MAX 16
#define ITEM_DESCRIPTION_MAX 64

/* Item categories.  Values are stable; the converter may classify a body with
 * the same numbers if a later G5M version carries the category. */
typedef enum ItemCategory
{
    ITEM_MISC = 0,
    ITEM_WEAPON,
    ITEM_AMMO,
    ITEM_AID,
    ITEM_APPAREL,
    ITEM_BOOK,
    ITEM_KEY,
    ITEM_CONTAINER,
    ITEM_CATEGORY_COUNT
} ItemCategory;

/* Weapon / usable flags. */
#define ITEM_FLAG_AUTOMATIC   0x0001u
#define ITEM_FLAG_MELEE       0x0002u
#define ITEM_FLAG_TWO_HANDED  0x0004u
#define ITEM_FLAG_EQUIPPABLE  0x0008u
#define ITEM_FLAG_CONSUMABLE  0x0010u
#define ITEM_FLAG_FAVORITE    0x0020u

typedef struct ItemDef
{
    u32 base_form_id;
    u32 category;
    u32 flags;
    u32 value;

    float weight;
    float condition;

    /* Weapon fields.  ``damage`` is also the armour rating or the heal
     * magnitude for non-weapons. */
    float damage;
    float fire_delay;      /* seconds between shots */
    float spread;          /* radians, before the aim multiplier */
    float range;           /* world units */
    int magazine;
    int pellets;
    u32 ammo_base_form_id;

    /* Ammo / consumable fields. */
    int pickup_count;      /* rounds in one ammo box, or units per pickup */
    int effect_amount;     /* HP restored, radiation removed, etc. */

    char name[ITEM_NAME_MAX];
    char ammo_type[ITEM_AMMO_MAX];
    char description[ITEM_DESCRIPTION_MAX];
} ItemDef;

/* Idempotent: installs the built-in catalog once. */
void item_registry_init(void);
/* Test/diagnostic reset.  The next init re-seeds the defaults. */
void item_registry_clear(void);

int item_registry_count(void);
const ItemDef* item_registry_at(int index);
/* Matches by base form ID.  Returns NULL for form ID 0. */
const ItemDef* item_registry_find(u32 base_form_id);
/* Copies the definition into the catalog.  A duplicate base form ID replaces
 * the existing entry so a scene reload cannot grow the table. */
const ItemDef* item_registry_register(const ItemDef* def);

/* Fallback classification for a pickup whose base form is not in the catalog.
 * The generated definition is registered and returned, or NULL when the
 * table is full. */
const ItemDef* item_registry_register_fallback(u32 base_form_id, u32 form_id,
                                               u32 material, float mass);

const char* item_category_name(u32 category);
u32 item_category_for_signature(const char* signature);
bool item_is_weapon(const ItemDef* def);
bool item_is_ammo(const ItemDef* def);

#ifdef __cplusplus
}
#endif

#endif
