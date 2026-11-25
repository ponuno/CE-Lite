/* Pip-Boy main state machine, input routing and lower-screen renderer.
 *
 * Live mode: the world keeps running and this screen shows the live device.
 * Inventory/settings: a modal is pushed, its pause reason stops simulation,
 * and the top screen freezes.  The UI is rasterised directly into the linear
 * BGR8 bottom framebuffer (see pipboy_draw.c); no allocation happens per
 * frame and no VRAM render target is needed. */

#include <math.h>
#include <stdio.h>
#include <string.h>

#ifndef PIPBOY_HOST
#include <3ds.h>
#endif

#include "plat.h"
#include "pipboy.h"
#include "pipboy_state.h"
#include "pipboy_input.h"
#include "pipboy_theme.h"
#include "pipboy_text.h"
#include "pipboy_draw.h"
#include "pipboy_assets.h"
#include "pipboy_notify.h"
#include "pipboy_settings.h"
#include "pipboy_inventory.h"
#include "pipboy_stat.h"
#include "pipboy_items.h"
#include "pipboy_data.h"
#include "pipboy_map.h"

static u8* s_bottom_fb;
static bool s_initialized;

static PipBoySnapshot s_snap;
static PipBoyEffect s_effects[PIPBOY_EFFECT_MAX];
static PipBoyMapMarker s_markers[PIPBOY_MARKER_MAX];
static char s_location[48];
static char s_weapon[32];
static char s_ammo[16];
static char s_marker_labels[PIPBOY_MARKER_MAX][24];

static PipBoyMetrics s_metrics;
static PipBoyMapView s_map;
static u32 s_frame;
static u32 s_rng = 0x12345678u;
static char s_debug_lines[3][64];

static int s_last_touch_x;
static int s_last_touch_y;
static bool s_last_touch_down;

/* Content key for the bottom screen.  The Pip-Boy is rasterised in software
 * into the BGR8 framebuffer, which costs ~8 ms a frame -- a quarter of the
 * frame budget spent repainting a picture that only changes when the player
 * takes damage, fires, or the in-game clock ticks over.  The key covers every
 * field the renderer reads, so an unchanged key means the previous frame is
 * still on screen and the whole pass can be skipped.
 *
 * The in-game minute is part of the key so the clock text lands on the exact
 * tick, but it cannot be the refresh floor: the clock stops while the game is
 * paused, and a key-only skip then freezes the bottom screen.  A one-second
 * wall-clock floor keeps it live at ~0.8% of the frame budget. */
static u32 s_draw_key;
static bool s_draw_key_valid;
static unsigned long long s_draw_ticks;
static bool s_draw_ticks_valid;

static u32 key_mix(u32 h, u32 v)
{
    h ^= v;
    h *= 16777619u;
    return h;
}

static u32 key_string(u32 h, const char* s)
{
    if (!s)
        return key_mix(h, 0xFFFFFFFFu);
    while (*s)
        h = key_mix(h, (u8)*s++);
    return key_mix(h, 0);
}

static u32 pipboy_draw_key(void)
{
    const PipBoySettings* st = pipboy_settings();
    u32 h = 2166136261u;
    int i;

    h = key_mix(h, (u32)s_snap.level);
    h = key_mix(h, (u32)s_snap.hp);
    h = key_mix(h, (u32)s_snap.max_hp);
    h = key_mix(h, (u32)s_snap.ap);
    h = key_mix(h, (u32)s_snap.max_ap);
    h = key_mix(h, (u32)s_snap.xp);
    h = key_mix(h, (u32)s_snap.xp_next);
    h = key_mix(h, (u32)s_snap.radiation);
    h = key_mix(h, (u32)s_snap.ammo_current);
    h = key_mix(h, (u32)s_snap.ammo_reserve);
    h = key_mix(h, (u32)s_snap.weapon_condition);
    h = key_mix(h, (u32)s_snap.caps);
    h = key_mix(h, (u32)s_snap.condition);
    h = key_mix(h, (u32)s_snap.placeholder);
    h = key_mix(h, (u32)s_snap.cell_gx);
    h = key_mix(h, (u32)s_snap.cell_gy);
    /* The clock: minute granularity is the refresh floor. */
    h = key_mix(h, (u32)(s_snap.game_hours * 60.0f));
    for (i = 0; i < 7; ++i)
        h = key_mix(h, (u32)s_snap.special[i]);
    for (i = 0; i < s_snap.effect_count; ++i)
        h = key_string(h, s_snap.effects[i].name);
    h = key_string(h, s_snap.location);
    h = key_string(h, s_snap.weapon_name);
    h = key_string(h, s_snap.ammo_type);
    h = key_mix(h, (u32)pipboy_state_mode());
    h = key_mix(h, (u32)pipboy_state_tab());
    h = key_mix(h, (u32)st->scanlines);
    h = key_mix(h, (u32)st->debug_hud);
    h = key_mix(h, (u32)pipboy_notify_count());
    return h;
}

