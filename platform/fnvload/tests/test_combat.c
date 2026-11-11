/* Host tests for the item catalog, weapon state and runtime inventory. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#include "item.h"
#include "combat.h"
#include "inventory_runtime.h"
#include "game_state.h"
#include "pipboy_inventory.h"
#include "pipboy_theme.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

#define CHECK_NEAR(a, b, tol) do { \
    ++s_checks; \
    double _a = (a), _b = (b); \
    if (fabs(_a - _b) > (tol)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s = %.6f, expected %.6f\n", \
               __FILE__, __LINE__, #a, _a, _b); \
    } \
} while (0)

/* game_state.c links the Pip-Boy notifications and DATA tab; stub them so
 * the test stays a pure host executable. */
void pipboy_notify(const char* text, u32 color, u32 frames)
{
    (void)text;
    (void)color;
    (void)frames;
}

void pipboy_data_visit(const char* name, int gx, int gy)
{
    (void)name;
    (void)gx;
    (void)gy;
}

void pipboy_data_log(const char* text, u32 frame)
{
    (void)text;
    (void)frame;
}

void pipboy_data_note_door(void)
{
}

const PipBoyTheme* pipboy_theme_current(void)
{
    static PipBoyTheme theme;
    return &theme;
}

static void test_catalog(void)
{
    const ItemDef* pistol;
    const ItemDef* ammo;
    const ItemDef* misc;
    item_registry_init();
    CHECK(item_registry_count() >= 15);
    pistol = item_registry_find(0x0000434Fu);
    CHECK(pistol != NULL);
    CHECK(pistol->category == ITEM_WEAPON);
    CHECK(strcmp(pistol->name, "10MM PISTOL") == 0);
    CHECK(pistol->magazine == 12);
    CHECK(pistol->ammo_base_form_id == 0x00004241u);
    ammo = item_registry_find(0x00004241u);
    CHECK(ammo != NULL);
    CHECK(ammo->category == ITEM_AMMO);
    CHECK(ammo->pickup_count == 12);
    CHECK(strcmp(item_category_name(ITEM_WEAPON), "WEAPONS") == 0);
    CHECK(item_category_for_signature("WEAP") == ITEM_WEAPON);
    CHECK(item_category_for_signature("ALCH") == ITEM_AID);
    CHECK(item_category_for_signature("CONT") == ITEM_CONTAINER);

    misc = item_registry_register_fallback(0x00DEAD01u, 0x00BEEF01u, 2, 2.0f);
    CHECK(misc != NULL);
    CHECK(misc->base_form_id == 0x00DEAD01u);
    CHECK(strlen(misc->name) > 0);
    CHECK(item_registry_find(0x00DEAD01u) == misc);
}

static void test_condition_multiplier(void)
{
    CHECK_NEAR(combat_condition_multiplier(100.0f), 1.0f, 0.0001f);
    CHECK_NEAR(combat_condition_multiplier(75.0f), 1.0f, 0.0001f);
    CHECK_NEAR(combat_condition_multiplier(50.0f), 0.8325f, 0.001f);
    CHECK_NEAR(combat_condition_multiplier(0.0f), 0.4975f, 0.001f);
}

static void test_fire_and_reload(void)
{
    CombatState st;
    CombatInput in;
    CombatShot shots[COMBAT_PELLET_MAX];
    int count;

    combat_init(&st);
    CHECK(combat_equip(&st, 0x0000434Fu, 12, 24, 100.0f));
    CHECK(combat_weapon(&st) != NULL);
    CHECK(combat_can_fire(&st));

    memset(&in, 0, sizeof in);
    in.trigger_pressed = true;
    {
        float eye[3] = { 0.0f, 0.0f, 100.0f };
        count = combat_fire(&st, eye, 0.0f, 0.0f, &in, shots,
                            COMBAT_PELLET_MAX);
    }
    CHECK(count == 1);
    CHECK(st.clip == 11);
    CHECK(shots[0].damage > 0.0f);
    CHECK(fabsf(shots[0].direction[2]) < 0.2f);

    in.trigger_pressed = false;
    in.trigger_held = true;
    count = combat_fire(&st, (const float[3]){ 0, 0, 100 }, 0.0f, 0.0f,
                        &in, shots, COMBAT_PELLET_MAX);
    CHECK(count == 0);   /* fire delay */

    combat_update(&st, 0.25f, &in);
    in.trigger_pressed = true;
    count = combat_fire(&st, (const float[3]){ 0, 0, 100 }, 0.0f, 0.0f,
                        &in, shots, COMBAT_PELLET_MAX);
    CHECK(count == 1);
    CHECK(st.clip == 10);

    st.clip = 1;
    st.reserve = 20;
    CHECK(combat_begin_reload(&st));
    CHECK(combat_is_reloading(&st));
    combat_update(&st, 3.0f, NULL);
    CHECK(!combat_is_reloading(&st));
    CHECK(st.clip == 12);
    CHECK(st.reserve == 9);
}

