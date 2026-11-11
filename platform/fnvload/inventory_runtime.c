/* Runtime inventory bridge.  See inventory_runtime.h. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "inventory_runtime.h"
#include "game_state.h"
#include "pipboy_inventory.h"
#include "save_inventory.h"

static CombatState* s_combat;
static bool s_initialized;

/* ---- small helpers ------------------------------------------------------- */

static GameState* state(void)
{
    return game_state();
}

static const ItemDef* item_at(int index)
{
    const SaveInventoryEntry* entry;
    GameState* gs = state();
    if (index < 0 || index >= gs->inventory_count)
        return NULL;
    entry = &gs->inventory[index];
    return item_registry_find(entry->base_form_id);
}

static int entry_index(u32 id)
{
    GameState* gs = state();
    int i;
    if (id == 0)
        return -1;
    for (i = 0; i < gs->inventory_count; ++i)
        if (gs->inventory[i].instance_id == id)
            return i;
    for (i = 0; i < gs->inventory_count; ++i)
        if (gs->inventory[i].base_form_id == id)
            return i;
    return -1;
}

static int entry_index_by_base(u32 base_form_id)
{
    GameState* gs = state();
    int i;
    for (i = 0; i < gs->inventory_count; ++i)
        if (gs->inventory[i].base_form_id == base_form_id)
            return i;
    return -1;
}

static void remove_entry_at(int index)
{
    GameState* gs = state();
    if (index < 0 || index >= gs->inventory_count)
        return;
    memmove(&gs->inventory[index], &gs->inventory[index + 1],
            (size_t)(gs->inventory_count - index - 1) *
            sizeof gs->inventory[0]);
    --gs->inventory_count;
}

static int add_entry(u32 base_form_id, u32 instance_id, int count,
                     float condition, u32 flags)
{
    SaveInventoryEntry entry;
    if (base_form_id == 0 || count <= 0)
        return -1;
    memset(&entry, 0, sizeof entry);
    entry.base_form_id = base_form_id;
    entry.instance_id = instance_id ? instance_id : base_form_id;
    entry.count = count;
    entry.condition = condition;
    entry.flags = flags;
    if (!game_state_inventory_add(&entry))
        return -1;
    return entry_index(entry.instance_id);
}

static void set_ammo_entry(u32 ammo_base_form_id, int count)
{
    int index;
    if (ammo_base_form_id == 0)
        return;
    index = entry_index_by_base(ammo_base_form_id);
    if (count <= 0)
    {
        if (index >= 0)
            remove_entry_at(index);
        return;
    }
    if (index >= 0)
    {
        state()->inventory[index].count = count;
        return;
    }
    add_entry(ammo_base_form_id, ammo_base_form_id, count, -1.0f, 0);
}

static void clear_equipped_category(u32 category)
{
    GameState* gs = state();
    int i;
    for (i = 0; i < gs->inventory_count; ++i)
    {
        const ItemDef* def = item_registry_find(gs->inventory[i].base_form_id);
        if (def && def->category == category)
            gs->inventory[i].flags &= ~SAVE_ITEM_FLAG_EQUIPPED;
    }
}

static void rebuild_equipped_lists(void)
{
    GameState* gs = state();
    int i;
    gs->equipped_weapon = 0;
    gs->equipped_apparel_count = 0;
    for (i = 0; i < gs->inventory_count; ++i)
    {
        SaveInventoryEntry* entry = &gs->inventory[i];
        const ItemDef* def;
        if ((entry->flags & SAVE_ITEM_FLAG_EQUIPPED) == 0)
            continue;
        def = item_registry_find(entry->base_form_id);
        if (!def)
            continue;
        if (def->category == ITEM_WEAPON)
            gs->equipped_weapon = entry->base_form_id;
        else if (def->category == ITEM_APPAREL &&
                 gs->equipped_apparel_count < SAVE_MAX_APPAREL)
            gs->equipped_apparel[gs->equipped_apparel_count++] =
                entry->base_form_id;
    }
}