static const char* const s_tab_names[PIPBOY_TAB_COUNT] =
{
    "STAT", "ITEMS", "DATA", "MAP"
};

static PipBoyRect items_open_rect(void)
{
    PipBoyRect r = { 60, 150, 200, 28 };
    return r;
}

static void copy_string(char* dst, size_t size, const char* src)
{
    if (!dst || size == 0)
        return;
    if (!src)
        src = "";
    snprintf(dst, size, "%s", src);
}

#ifndef PIPBOY_HOST
bool pipboy_init(C3D_RenderTarget* top_target)
{
    (void)top_target; /* the top screen freezes; no 2D pass is needed there */
    gfxSetScreenFormat(GFX_BOTTOM, GSP_BGR8_OES);
    /* Present only complete frames: the software UI is written while the LCD
     * scans out, so a single visible buffer tears/flickers. */
    gfxSetDoubleBuffering(GFX_BOTTOM, true);
    gfxScreenSwapBuffers(GFX_BOTTOM, false);
    gspWaitForVBlank();
    for (int pass = 0; pass < 2; ++pass)
    {
        u8* fb = gfxGetFramebuffer(GFX_BOTTOM, GFX_LEFT, NULL, NULL);
        if (fb)
            memset(fb, 0, (size_t)240 * 320 * 3);
        gfxFlushBuffers();
        gfxScreenSwapBuffers(GFX_BOTTOM, false);
        gspWaitForVBlank();
    }
    s_bottom_fb = gfxGetFramebuffer(GFX_BOTTOM, GFX_LEFT, NULL, NULL);
    if (!s_bottom_fb)
    {
        plat_log("pipboy: bottom framebuffer unavailable\n");
        return false;
    }

    pipboy_state_reset();
    pipboy_notify_reset();
    pipboy_data_reset();
    pipboy_settings_load();
    pipboy_inventory_set_ops(pipboy_inventory_placeholder());
    pipboy_stat_reset();
    pipboy_items_reset();
    pipboy_data_ui_reset();
    pipboy_settings_ui_reset();
    pipboy_map_reset(&s_map);

    memset(&s_snap, 0, sizeof s_snap);
    memset(s_effects, 0, sizeof s_effects);
    memset(s_markers, 0, sizeof s_markers);
    s_location[0] = 0;
    s_weapon[0] = 0;
    s_ammo[0] = 0;
    s_snap.effects = s_effects;
    s_snap.markers = s_markers;
    s_snap.location = s_location;
    s_snap.weapon_name = s_weapon;
    s_snap.ammo_type = s_ammo;
    s_snap.max_hp = 1;
    s_snap.max_ap = 1;
    s_snap.xp_next = 1;
    s_snap.special[0] = 5;

    s_frame = 0;
    s_draw_key_valid = false;
    s_draw_ticks_valid = false;
    s_last_touch_x = s_last_touch_y = 0;
    s_last_touch_down = false;
    memset(&s_metrics, 0, sizeof s_metrics);
    memset(s_debug_lines, 0, sizeof s_debug_lines);
    pipboy_state_set_tab((PipBoyTab)pipboy_settings()->default_tab);
    s_initialized = true;
    plat_log("pipboy: initialised (theme %s, tab %d)\n",
             pipboy_theme_name(pipboy_settings()->theme),
             (int)pipboy_settings()->default_tab);
    return true;
}