static void test_melee(void)
{
    CombatState st;
    CombatShot shot;
    combat_init(&st);
    CHECK(combat_equip(&st, 0x00004326u, 0, 0, 100.0f));
    CHECK(combat_weapon(&st) != NULL);
    CHECK(combat_melee(&st, (const float[3]){ 0, 0, 100 }, 0.0f, 0.0f, &shot));
    CHECK(shot.melee);
    CHECK(shot.damage > 0.0f);
    CHECK(!combat_melee(&st, (const float[3]){ 0, 0, 100 }, 0.0f, 0.0f,
                        &shot));
    combat_update(&st, 1.0f, NULL);
    CHECK(combat_melee(&st, (const float[3]){ 0, 0, 100 }, 0.0f, 0.0f, &shot));
}

static void test_inventory_provider(void)
{
    const PipBoyInventoryOps* ops;
    PipBoyItem view[PIPBOY_ITEM_VIEW_MAX];
    const ItemDef* equipped;
    static CombatState combat;
    int count;
    int reserve;

    game_state_init();
    combat_init(&combat);
    inventory_runtime_bind_combat(&combat);
    item_registry_init();
    inventory_runtime_init();

    equipped = inventory_runtime_equipped();
    CHECK(equipped != NULL);
    CHECK(equipped->base_form_id == 0x0000434Fu);

    ops = pipboy_inventory_ops();
    CHECK(ops != NULL);
    CHECK(!ops->placeholder);
    count = pipboy_inventory_build_view(ops, PIPBOY_CAT_WEAPONS,
                                        PIPBOY_FILTER_ALL, PIPBOY_SORT_NAME,
                                        view, PIPBOY_ITEM_VIEW_MAX);
    CHECK(count >= 2);   /* 10mm pistol + combat knife */
    count = pipboy_inventory_build_view(ops, PIPBOY_CAT_AMMO,
                                        PIPBOY_FILTER_ALL, PIPBOY_SORT_NAME,
                                        view, PIPBOY_ITEM_VIEW_MAX);
    CHECK(count >= 1);

    /* Equip the knife through the same action the ITEMS screen uses. */
    CHECK(inventory_runtime_equip(0x00004326u));
    equipped = inventory_runtime_equipped();
    CHECK(equipped != NULL);
    CHECK(equipped->base_form_id == 0x00004326u);

    /* Switch back to the pistol and pick up an ammo box. */
    CHECK(inventory_runtime_cycle_weapon(1) || inventory_runtime_cycle_weapon(-1));
    CHECK(inventory_runtime_equipped()->base_form_id == 0x0000434Fu);
    reserve = inventory_runtime_ammo_count(0x00004241u);
    inventory_runtime_pickup(item_registry_find(0x00004241u), 0x00004241u, 1);
    CHECK(inventory_runtime_ammo_count(0x00004241u) == reserve + 12);

    /* A consumable restores health and is removed. */
    game_state()->hp = 40;
    CHECK(inventory_runtime_use(0x00015169u));
    CHECK(game_state()->hp == 65);

    /* Fallback pickup lands in the catalog and the misc view. */
    CHECK(inventory_runtime_pickup(item_registry_find(0x00DEAD01u),
                                   0x00BEEF01u, 1) != NULL);
    count = pipboy_inventory_build_view(ops, PIPBOY_CAT_MISC,
                                        PIPBOY_FILTER_ALL, PIPBOY_SORT_NAME,
                                        view, PIPBOY_ITEM_VIEW_MAX);
    CHECK(count >= 1);
}

int main(void)
{
    test_catalog();
    test_condition_multiplier();
    test_fire_and_reload();
    test_melee();
    test_inventory_provider();
    printf("%d checks, %d failures\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
