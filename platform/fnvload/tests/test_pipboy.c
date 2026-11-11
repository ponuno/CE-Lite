/* Host unit tests for the platform-neutral Pip-Boy logic.
 *
 * Build with a host C compiler:
 *   make -C platform/fnvload/tests run
 * The 3DS build does not include this file. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "game_pause.h"
#include "game_state.h"
#include "pipboy.h"
#include "pipboy_state.h"
#include "pipboy_input.h"
#include "pipboy_notify.h"
#include "pipboy_settings.h"
#include "pipboy_inventory.h"
#include "pipboy_map.h"
#include "pipboy_data.h"
#include "pipboy_theme.h"
#include "pipboy_draw.h"

static int s_failures;
static int s_checks;

#define CHECK(cond) do { \
    ++s_checks; \
    if (!(cond)) { \
        ++s_failures; \
        printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond); \
    } \
} while (0)

/* game_state.c calls the frame-aware wrapper implemented in pipboy.c.  The
 * host test links the pure modules only, so provide a stub. */
void pipboy_notify(const char* text, u32 color, u32 frames)
{
    (void)text;
    (void)color;
    (void)frames;
}

static void test_hit_testing(void)
{
    PipBoyRect r = { 10, 20, 30, 40 };
    CHECK(pipboy_hit_test(10, 20, r));
    CHECK(pipboy_hit_test(39, 59, r));
    CHECK(!pipboy_hit_test(40, 60, r));
    CHECK(!pipboy_hit_test(9, 20, r));
    CHECK(!pipboy_hit_test(10, 19, r));
    CHECK(pipboy_hit_test(20, PIPBOY_TAB_Y + 2, pipboy_tab_rect(0)));
    CHECK(!pipboy_hit_test(80, PIPBOY_TAB_Y + 2, pipboy_tab_rect(0)));
    CHECK(pipboy_hit_test(81, PIPBOY_TAB_Y + 2, pipboy_tab_rect(1)));
}

static void test_focus_move(void)
{
    CHECK(pipboy_focus_move(0, 5, 0, 1, 1) == 1);
    CHECK(pipboy_focus_move(1, 5, 0, -1, 1) == 0);
    CHECK(pipboy_focus_move(0, 5, 0, 99, 1) == 4);
    CHECK(pipboy_focus_move(4, 5, 0, 1, 1) == 4);
    CHECK(pipboy_focus_move(0, 7, 2, 0, 3) == 2);
    CHECK(pipboy_focus_move(0, 7, 0, 1, 3) == 3);
    CHECK(pipboy_focus_move(3, 7, 1, 0, 3) == 4);
    CHECK(pipboy_focus_move(5, 7, 1, 0, 3) == 5);
    CHECK(pipboy_focus_move(5, 7, 0, 1, 3) == 6);
    CHECK(pipboy_focus_move(6, 7, 1, 0, 3) == 6);
    CHECK(pipboy_focus_move(0, 0, 0, 1, 1) == 0);
    CHECK(pipboy_focus_clamp(-3, 5) == 0);
    CHECK(pipboy_focus_clamp(9, 5) == 4);
}

static void test_scroll(void)
{
    int scroll = 0;
    pipboy_scroll_into_view(6, &scroll, 3, 10);
    CHECK(scroll == 4);
    pipboy_scroll_into_view(0, &scroll, 3, 10);
    CHECK(scroll == 0);
    pipboy_scroll_into_view(9, &scroll, 3, 10);
    CHECK(scroll == 7);
}