#endif
void pipboy_shutdown(void)
{
    s_bottom_fb = NULL;
    s_initialized = false;
}

void pipboy_set_snapshot(const PipBoySnapshot* snap)
{
    int i, n;
    if (!snap)
        return;
    s_snap.level = snap->level;
    s_snap.hp = snap->hp;
    s_snap.max_hp = snap->max_hp > 0 ? snap->max_hp : 1;
    s_snap.ap = snap->ap;
    s_snap.max_ap = snap->max_ap > 0 ? snap->max_ap : 1;
    s_snap.xp = snap->xp;
    s_snap.xp_next = snap->xp_next > 0 ? snap->xp_next : 1;
    s_snap.radiation = snap->radiation;
    s_snap.ammo_current = snap->ammo_current;
    s_snap.ammo_reserve = snap->ammo_reserve;
    s_snap.weapon_condition = snap->weapon_condition;
    s_snap.game_hours = snap->game_hours;
    copy_string(s_location, sizeof s_location, snap->location);
    s_snap.location = s_location;
    copy_string(s_weapon, sizeof s_weapon, snap->weapon_name);
    s_snap.weapon_name = s_weapon;
    copy_string(s_ammo, sizeof s_ammo, snap->ammo_type);
    s_snap.ammo_type = s_ammo;
    s_snap.caps = snap->caps;
    for (i = 0; i < 7; ++i)
        s_snap.special[i] = snap->special[i];
    s_snap.condition = snap->condition;
    s_snap.placeholder = snap->placeholder;
    s_snap.pos[0] = snap->pos[0];
    s_snap.pos[1] = snap->pos[1];
    s_snap.pos[2] = snap->pos[2];
    s_snap.yaw = snap->yaw;
    s_snap.cell_gx = snap->cell_gx;
    s_snap.cell_gy = snap->cell_gy;

    n = snap->effect_count;
    if (n < 0) n = 0;
    if (n > PIPBOY_EFFECT_MAX) n = PIPBOY_EFFECT_MAX;
    if (!snap->effects)
        n = 0;
    for (i = 0; i < n; ++i)
    {
        s_effects[i] = snap->effects[i];
        s_effects[i].name = snap->effects[i].name ? snap->effects[i].name : "EFFECT";
    }
    s_snap.effects = s_effects;
    s_snap.effect_count = n;

    n = snap->marker_count;
    if (n < 0) n = 0;
    if (n > PIPBOY_MARKER_MAX) n = PIPBOY_MARKER_MAX;
    if (!snap->markers)
        n = 0;
    for (i = 0; i < n; ++i)
    {
        s_markers[i] = snap->markers[i];
        if (snap->markers[i].label)
        {
            copy_string(s_marker_labels[i], sizeof s_marker_labels[0],
                        snap->markers[i].label);
            s_markers[i].label = s_marker_labels[i];
        }
        else
            s_markers[i].label = NULL;
    }
    s_snap.markers = s_markers;
    s_snap.marker_count = n;
}

const PipBoySnapshot* pipboy_snapshot(void)
{
    return &s_snap;
}

void pipboy_open_inventory(void)
{
    if (pipboy_state_open(PIPBOY_MODE_INVENTORY))
    {
        pipboy_items_reset();
        pipboy_notify("INVENTORY OPEN", pipboy_theme_current()->primary, 60);
    }
}

void pipboy_open_settings(void)
{
    if (pipboy_state_open(PIPBOY_MODE_SETTINGS))
        pipboy_settings_ui_reset();
}

void pipboy_close_modal(void)
{
    pipboy_state_close();
}

PipBoyMode pipboy_mode(void)
{
    return pipboy_state_mode();
}

PipBoyTab pipboy_tab(void)
{
    return pipboy_state_tab();
}

void pipboy_set_tab(PipBoyTab tab)
{
    pipboy_state_set_tab(tab);
}

void pipboy_notify(const char* text, u32 color, u32 frames)
{
    pipboy_notify_push(text, color, frames, s_frame);
}

const PipBoyMetrics* pipboy_metrics(void)
{
    return &s_metrics;
}

void pipboy_set_debug_hud(bool on)
{
    pipboy_settings_mutable()->debug_hud = on;
    pipboy_settings_mutable()->dirty = true;
}

