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

#include <3ds.h>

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

static void draw_status_strip(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    float hp_f = s_snap.max_hp ? (float)s_snap.hp / (float)s_snap.max_hp : 0.0f;
    float ap_f = s_snap.max_ap ? (float)s_snap.ap / (float)s_snap.max_ap : 0.0f;
    u32 hp_color = hp_f <= 0.25f ? th->critical
                 : hp_f <= 0.5f ? th->warning : th->primary;
    int h, m;
    float hours = s_snap.game_hours;

    pipboy_draw_rect(0, 0, PIPBOY_SCREEN_W, PIPBOY_STATUS_H, th->panel);
    pipboy_draw_hline(0, PIPBOY_STATUS_H - 1, PIPBOY_SCREEN_W, th->border);

    pipboy_text_drawf(4, 3, PIPBOY_TEXT_SCALE, th->primary_bright, "LVL %d",
                      s_snap.level);
    pipboy_icon_draw(PIPBOY_ICON_HEALTH, 56, 2, 10, hp_color, th->panel);
    {
        char hpbuf[24];
        snprintf(hpbuf, sizeof hpbuf, "HP %d/%d", s_snap.hp, s_snap.max_hp);
        pipboy_text_draw_right(hpbuf, 150, 3, PIPBOY_TEXT_SCALE, hp_color);
    }
    {
        char apbuf[24];
        snprintf(apbuf, sizeof apbuf, "AP %d/%d", s_snap.ap, s_snap.max_ap);
        pipboy_text_draw_right(apbuf, 226, 3, PIPBOY_TEXT_SCALE, th->primary);
    }

    if (hours < 0.0f) hours = 0.0f;
    h = (int)hours % 24;
    m = (int)((hours - (float)(int)hours) * 60.0f);
    if (m < 0) m = 0;
    if (m > 59) m = 59;
    pipboy_text_drawf(232, 3, PIPBOY_TEXT_SCALE, th->text_dim, "%02d:%02d", h, m);
    if (s_snap.placeholder)
        pipboy_text_draw("SIM", 274, 3, PIPBOY_TEXT_SCALE, th->warning);
    pipboy_icon_draw(PIPBOY_ICON_GEAR, PIPBOY_SCREEN_W - 20, 2, 16, th->primary, th->panel);

    pipboy_draw_segbar(4, 16, 146, 3, 20, hp_f, hp_color, th->disabled);
    pipboy_draw_segbar(154, 16, 138, 3, 20, ap_f, th->primary, th->disabled);
}