static int weapon_magazine(const ItemDef* def)
{
    if (!def || def->category != ITEM_WEAPON)
        return 0;
    if (def->flags & ITEM_FLAG_MELEE)
        return 0;
    return def->magazine > 0 ? def->magazine : 0;
}

static void sync_weapon_entry_condition(void)
{
    int index;
    GameState* gs = state();
    const ItemDef* def;
    if (!s_combat || s_combat->weapon_id == 0)
        return;
    index = entry_index_by_base(s_combat->weapon_id);
    if (index < 0)
        return;
    def = item_registry_find(s_combat->weapon_id);
    if (!def)
        return;
    if (def->category == ITEM_WEAPON)
        gs->inventory[index].condition = s_combat->condition;
}

void inventory_runtime_sync_combat(void)
{
    GameState* gs = state();
    const ItemDef* def = s_combat ? combat_weapon(s_combat) : NULL;
    if (!gs)
        return;
    if (!s_combat)
    {
        rebuild_equipped_lists();
        return;
    }
    if (!def)
    {
        gs->ammo_current = 0;
        gs->ammo_reserve = 0;
        gs->weapon_condition = -1;
        snprintf(gs->weapon_name, sizeof gs->weapon_name, "UNARMED");
        snprintf(gs->ammo_type, sizeof gs->ammo_type, "-");
        rebuild_equipped_lists();
        return;
    }

    snprintf(gs->weapon_name, sizeof gs->weapon_name, "%s", def->name);
    snprintf(gs->ammo_type, sizeof gs->ammo_type, "%s", def->ammo_type);
    gs->weapon_condition = (int)lroundf(s_combat->condition);
    if (def->flags & ITEM_FLAG_MELEE)
    {
        gs->ammo_current = 0;
        gs->ammo_reserve = 0;
    }
    else
    {
        gs->ammo_current = s_combat->clip;
        gs->ammo_reserve = s_combat->reserve;
        set_ammo_entry(def->ammo_base_form_id, s_combat->reserve);
    }
    sync_weapon_entry_condition();
    rebuild_equipped_lists();
}

const ItemDef* inventory_runtime_equipped(void)
{
    return s_combat ? combat_weapon(s_combat) : NULL;
}

/* ---- equip / ammo -------------------------------------------------------- */

static bool equip_index(int index, bool mark_flags)
{
    GameState* gs = state();
    SaveInventoryEntry* entry;
    const ItemDef* def;
    if (index < 0 || index >= gs->inventory_count)
        return false;
    entry = &gs->inventory[index];
    def = item_registry_find(entry->base_form_id);
    if (!def)
        return false;

    if (def->category == ITEM_WEAPON)
    {
        if (mark_flags)
        {
            clear_equipped_category(ITEM_WEAPON);
            entry->flags |= SAVE_ITEM_FLAG_EQUIPPED;
        }
        gs->equipped_weapon = entry->base_form_id;

        if (s_combat)
        {
            if (s_combat->weapon_id != def->base_form_id)
            {
                int available, clip, reserve;
                /* Return the old magazine to its reserve before changing the
                 * ammo pool. */
                if (s_combat->weapon_id != 0)
                {
                    combat_return_clip(s_combat);
                    inventory_runtime_sync_combat();
                }
                available = inventory_runtime_ammo_count(
                    def->ammo_base_form_id);
                clip = weapon_magazine(def);
                if (clip > available)
                    clip = available;
                if (clip > 0)
                {
                    /* Remove the rounds that go into the magazine. */
                    int ai = entry_index_by_base(def->ammo_base_form_id);
                    if (ai >= 0)
                    {
                        state()->inventory[ai].count -= clip;
                        if (state()->inventory[ai].count <= 0)
                            remove_entry_at(ai);
                    }
                }
                reserve = inventory_runtime_ammo_count(
                    def->ammo_base_form_id);
                combat_equip(s_combat, def->base_form_id, clip, reserve,
                             entry->condition);
            }
            else
            {
                /* Same weapon: keep the loaded magazine, refresh condition. */
                s_combat->condition = entry->condition >= 0.0f
                                    ? entry->condition : 100.0f;
            }
        }
        inventory_runtime_sync_combat();
        return true;
    }

    if (def->category == ITEM_APPAREL)
    {
        if (mark_flags)
        {
            bool was = (entry->flags & SAVE_ITEM_FLAG_EQUIPPED) != 0;
            clear_equipped_category(ITEM_APPAREL);
            if (!was)
                entry->flags |= SAVE_ITEM_FLAG_EQUIPPED;
        }
        rebuild_equipped_lists();
        return true;
    }
    return false;
}