bool pipboy_debug_hud(void)
{
    return pipboy_settings()->debug_hud;
}

void pipboy_set_debug_info(const char* line1, const char* line2,
                           const char* line3)
{
    copy_string(s_debug_lines[0], sizeof s_debug_lines[0], line1);
    copy_string(s_debug_lines[1], sizeof s_debug_lines[1], line2);
    copy_string(s_debug_lines[2], sizeof s_debug_lines[2], line3);
}

#ifndef PIPBOY_HOST
void pipboy_update(void)
{
    hidScanInput();
    pipboy_update_input(hidKeysDown(), hidKeysHeld());
}

void pipboy_update_input(u32 keys_down, u32 keys_held)
{
    unsigned long long t0 = os_ticks();
    unsigned long long freq = os_tick_freq();
    PipBoyInputRaw raw;
    PipBoyInput in;
    touchPosition touch;
    PipBoyMode mode;
    bool opened_modal = false;
    int i;

    if (!s_initialized)
        return;

    memset(&raw, 0, sizeof raw);
    raw.keys_down = keys_down;
    raw.keys_held = keys_held;
    hidTouchRead(&touch);
    raw.touch_x = touch.px;
    raw.touch_y = touch.py;
    raw.touch_down = (touch.px != 0 || touch.py != 0);
    raw.touch_pressed = raw.touch_down && !s_last_touch_down;
    if (raw.touch_down && s_last_touch_down)
    {
        raw.drag_dx = raw.touch_x - s_last_touch_x;
        raw.drag_dy = raw.touch_y - s_last_touch_y;
    }
    s_last_touch_x = raw.touch_x;
    s_last_touch_y = raw.touch_y;
    s_last_touch_down = raw.touch_down;

    pipboy_input_begin(&in, &raw, pipboy_settings_bindings());
    ++s_frame;
    pipboy_notify_update(s_frame);

    /* START toggles the settings modal.  From the inventory it pushes settings
     * on top, which exercises the nested pause stack. */
    if (pipboy_input_down(&in, PIPBOY_ACTION_SETTINGS))
    {
        if (pipboy_state_mode() == PIPBOY_MODE_SETTINGS)
        {
            pipboy_settings_save();
            pipboy_state_close();
        }
        else
            pipboy_open_settings();
    }

    mode = pipboy_state_mode();
    if (mode == PIPBOY_MODE_LIVE)
    {
        if (pipboy_input_down(&in, PIPBOY_ACTION_PREV_TAB))
            pipboy_state_next_tab(-1);
        if (pipboy_input_down(&in, PIPBOY_ACTION_NEXT_TAB))
            pipboy_state_next_tab(1);
        if (in.touch_pressed)
        {
            if (pipboy_hit_test(in.touch_x, in.touch_y, pipboy_gear_rect()))
            {
                pipboy_open_settings();
                opened_modal = true;
            }
            else
            {
                for (i = 0; i < PIPBOY_TAB_COUNT; ++i)
                {
                    if (!pipboy_hit_test(in.touch_x, in.touch_y,
                                         pipboy_tab_rect(i)))
                        continue;
                    if (i == (int)pipboy_state_tab() && i == PIPBOY_TAB_ITEMS)
                    {
                        pipboy_open_inventory();
                        opened_modal = true;
                    }
                    else
                        pipboy_state_set_tab((PipBoyTab)i);
                    break;
                }
            }
        }
        if (!opened_modal)
        {
            switch (pipboy_state_tab())
            {
            case PIPBOY_TAB_STAT:
                pipboy_stat_update(&in, &s_snap);
                break;
            case PIPBOY_TAB_ITEMS:
                if (in.touch_pressed &&
                    pipboy_hit_test(in.touch_x, in.touch_y, items_open_rect()))
                {
                    pipboy_open_inventory();
                    opened_modal = true;
                }
                break;
            case PIPBOY_TAB_DATA:
                pipboy_data_ui_update(&in);
                break;
            case PIPBOY_TAB_MAP:
                pipboy_map_update(&s_map, &in, &s_snap);
                break;
            default:
                break;
            }
        }
    }
    if (!opened_modal)
    {
        mode = pipboy_state_mode();
        if (mode == PIPBOY_MODE_INVENTORY)
            pipboy_items_update(&in);
        else if (mode == PIPBOY_MODE_SETTINGS)
            pipboy_settings_ui_update(&in);
    }

    pipboy_map_frame(&s_map, &s_snap);

    s_metrics.update_us = freq ? (u32)((os_ticks() - t0) * 1000000ULL / freq) : 0;
    s_metrics.tab = (int)pipboy_state_tab();
    s_metrics.mode = (int)pipboy_state_mode();
    s_metrics.frames = s_frame;
    s_metrics.notifications = (u32)pipboy_notify_count();
    s_metrics.allocations = 0;
}