static void test_tab_switching(void)
{
    pipboy_state_reset();
    CHECK(pipboy_state_tab() == PIPBOY_TAB_STAT);
    pipboy_state_next_tab(1);
    CHECK(pipboy_state_tab() == PIPBOY_TAB_ITEMS);
    pipboy_state_next_tab(1);
    pipboy_state_next_tab(1);
    CHECK(pipboy_state_tab() == PIPBOY_TAB_MAP);
    pipboy_state_next_tab(1);
    CHECK(pipboy_state_tab() == PIPBOY_TAB_STAT);
    pipboy_state_next_tab(-1);
    CHECK(pipboy_state_tab() == PIPBOY_TAB_MAP);
    pipboy_state_set_tab(PIPBOY_TAB_DATA);
    CHECK(pipboy_state_tab() == PIPBOY_TAB_DATA);
    pipboy_state_set_tab((PipBoyTab)PIPBOY_TAB_COUNT);
    CHECK(pipboy_state_tab() == PIPBOY_TAB_DATA);
}

static void test_modal_push_pop(void)
{
    pipboy_state_reset();
    pipboy_state_set_tab(PIPBOY_TAB_DATA);
    CHECK(!game_is_paused());
    CHECK(pipboy_state_open(PIPBOY_MODE_INVENTORY));
    CHECK(pipboy_state_mode() == PIPBOY_MODE_INVENTORY);
    CHECK(game_is_paused());
    CHECK(game_pause_reason() == PIPBOY_PAUSE_INVENTORY);
    CHECK(!pipboy_state_open(PIPBOY_MODE_INVENTORY)); /* duplicate */
    CHECK(game_pause_depth(PIPBOY_PAUSE_INVENTORY) == 1);
    CHECK(pipboy_state_open(PIPBOY_MODE_SETTINGS));
    CHECK(pipboy_state_mode() == PIPBOY_MODE_SETTINGS);
    CHECK(game_pause_reason() == PIPBOY_PAUSE_SETTINGS);
    CHECK(pipboy_state_depth() == 2);
    CHECK(pipboy_state_close());
    CHECK(pipboy_state_mode() == PIPBOY_MODE_INVENTORY);
    CHECK(game_pause_reason() == PIPBOY_PAUSE_INVENTORY);
    CHECK(pipboy_state_close());
    CHECK(pipboy_state_mode() == PIPBOY_MODE_LIVE);
    CHECK(!game_is_paused());
    CHECK(pipboy_state_tab() == PIPBOY_TAB_DATA); /* restored */
    CHECK(!pipboy_state_close());
}

static void test_pause_stack(void)
{
    game_pause_reset();
    CHECK(!game_is_paused());
    game_push_pause(PIPBOY_PAUSE_INVENTORY);
    game_push_pause(PIPBOY_PAUSE_SETTINGS);
    CHECK(game_pause_reason() == PIPBOY_PAUSE_SETTINGS);
    game_push_pause(PIPBOY_PAUSE_INVENTORY);
    CHECK(game_pause_depth(PIPBOY_PAUSE_INVENTORY) == 2);
    game_pop_pause(PIPBOY_PAUSE_SETTINGS);
    CHECK(game_pause_reason() == PIPBOY_PAUSE_INVENTORY);
    CHECK(game_pause_depth(PIPBOY_PAUSE_INVENTORY) == 2);
    game_pop_pause(PIPBOY_PAUSE_INVENTORY);
    CHECK(game_is_paused());
    game_pop_pause(PIPBOY_PAUSE_INVENTORY);
    CHECK(!game_is_paused());
    game_pop_pause(PIPBOY_PAUSE_INVENTORY); /* no-op */
    CHECK(!game_is_paused());
    game_push_pause(PIPBOY_PAUSE_NONE);     /* ignored */
    CHECK(!game_is_paused());
    game_push_pause(PIPBOY_PAUSE_DEAD);
    CHECK(game_pause_reason() == PIPBOY_PAUSE_DEAD);
    game_pause_reset();
    CHECK(!game_is_paused());
}