static int first_weapon_index(void)
{
    GameState* gs = state();
    int i;
    for (i = 0; i < gs->inventory_count; ++i)
    {
        const ItemDef* def = item_at(i);
        if (def && def->category == ITEM_WEAPON && gs->inventory[i].count > 0)
            return i;
    }
    return -1;
}

static void refresh_equipped(void)
{
    GameState* gs = state();
    int index = -1;
    int i;
    for (i = 0; i < gs->inventory_count; ++i)
    {
        const ItemDef* def = item_at(i);
        if (!def || def->category != ITEM_WEAPON)
            continue;
        if (gs->inventory[i].flags & SAVE_ITEM_FLAG_EQUIPPED)
        {
            index = i;
            break;
        }
    }
    if (index < 0)
    {
        index = first_weapon_index();
        if (index >= 0)
            equip_index(index, true);
    }
    else
        equip_index(index, false);

    if (index < 0 && s_combat)
        combat_holster(s_combat);
    inventory_runtime_sync_combat();
}

void inventory_runtime_bind_combat(CombatState* combat)
{
    s_combat = combat;
    if (s_combat)
        refresh_equipped();
}

int inventory_runtime_ammo_count(u32 ammo_base_form_id)
{
    GameState* gs = state();
    int i, total = 0;
    if (ammo_base_form_id == 0)
        return 0;
    for (i = 0; i < gs->inventory_count; ++i)
        if (gs->inventory[i].base_form_id == ammo_base_form_id &&
            gs->inventory[i].count > 0)
            total += gs->inventory[i].count;
    return total;
}

int inventory_runtime_add_ammo(u32 ammo_base_form_id, int rounds)
{
    int index;
    if (ammo_base_form_id == 0 || rounds <= 0)
        return 0;
    if (s_combat && s_combat->weapon_id != 0)
    {
        const ItemDef* current = combat_weapon(s_combat);
        if (current && current->ammo_base_form_id == ammo_base_form_id &&
            !(current->flags & ITEM_FLAG_MELEE))
        {
            combat_add_reserve(s_combat, rounds);
            inventory_runtime_sync_combat();
            return rounds;
        }
    }
    index = entry_index_by_base(ammo_base_form_id);
    if (index >= 0)
    {
        state()->inventory[index].count += rounds;
        if (state()->inventory[index].count > SAVE_INVENTORY_MAX_COUNT)
            state()->inventory[index].count = SAVE_INVENTORY_MAX_COUNT;
    }
    else
        add_entry(ammo_base_form_id, ammo_base_form_id, rounds, -1.0f, 0);
    return rounds;
}

const ItemDef* inventory_runtime_pickup(const ItemDef* def, u32 instance_id,
                                        int count)
{
    GameState* gs = state();
    int index;
    if (!def || count <= 0)
        return NULL;
    if (instance_id == 0)
        instance_id = def->base_form_id;

    if (def->category == ITEM_AMMO)
    {
        int rounds = def->pickup_count > 0 ? def->pickup_count : 1;
        inventory_runtime_add_ammo(def->base_form_id, rounds * count);
        return def;
    }

    index = add_entry(def->base_form_id, instance_id, count,
                      def->category == ITEM_WEAPON ||
                      def->category == ITEM_APPAREL
                      ? (def->condition >= 0.0f ? def->condition : 100.0f)
                      : -1.0f,
                      0);
    if (index < 0)
        return NULL;
    if (def->category == ITEM_WEAPON && gs->equipped_weapon == 0)
        equip_index(index, true);
    return def;
}