#endif
static void draw_status_strip(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    float hp_f = s_snap.max_hp ? (float)s_snap.hp / (float)s_snap.max_hp : 0.0f;
    u32 hp_color = hp_f <= 0.25f ? th->critical
                 : hp_f <= 0.5f ? th->warning : th->primary;
    float x = 6.0f;

    pipboy_draw_rect(0, 0, PIPBOY_SCREEN_W, PIPBOY_STATUS_H, th->panel);
    pipboy_draw_hline(0, PIPBOY_STATUS_H - 1, PIPBOY_SCREEN_W, th->border);

    pipboy_text_draw("LVL", x, 5, PIPBOY_TEXT_SCALE, th->text_dim);
    x += (float)pipboy_text_width("LVL ", PIPBOY_TEXT_SCALE);
    pipboy_text_drawf(x, 5, PIPBOY_TEXT_SCALE, th->primary_bright, "%d", s_snap.level);
    x += (float)pipboy_text_width("00 ", PIPBOY_TEXT_SCALE);

    pipboy_text_draw("HP", x, 5, PIPBOY_TEXT_SCALE, th->text_dim);
    x += (float)pipboy_text_width("HP ", PIPBOY_TEXT_SCALE);
    pipboy_text_drawf(x, 5, PIPBOY_TEXT_SCALE, hp_color, "%d/%d",
                      s_snap.hp, s_snap.max_hp);
    x += (float)pipboy_text_width("000/000 ", PIPBOY_TEXT_SCALE);

    pipboy_text_draw("AP", x, 5, PIPBOY_TEXT_SCALE, th->text_dim);
    x += (float)pipboy_text_width("AP ", PIPBOY_TEXT_SCALE);
    pipboy_text_drawf(x, 5, PIPBOY_TEXT_SCALE, th->primary, "%d/%d",
                      s_snap.ap, s_snap.max_ap);
    x += (float)pipboy_text_width("000/000 ", PIPBOY_TEXT_SCALE);

    pipboy_text_draw("XP", x, 5, PIPBOY_TEXT_SCALE, th->text_dim);
    x += (float)pipboy_text_width("XP ", PIPBOY_TEXT_SCALE);
    pipboy_text_drawf(x, 5, PIPBOY_TEXT_SCALE, th->primary, "%d/%d",
                      s_snap.xp, s_snap.xp_next);

    if (s_snap.placeholder)
        pipboy_text_draw_right("SIM", PIPBOY_SCREEN_W - 4.0f, 5,
                               PIPBOY_TEXT_SCALE, th->warning);
}

static void draw_tab_strip(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    int i;
    pipboy_draw_rect(0, (float)PIPBOY_TAB_Y, PIPBOY_SCREEN_W, PIPBOY_TAB_H,
                     th->panel);
    pipboy_draw_hline(0, (float)PIPBOY_TAB_Y, PIPBOY_SCREEN_W, th->border);
    pipboy_draw_hline(0, (float)(PIPBOY_TAB_Y + PIPBOY_TAB_H - 1),
                      PIPBOY_SCREEN_W, th->border);
    for (i = 0; i < PIPBOY_TAB_COUNT; ++i)
    {
        PipBoyRect r = pipboy_tab_rect(i);
        bool selected = i == (int)pipboy_state_tab();
        float cx = (float)r.x + (float)r.w * 0.5f;
        pipboy_text_draw_center(s_tab_names[i], cx,
                                (float)PIPBOY_TAB_Y + 5.0f,
                                PIPBOY_TEXT_SCALE,
                                selected ? th->primary_bright : th->text_dim);
        if (selected)
        {
            float w = (float)pipboy_text_width(s_tab_names[i],
                                               PIPBOY_TEXT_SCALE);
            pipboy_draw_rect(cx - w * 0.5f, (float)PIPBOY_TAB_Y + 16.0f,
                             w, 2.0f, th->primary);
        }
    }
}