static void test_settings_roundtrip(void)
{
    PipBoySettings s;
    PipBoySettings loaded;
    const char* path = "pipboy_test.cfg";
    remove(path);
    pipboy_settings_defaults(&s);
    s.theme = PIPBOY_THEME_AMBER;
    s.scanlines = false;
    s.flicker = true;
    s.debug_hud = true;
    s.master_volume = 33;
    s.music_volume = 44;
    s.effects_volume = 55;
    s.sensitivity = 1.25f;
    s.invert_y = true;
    s.default_tab = PIPBOY_TAB_MAP;
    s.map_zoom = 7;
    s.bindings[PIPBOY_ACTION_FILTER] = KEY_Y;
    s.bindings[PIPBOY_ACTION_FAVORITE] = KEY_X;
    CHECK(pipboy_settings_save_file(&s, path));
    CHECK(pipboy_settings_load_file(&loaded, path));
    CHECK(loaded.theme == PIPBOY_THEME_AMBER);
    CHECK(loaded.scanlines == false);
    CHECK(loaded.flicker == true);
    CHECK(loaded.debug_hud == true);
    CHECK(loaded.master_volume == 33);
    CHECK(loaded.music_volume == 44);
    CHECK(loaded.effects_volume == 55);
    CHECK(loaded.sensitivity > 1.24f && loaded.sensitivity < 1.26f);
    CHECK(loaded.invert_y == true);
    CHECK(loaded.default_tab == PIPBOY_TAB_MAP);
    CHECK(loaded.map_zoom == 7);
    CHECK(loaded.bindings[PIPBOY_ACTION_FILTER] == KEY_Y);
    CHECK(loaded.bindings[PIPBOY_ACTION_FAVORITE] == KEY_X);
    remove(path);
}

static void test_settings_malformed(void)
{
    PipBoySettings s;
    const char* path = "pipboy_bad.cfg";
    FILE* f = fopen(path, "wb");
    CHECK(f != NULL);
    if (f)
    {
        fprintf(f, "NOT A PIPBOY FILE\n");
        fclose(f);
    }
    CHECK(!pipboy_settings_load_file(&s, path));
    CHECK(s.theme == PIPBOY_THEME_GREEN);
    CHECK(s.master_volume == 80);
    remove(path);

    f = fopen(path, "wb");
    CHECK(f != NULL);
    if (f)
    {
        fprintf(f, "PIPBOY 999\n");
        fprintf(f, "theme=2\n");
        fclose(f);
    }
    CHECK(!pipboy_settings_load_file(&s, path));
    CHECK(s.theme == PIPBOY_THEME_GREEN);
    remove(path);

    f = fopen(path, "wb");
    CHECK(f != NULL);
    if (f)
    {
        fprintf(f, "PIPBOY 1\n");
        fprintf(f, "theme=99\n");
        fprintf(f, "master=999\n");
        fprintf(f, "sensitivity=-5\n");
        fprintf(f, "bind_select=0\n");
        fprintf(f, "bind_back=0\n");
        fclose(f);
    }
    CHECK(pipboy_settings_load_file(&s, path));
    CHECK(s.theme == PIPBOY_THEME_COUNT - 1);
    CHECK(s.master_volume == 100);
    CHECK(s.sensitivity >= 0.25f);
    /* Duplicate/zero bindings are repaired to the defaults. */
    CHECK(s.bindings[PIPBOY_ACTION_SELECT] == KEY_A);
    CHECK(s.bindings[PIPBOY_ACTION_BACK] == KEY_B);
    remove(path);
}

static void test_notifications(void)
{
    pipboy_notify_reset();
    CHECK(pipboy_notify_count() == 0);
    pipboy_notify_push("FIRST", 0xFFFFFFFF, 5, 10);
    pipboy_notify_push("SECOND", 0xFFFFFFFF, 20, 10);
    CHECK(pipboy_notify_count() == 2);
    CHECK(strcmp(pipboy_notify_at(0)->text, "SECOND") == 0);
    CHECK(strcmp(pipboy_notify_at(1)->text, "FIRST") == 0);
    pipboy_notify_update(12);
    CHECK(pipboy_notify_count() == 2);
    pipboy_notify_update(16);
    CHECK(pipboy_notify_count() == 1);
    CHECK(strcmp(pipboy_notify_at(0)->text, "SECOND") == 0);
    pipboy_notify_update(31);
    CHECK(pipboy_notify_count() == 0);
    CHECK(pipboy_notify_at(0) == NULL);
    for (int i = 0; i < PIPBOY_NOTIFY_MAX + 4; ++i)
        pipboy_notify_push("X", 0xFFFFFFFF, 100, 0);
    CHECK(pipboy_notify_count() == PIPBOY_NOTIFY_MAX);
}