bool inventory_runtime_equip(u32 base_form_id)
{
    return inventory_runtime_use(base_form_id);
}

bool inventory_runtime_use(u32 id)
{
    GameState* gs = state();
    int index = entry_index(id);
    const ItemDef* def;
    if (index < 0)
        return false;
    def = item_registry_find(gs->inventory[index].base_form_id);
    if (!def)
        return false;

    if (def->category == ITEM_WEAPON || def->category == ITEM_APPAREL)
        return equip_index(index, true);

    if (def->category == ITEM_AID)
    {
        if (strstr(def->name, "RAD") != NULL)
        {
            gs->radiation -= def->effect_amount;
            if (gs->radiation < 0)
                gs->radiation = 0;
        }
        else
        {
            gs->hp += def->effect_amount;
            if (gs->hp > gs->max_hp)
                gs->hp = gs->max_hp;
        }
        if (gs->inventory[index].count > 1)
            --gs->inventory[index].count;
        else
            remove_entry_at(index);
        return true;
    }
    return false;
}

bool inventory_runtime_drop(u32 id)
{
    GameState* gs = state();
    int index = entry_index(id);
    const ItemDef* def;
    if (index < 0)
        return false;
    def = item_registry_find(gs->inventory[index].base_form_id);
    if (!def)
        return false;

    if (def->category == ITEM_AMMO && s_combat &&
        s_combat->weapon_id != 0)
    {
        const ItemDef* current = combat_weapon(s_combat);
        if (current && current->ammo_base_form_id == def->base_form_id)
        {
            combat_take_reserve(s_combat, 1);
            inventory_runtime_sync_combat();
            return true;
        }
    }

    if (gs->inventory[index].flags & SAVE_ITEM_FLAG_EQUIPPED)
        gs->inventory[index].flags &= ~SAVE_ITEM_FLAG_EQUIPPED;
    if (gs->inventory[index].count > 1)
        --gs->inventory[index].count;
    else
        remove_entry_at(index);
    if (def->category == ITEM_WEAPON)
        refresh_equipped();
    return true;
}

bool inventory_runtime_toggle_favorite(u32 id)
{
    int index = entry_index(id);
    if (index < 0)
        return false;
    state()->inventory[index].flags ^= SAVE_ITEM_FLAG_FAVORITE;
    return true;
}

bool inventory_runtime_cycle_weapon(int direction)
{
    GameState* gs = state();
    int indices[SAVE_MAX_INVENTORY];
    int count = 0, current = -1, i, next;
    for (i = 0; i < gs->inventory_count; ++i)
    {
        const ItemDef* def = item_at(i);
        if (!def || def->category != ITEM_WEAPON || gs->inventory[i].count <= 0)
            continue;
        if (gs->inventory[i].flags & SAVE_ITEM_FLAG_EQUIPPED)
            current = count;
        indices[count++] = i;
    }
    if (count <= 0)
        return false;
    if (direction == 0)
        direction = 1;
    if (current < 0)
        next = direction > 0 ? 0 : count - 1;
    else
        next = (current + (direction > 0 ? 1 : -1) + count) % count;
    if (count == 1 && current >= 0)
        return true;
    return equip_index(indices[next], true);
}

/* ---- Pip-Boy ITEMS provider --------------------------------------------- */

static int pipboy_category_for(u32 category)
{
    switch (category)
    {
    case ITEM_WEAPON:  return PIPBOY_CAT_WEAPONS;
    case ITEM_APPAREL: return PIPBOY_CAT_APPAREL;
    case ITEM_AID:     return PIPBOY_CAT_AID;
    case ITEM_AMMO:    return PIPBOY_CAT_AMMO;
    default:           return PIPBOY_CAT_MISC;
    }
}