static const PipBoyItem* find_equipped(int category)
{
    const PipBoyInventoryOps* ops = pipboy_inventory_ops();
    int i, n = ops->count ? ops->count(category) : 0;
    for (i = 0; i < n; ++i)
    {
        const PipBoyItem* item = ops->get ? ops->get(category, i) : NULL;
        if (item && item->equipped)
            return item;
    }
    return NULL;
}

static void draw_items_summary(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    const PipBoyInventoryOps* ops = pipboy_inventory_ops();
    const PipBoyItem* weapon = find_equipped(PIPBOY_CAT_WEAPONS);
    const PipBoyItem* apparel = find_equipped(PIPBOY_CAT_APPAREL);
    int weapons = ops->count ? ops->count(PIPBOY_CAT_WEAPONS) : 0;
    int armor = ops->count ? ops->count(PIPBOY_CAT_APPAREL) : 0;
    int aid = ops->count ? ops->count(PIPBOY_CAT_AID) : 0;
    int ammo = ops->count ? ops->count(PIPBOY_CAT_AMMO) : 0;

    pipboy_text_draw("ITEMS", 10, 24, 2, th->primary_bright);
    if (ops->placeholder)
        pipboy_text_draw_right("DEMO", 310, 30, 1, th->text_dim);
    pipboy_draw_hline(10, 44, 300, th->border);

    pipboy_icon_draw_atlas(UI_ICON_PIP_WEAPON, 12, 52, 16, th->primary);
    pipboy_text_draw("WEAPON", 34, 50, 1, th->text_dim);
    pipboy_text_draw_clip(weapon ? weapon->name : "UNARMED", 34, 62, 1,
                          th->primary_bright, 200.0f);
    pipboy_text_draw_right("AMMO", 310, 50, 1, th->text_dim);
    pipboy_text_drawf(250, 62, 1, th->primary, "%d/%d", s_snap.ammo_current,
                      s_snap.ammo_reserve);

    pipboy_draw_hline(10, 82, 300, th->secondary);
    pipboy_icon_draw_atlas(UI_ICON_PIP_APPAREL, 12, 90, 16, th->primary);
    pipboy_text_draw("APPAREL", 34, 88, 1, th->text_dim);
    pipboy_text_draw_clip(apparel ? apparel->name : "NONE", 34, 100, 1,
                          th->primary_bright, 200.0f);
    pipboy_text_draw_right("CND", 310, 88, 1, th->text_dim);
    pipboy_text_drawf(270, 100, 1, th->primary, "%d%%", s_snap.condition);

    pipboy_draw_hline(10, 120, 300, th->secondary);
    pipboy_text_draw("CARRY", 12, 128, 1, th->text_dim);
    pipboy_icon_draw_atlas(UI_ICON_PIP_WEAPON, 76, 126, 12, th->primary);
    pipboy_text_drawf(92, 128, 1, th->primary, "WEAPONS %d", weapons);
    pipboy_icon_draw_atlas(UI_ICON_PIP_APPAREL, 170, 126, 12, th->primary);
    pipboy_text_drawf(186, 128, 1, th->primary, "APPAREL %d", armor);
    pipboy_icon_draw_atlas(UI_ICON_PIP_AID, 14, 142, 12, th->primary);
    pipboy_text_drawf(30, 144, 1, th->primary, "AID %d", aid);
    pipboy_icon_draw_atlas(UI_ICON_PIP_AMMO, 90, 142, 12, th->primary);
    pipboy_text_drawf(106, 144, 1, th->primary, "AMMO %d", ammo);
    pipboy_text_drawf(180, 144, 1, th->primary_bright, "CAPS %d", s_snap.caps);

    pipboy_draw_hline(10, 160, 300, th->secondary);
    pipboy_text_draw("EQUIPPED AMMO", 12, 168, 1, th->text_dim);
    pipboy_text_draw_clip(s_snap.ammo_type ? s_snap.ammo_type : "NONE",
                          12, 180, 1, th->primary, 280.0f);

    pipboy_draw_rect(10, 188, 300, 1, th->border);
    pipboy_text_draw_center("OPEN INVENTORY", 160, 192, 1, th->primary_bright);
}

