/* Runtime inventory: binds GameState entries to the item catalog, the
 * Pip-Boy ITEMS provider and the combat state.
 *
 * Inventory entries are the save-facing source of truth.  For a ranged
 * weapon, the ammo entry is the reserve; the loaded magazine lives in
 * CombatState and is returned to the reserve when the player switches
 * weapons.  That keeps the existing CES1 inventory section sufficient without
 * adding a combat save section.
 */
#ifndef FNVLOAD_INVENTORY_RUNTIME_H
#define FNVLOAD_INVENTORY_RUNTIME_H

#include "pipboy_types.h"
#include "combat.h"
#include "item.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Installs the Pip-Boy provider, seeds a starting kit when the inventory is
 * empty and equips the flagged weapon.  Safe to call again after a load. */
void inventory_runtime_init(void);
void inventory_runtime_bind_combat(CombatState* combat);
/* Rebuild the equipped weapon and combat ammo after a save commit. */
void inventory_runtime_on_load(void);

const ItemDef* inventory_runtime_pickup(const ItemDef* def, u32 instance_id,
                                        int count);
/* Returns the number of rounds added to the reserve/inventory. */
int inventory_runtime_add_ammo(u32 ammo_base_form_id, int rounds);
int inventory_runtime_ammo_count(u32 ammo_base_form_id);

bool inventory_runtime_use(u32 id);
bool inventory_runtime_equip(u32 base_form_id);
bool inventory_runtime_cycle_weapon(int direction);
bool inventory_runtime_drop(u32 id);
bool inventory_runtime_toggle_favorite(u32 id);

/* Copies clip/reserve/condition/weapon name into GameState.  Call after a
 * shot, reload, pickup or weapon switch. */
void inventory_runtime_sync_combat(void);
const ItemDef* inventory_runtime_equipped(void);

#ifdef __cplusplus
}
#endif

#endif