static void test_inventory_view(void)
{
    const PipBoyInventoryOps* ops = pipboy_inventory_placeholder();
    PipBoyItem view[PIPBOY_ITEM_VIEW_MAX];
    int n;
    CHECK(ops != NULL);
    CHECK(ops->placeholder);
    n = pipboy_inventory_build_view(ops, PIPBOY_CAT_WEAPONS, PIPBOY_FILTER_ALL,
                                    PIPBOY_SORT_NAME, view, PIPBOY_ITEM_VIEW_MAX);
    CHECK(n == 3);
    CHECK(strcmp(view[0].name, "10MM PISTOL") == 0);
    CHECK(strcmp(view[1].name, "COMBAT KNIFE") == 0);
    CHECK(strcmp(view[2].name, "VARMINT RIFLE") == 0);
    n = pipboy_inventory_build_view(ops, PIPBOY_CAT_WEAPONS,
                                    PIPBOY_FILTER_FAVORITES, PIPBOY_SORT_NAME,
                                    view, PIPBOY_ITEM_VIEW_MAX);
    CHECK(n == 1);
    CHECK(view[0].id == 1);
    n = pipboy_inventory_build_view(ops, PIPBOY_CAT_WEAPONS, PIPBOY_FILTER_ALL,
                                    PIPBOY_SORT_VALUE, view, PIPBOY_ITEM_VIEW_MAX);
    CHECK(n == 3);
    CHECK(view[0].value >= view[1].value);
    CHECK(view[1].value >= view[2].value);
    n = pipboy_inventory_build_view(ops, PIPBOY_CAT_FAVORITES, PIPBOY_FILTER_ALL,
                                    PIPBOY_SORT_NAME, view, PIPBOY_ITEM_VIEW_MAX);
    CHECK(n == 2); /* 10MM PISTOL + STIMPAK */
    CHECK(strcmp(pipboy_inventory_category_name(PIPBOY_CAT_AID), "AID") == 0);
}

static void test_map_coords(void)
{
    PipBoyMapView v;
    float sx, sy, wx, wy;
    pipboy_map_reset(&v);
    pipboy_map_center_on(&v, 1000.0f, 2000.0f);
    v.scale = 0.04f;
    pipboy_map_world_to_screen(&v, 1000.0f, 2000.0f, &sx, &sy);
    CHECK(sx > 159.0f && sx < 161.0f);
    CHECK(sy > 117.0f && sy < 119.0f);
    pipboy_map_screen_to_world(&v, sx, sy, &wx, &wy);
    CHECK(wx > 999.0f && wx < 1001.0f);
    CHECK(wy > 1999.0f && wy < 2001.0f);
    pipboy_map_pan(&v, 10.0f, 0.0f);
    CHECK(!v.follow);
    CHECK(v.center_x < 1000.0f);
    pipboy_map_zoom(&v, 1);
    CHECK(v.scale > 0.04f);
    for (int i = 0; i < 100; ++i)
        pipboy_map_zoom(&v, 1);
    CHECK(v.scale <= PIPBOY_MAP_MAX_SCALE + 0.0001f);
    for (int i = 0; i < 200; ++i)
        pipboy_map_zoom(&v, -1);
    CHECK(v.scale >= PIPBOY_MAP_MIN_SCALE - 0.0001f);
}