static bool entry_visible(const SaveInventoryEntry* entry,
                          const ItemDef* def, int category)
{
    if (!entry || !def || entry->count <= 0)
        return false;
    if (category == PIPBOY_CAT_FAVORITES)
        return (entry->flags & SAVE_ITEM_FLAG_FAVORITE) != 0;
    return pipboy_category_for(def->category) == category;
}

static int runtime_count(int category)
{
    GameState* gs = state();
    int i, n = 0;
    for (i = 0; i < gs->inventory_count; ++i)
        if (entry_visible(&gs->inventory[i], item_at(i), category))
            ++n;
    return n;
}

static PipBoyItem s_view_item;

static const PipBoyItem* runtime_get(int category, int index)
{
    GameState* gs = state();
    int i, n = 0;
    if (index < 0)
        return NULL;
    for (i = 0; i < gs->inventory_count; ++i)
    {
        SaveInventoryEntry* entry = &gs->inventory[i];
        const ItemDef* def = item_at(i);
        if (!entry_visible(entry, def, category))
            continue;
        if (n++ != index)
            continue;
        memset(&s_view_item, 0, sizeof s_view_item);
        s_view_item.id = entry->instance_id ? entry->instance_id
                                            : entry->base_form_id;
        s_view_item.name = def->name;
        s_view_item.description = def->description;
        s_view_item.category = pipboy_category_for(def->category);
        s_view_item.quantity = entry->count;
        s_view_item.weight = def->weight;
        s_view_item.condition = (def->category == ITEM_WEAPON ||
                                 def->category == ITEM_APPAREL)
                              ? (int)lroundf(entry->condition) : -1;
        s_view_item.value = (def->category == ITEM_WEAPON ||
                             def->category == ITEM_APPAREL)
                          ? (int)lroundf(def->damage)
                          : (def->category == ITEM_AID ? def->effect_amount
                                                       : (int)def->value);
        s_view_item.ammo_type = def->ammo_type;
        s_view_item.equipped =
            (entry->flags & SAVE_ITEM_FLAG_EQUIPPED) != 0;
        s_view_item.favorite =
            (entry->flags & SAVE_ITEM_FLAG_FAVORITE) != 0;
        return &s_view_item;
    }
    return NULL;
}

static bool runtime_equip(u32 id)
{
    return inventory_runtime_use(id);
}

static bool runtime_drop(u32 id)
{
    return inventory_runtime_drop(id);
}

static bool runtime_favorite(u32 id)
{
    return inventory_runtime_toggle_favorite(id);
}

static const PipBoyInventoryOps s_ops =
{
    "RUNTIME",
    false,
    runtime_count,
    runtime_get,
    runtime_equip,
    runtime_drop,
    runtime_favorite
};

/* ---- starting kit -------------------------------------------------------- */

static void seed_defaults(void)
{
    GameState* gs = state();
    if (gs->inventory_count > 0)
        return;
    add_entry(0x0000434Fu, 0x0000434Fu, 1, 100.0f,
              SAVE_ITEM_FLAG_EQUIPPED);
    add_entry(0x00004241u, 0x00004241u, 36, -1.0f, 0);
    add_entry(0x00004326u, 0x00004326u, 1, 100.0f, 0);
    add_entry(0x00015169u, 0x00015169u, 2, -1.0f, 0);
    add_entry(0x00020423u, 0x00020423u, 1, 100.0f, 0);
    gs->equipped_weapon = 0x0000434Fu;
}

void inventory_runtime_init(void)
{
    item_registry_init();
    pipboy_inventory_set_ops(&s_ops);
    if (!s_initialized)
        s_initialized = true;
    seed_defaults();
    refresh_equipped();
}

void inventory_runtime_on_load(void)
{
    item_registry_init();
    pipboy_inventory_set_ops(&s_ops);
    seed_defaults();
    if (s_combat)
        combat_init(s_combat);
    refresh_equipped();
}