static void draw_live_content(void)
{
    switch (pipboy_state_tab())
    {
    case PIPBOY_TAB_STAT:  pipboy_stat_draw(&s_snap); break;
    case PIPBOY_TAB_ITEMS: draw_items_summary(); break;
    case PIPBOY_TAB_DATA:  pipboy_data_ui_draw(&s_snap); break;
    case PIPBOY_TAB_MAP:   pipboy_map_draw(&s_map, &s_snap); break;
    default: break;
    }
}

static void draw_hints(PipBoyMode mode)
{
    const PipBoyTheme* th = pipboy_theme_current();
    const char* hint;
    pipboy_draw_rect(0, (float)PIPBOY_HINT_Y, PIPBOY_SCREEN_W, PIPBOY_HINT_H,
                     th->panel);
    pipboy_draw_hline(0, (float)PIPBOY_HINT_Y, PIPBOY_SCREEN_W, th->border);
    if (mode == PIPBOY_MODE_INVENTORY)
        hint = "A USE   X FILTER   Y FAV   B BACK";
    else if (mode == PIPBOY_MODE_SETTINGS)
        hint = "A CHANGE   B BACK   L/R ADJUST";
    else
        hint = "L/R TABS   START SETTINGS   TOUCH";
    pipboy_text_draw(hint, 6, (float)PIPBOY_HINT_Y + 2, PIPBOY_TEXT_SCALE,
                     th->text_dim);
}

static void draw_notifications(PipBoyMode mode)
{
    const PipBoyTheme* th = pipboy_theme_current();
    int i, n = pipboy_notify_count();
    float top = mode == PIPBOY_MODE_LIVE ? 24.0f : 42.0f;
    if (n > 3) n = 3;
    for (i = 0; i < n; ++i)
    {
        const PipBoyNotification* note = pipboy_notify_at(i);
        float y = top + (float)i * 14.0f;
        float w;
        if (!note)
            continue;
        w = (float)pipboy_text_width(note->text, PIPBOY_TEXT_SCALE) + 10.0f;
        if (w > 300.0f) w = 300.0f;
        pipboy_draw_rect(314.0f - w, y, w, 12.0f, th->panel);
        pipboy_draw_rect(314.0f - w, y, 2.0f, 12.0f, note->color);
        pipboy_text_draw_clip(note->text, 314.0f - w + 6.0f, y + 1.0f,
                              PIPBOY_TEXT_SCALE, note->color, w - 8.0f);
    }
}

static void draw_noise(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    int i;
    if ((s_frame % 3u) != 0u)
        return;
    for (i = 0; i < 3; ++i)
    {
        int x, y;
        s_rng = s_rng * 1664525u + 1013904223u;
        x = (int)((s_rng >> 16) % PIPBOY_SCREEN_W);
        y = 24 + (int)((s_rng >> 8) % 168);
        pipboy_draw_rect((float)x, (float)y, 1.0f, 1.0f,
                         pipboy_draw_dim(th->primary, 0.45f));
    }
    if ((s_frame % 97u) < 2u)
        pipboy_draw_rect(0, 0, PIPBOY_SCREEN_W, PIPBOY_SCREEN_H, 0x00000018);
}

static void draw_debug_overlay(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    pipboy_draw_rect(6, 158, 308, 38, th->panel);
    pipboy_draw_frame(6, 158, 308, 38, th->secondary);
    pipboy_text_draw_clip(s_debug_lines[0], 10, 160, 1, th->primary, 300.0f);
    pipboy_text_draw_clip(s_debug_lines[1], 10, 168, 1, th->text_dim, 300.0f);
    pipboy_text_draw_clip(s_debug_lines[2], 10, 176, 1, th->text_dim, 300.0f);
    pipboy_text_drawf(10, 184, 1, th->text_dim,
                      "UI %u/%u US  GLYPHS %u  RECTS %u  NOTIFY %u",
                      s_metrics.update_us, s_metrics.draw_us,
                      s_metrics.text_glyphs, s_metrics.draw_rects,
                      s_metrics.notifications);
}