static void draw_tab_strip(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    int i;
    pipboy_draw_rect(0, (float)PIPBOY_TAB_Y, PIPBOY_SCREEN_W, PIPBOY_TAB_H, th->panel);
    pipboy_draw_hline(0, (float)PIPBOY_TAB_Y, PIPBOY_SCREEN_W, th->border);
    for (i = 0; i < PIPBOY_TAB_COUNT; ++i)
    {
        PipBoyRect r = pipboy_tab_rect(i);
        bool selected = i == (int)pipboy_state_tab();
        pipboy_draw_rect((float)r.x + 1.0f, (float)r.y + 3.0f,
                         (float)r.w - 2.0f, (float)r.h - 6.0f,
                         selected ? th->primary : th->panel);
        pipboy_draw_frame((float)r.x + 1.0f, (float)r.y + 3.0f,
                          (float)r.w - 2.0f, (float)r.h - 6.0f,
                          selected ? th->primary_bright : th->secondary);
        pipboy_text_draw_center(s_tab_names[i],
                                (float)r.x + (float)r.w * 0.5f,
                                (float)r.y + 8.0f, PIPBOY_TEXT_SCALE,
                                selected ? th->background : th->primary);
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
    PipBoyRect open = items_open_rect();
    int weapons = ops->count ? ops->count(PIPBOY_CAT_WEAPONS) : 0;
    int armor = ops->count ? ops->count(PIPBOY_CAT_APPAREL) : 0;
    int aid = ops->count ? ops->count(PIPBOY_CAT_AID) : 0;
    int ammo = ops->count ? ops->count(PIPBOY_CAT_AMMO) : 0;

    pipboy_draw_rect(6, 26, 308, 168, th->panel);
    pipboy_draw_frame(6, 26, 308, 168, th->border);
    pipboy_draw_corners(6, 26, 308, 168, th->primary, 10.0f);
    pipboy_text_draw("ITEMS", 10, 30, PIPBOY_TEXT_SCALE, th->primary_bright);
    if (ops->placeholder)
        pipboy_text_draw("DEMO", 250, 30, PIPBOY_TEXT_SCALE, th->warning);

    pipboy_text_draw("EQUIPPED", 10, 50, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_text_draw_clip(weapon ? weapon->name : "UNARMED", 10, 62,
                          PIPBOY_TEXT_SCALE, th->primary, 180.0f);
    pipboy_text_drawf(10, 76, PIPBOY_TEXT_SCALE, th->text_dim, "AMMO %d/%d",
                      s_snap.ammo_current, s_snap.ammo_reserve);
    pipboy_text_draw_clip(apparel ? apparel->name : "NO APPAREL", 10, 90,
                          PIPBOY_TEXT_SCALE, th->primary, 180.0f);

    pipboy_draw_hline(10, 108, 300, th->secondary);
    pipboy_text_draw("CARRY", 10, 114, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_text_drawf(10, 128, PIPBOY_TEXT_SCALE, th->primary,
                      "WEAPONS %d   APPAREL %d", weapons, armor);
    pipboy_text_drawf(10, 142, PIPBOY_TEXT_SCALE, th->primary,
                      "AID %d   AMMO %d   CAPS %d", aid, ammo, s_snap.caps);

    pipboy_draw_rect((float)open.x, (float)open.y, (float)open.w, (float)open.h,
                     th->selection_bg);
    pipboy_draw_frame2((float)open.x, (float)open.y, (float)open.w, (float)open.h,
                       th->primary);
    pipboy_text_draw_center("OPEN INVENTORY", (float)open.x + (float)open.w * 0.5f,
                            (float)open.y + 9.0f, PIPBOY_TEXT_SCALE,
                            th->primary_bright);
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
    pipboy_draw_rect(0, (float)PIPBOY_HINT_Y, PIPBOY_SCREEN_W, PIPBOY_HINT_H, th->panel);
    pipboy_draw_hline(0, (float)PIPBOY_HINT_Y, PIPBOY_SCREEN_W, th->border);
    if (mode == PIPBOY_MODE_INVENTORY)
        hint = "A USE   X FILTER   Y FAV   B BACK";
    else if (mode == PIPBOY_MODE_SETTINGS)
        hint = "A CHANGE   B BACK   L/R ADJUST";
    else
        hint = "L/R TABS   START SETTINGS   TOUCH";
    pipboy_text_draw(hint, 6, (float)PIPBOY_HINT_Y + 4, PIPBOY_TEXT_SCALE,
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

void pipboy_draw(void)
{
    const PipBoyTheme* th;
    PipBoyMode mode;
    unsigned long long t0, freq;

    if (!s_initialized || !s_bottom_fb)
        return;
    s_bottom_fb = gfxGetFramebuffer(GFX_BOTTOM, GFX_LEFT, NULL, NULL);
    if (!s_bottom_fb)
        return;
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
    gfxFlushBuffers();
    gfxScreenSwapBuffers(GFX_BOTTOM, false);

    s_metrics.text_glyphs = pipboy_draw_glyph_count();
    s_metrics.draw_rects = pipboy_draw_rect_count();
    s_metrics.draw_us = freq ? (u32)((os_ticks() - t0) * 1000000ULL / freq) : 0;
}