static void test_snapshot_update(void)
{
    GameState* gs;
    PipBoySnapshot snap;
    game_state_init();
    gs = game_state();
    CHECK(gs != NULL);
    game_state_set_location("TEST CELL", 100.0f, 200.0f, 0.0f, 0.5f, 3, 4);
    game_state_add_marker(7, 100.0f, 200.0f, 1, "DOOR");
    game_state_build_snapshot(&snap);
    CHECK(snap.level == 1);
    CHECK(snap.hp == 100);
    CHECK(snap.max_hp == 100);
    CHECK(snap.ap == 50);
    CHECK(snap.ammo_current == 24);
    CHECK(snap.cell_gx == 3);
    CHECK(snap.cell_gy == 4);
    CHECK(snap.pos[0] > 99.0f && snap.pos[0] < 101.0f);
    CHECK(strcmp(snap.location, "TEST CELL") == 0);
    CHECK(snap.marker_count == 1);
    CHECK(snap.markers[0].id == 7);
    CHECK(strcmp(snap.markers[0].label, "DOOR") == 0);
    CHECK(snap.effect_count > 0);
    CHECK(snap.placeholder);
    game_state_tick(60.0f); /* one game minute */
    game_state_build_snapshot(&snap);
    CHECK(snap.game_hours > 8.0f);
}

static void test_framebuffer(void)
{
    static u8 fb[240 * 320 * 3];
    size_t i;
    memset(fb, 0, sizeof fb);
    pipboy_draw_begin(fb);

    /* BGR8: bytes are B,G,R; logical (0,0) is at column 239 of row 0. */
    pipboy_draw_clear(0xFF0000FFu); /* red */
    CHECK(fb[239 * 3 + 0] == 0);
    CHECK(fb[239 * 3 + 1] == 0);
    CHECK(fb[239 * 3 + 2] == 255);
    i = (size_t)(319 * 240 + 0) * 3;
    CHECK(fb[i + 0] == 0 && fb[i + 1] == 0 && fb[i + 2] == 255);

    pipboy_draw_rect(0, 0, 1, 1, 0x00FF00FFu); /* green */
    CHECK(fb[239 * 3 + 0] == 0);
    CHECK(fb[239 * 3 + 1] == 255);
    CHECK(fb[239 * 3 + 2] == 0);

    pipboy_draw_rect(319, 239, 1, 1, 0x0000FFFFu); /* blue */
    i = (size_t)(319 * 240 + 0) * 3;
    CHECK(fb[i + 0] == 255 && fb[i + 1] == 0 && fb[i + 2] == 0);

    /* A rect at (10,20): its top-left logical pixel maps to column 219. */
    pipboy_draw_clear(0x000000FFu);
    pipboy_draw_rect(10, 20, 2, 2, 0xFFFFFF80u); /* 50% white */
    i = (size_t)(10 * 240 + (239 - 20)) * 3;
    CHECK(fb[i + 0] > 120 && fb[i + 0] < 136);
    CHECK(fb[i + 1] > 120 && fb[i + 1] < 136);
    CHECK(fb[i + 2] > 120 && fb[i + 2] < 136);
    /* The pixel one logical row below is column 218. */
    i = (size_t)(10 * 240 + (239 - 21)) * 3;
    CHECK(fb[i + 0] > 120 && fb[i + 0] < 136);

    /* Clipping: a rect that starts off-screen must not write out of bounds. */
    pipboy_draw_clear(0x000000FFu);
    pipboy_draw_rect(-10, -10, 5, 5, 0xFFFFFFFFu);
    pipboy_draw_rect(318, 238, 10, 10, 0xFFFFFFFFu);
    CHECK(fb[239 * 3 + 0] == 0); /* (0,0) untouched */
    i = (size_t)(319 * 240 + 0) * 3;
    CHECK(fb[i + 0] == 255); /* (319,239) touched */

    pipboy_draw_end();
}

int main(void)
{
    test_hit_testing();
    test_focus_move();
    test_scroll();
    test_tab_switching();
    test_modal_push_pop();
    test_pause_stack();
    test_settings_roundtrip();
    test_settings_malformed();
    test_notifications();
    test_inventory_view();
    test_map_coords();
    test_snapshot_update();
    test_framebuffer();
    printf("%d checks, %d failed\n", s_checks, s_failures);
    return s_failures ? 1 : 0;
}