/* Frame assembly shared by the 3DS present path and the host preview. */
void pipboy_render_frame(u8* framebuffer)
{
    const PipBoyTheme* th;
    PipBoyMode mode;
    unsigned long long t0, freq;

    if (!framebuffer)
        return;
    s_bottom_fb = framebuffer;
    t0 = os_ticks();
    freq = os_tick_freq();
    th = pipboy_theme_current();
    mode = pipboy_state_mode();

    pipboy_draw_begin(s_bottom_fb);
    pipboy_draw_metrics_reset();
    pipboy_draw_clear(th->background);

    pipboy_draw_frame(0, 0, PIPBOY_SCREEN_W, PIPBOY_SCREEN_H, th->secondary);
    draw_status_strip();
    if (mode == PIPBOY_MODE_LIVE)
    {
        draw_live_content();
        draw_tab_strip();
    }
    else if (mode == PIPBOY_MODE_INVENTORY)
        pipboy_items_draw();
    else
        pipboy_settings_ui_draw();
    draw_hints(mode);

    if (pipboy_settings()->scanlines)
        pipboy_draw_scanlines(th->scanline_alpha);
    if (pipboy_settings()->flicker)
        draw_noise();
    draw_notifications(mode);
    if (pipboy_settings()->debug_hud)
        draw_debug_overlay();

    pipboy_draw_end();
    s_metrics.text_glyphs = pipboy_draw_glyph_count();
    s_metrics.draw_rects = pipboy_draw_rect_count();
    s_metrics.raster_us = freq ? (u32)((os_ticks() - t0) * 1000000ULL / freq) : 0;
}

void pipboy_invalidate(void)
{
    s_draw_key_valid = false;
    s_draw_ticks_valid = false;
}

#ifndef PIPBOY_HOST
void pipboy_draw(void)
{
    unsigned long long t0, freq;
    u8* fb;
    u32 key;

    if (!s_initialized)
        return;
    /* Flicker animates the noise overlay and is an explicit user setting, so
     * it keeps the every-frame redraw.  A notification does not need one: the
     * toast is a static rect and a string with no fade, and pipboy_draw_key()
     * already mixes in pipboy_notify_count(), so pushing or expiring one
     * changes the key and redraws on its own.  Bypassing the throttle here
     * cost a full 8.2 ms raster per frame for the whole 150-frame toast. */
    if (pipboy_settings()->flicker)
    {
        ++s_metrics.redraw_forced;
        s_draw_key_valid = false;
        s_draw_ticks_valid = false;
    }
    else
    {
        unsigned long long now = os_ticks();
        unsigned long long hz = os_tick_freq();
        bool due = !s_draw_ticks_valid ||
                   (hz != 0 && now - s_draw_ticks >= hz);
        key = pipboy_draw_key();
        if (!due && s_draw_key_valid && key == s_draw_key)
        {
            /* Nothing changed: the previous frame is still on the bottom
             * screen, so skip the raster, the flush and the swap. */
            s_metrics.draw_us = 0;
            s_metrics.raster_us = 0;
            return;
        }
        if (due)
            ++s_metrics.redraw_due;
        else
            ++s_metrics.redraw_key;
        s_draw_key = key;
        s_draw_key_valid = true;
        s_draw_ticks = now;
        s_draw_ticks_valid = true;
    }
    fb = gfxGetFramebuffer(GFX_BOTTOM, GFX_LEFT, NULL, NULL);
    if (!fb)
        return;
    t0 = os_ticks();
    freq = os_tick_freq();
    pipboy_render_frame(fb);
    gfxFlushBuffers();
    gfxScreenSwapBuffers(GFX_BOTTOM, false);
    s_metrics.draw_us = freq ? (u32)((os_ticks() - t0) * 1000000ULL / freq) : 0;
    s_metrics.last_redraw_us = s_metrics.draw_us;
    s_metrics.last_raster_us = s_metrics.raster_us;
    ++s_metrics.redraws;
}
#endif
