/* Pip-Boy settings: defaults, versioned persistence and the settings screen. */

#include <ctype.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "pipboy_settings.h"
#include "pipboy_theme.h"
#include "pipboy_state.h"

static PipBoySettings s_settings;

static char* trim(char* s)
{
    char* end;
    while (*s && isspace((unsigned char)*s))
        ++s;
    end = s + strlen(s);
    while (end > s && isspace((unsigned char)end[-1]))
        --end;
    *end = 0;
    return s;
}

static int parse_bool(const char* value, int fallback)
{
    if (!value)
        return fallback;
    if (!strcmp(value, "1") || !strcmp(value, "on") || !strcmp(value, "true") ||
        !strcmp(value, "yes"))
        return 1;
    if (!strcmp(value, "0") || !strcmp(value, "off") || !strcmp(value, "false") ||
        !strcmp(value, "no"))
        return 0;
    return fallback;
}

static int clamp_int(int v, int lo, int hi)
{
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static float clamp_float(float v, float lo, float hi)
{
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

void pipboy_settings_defaults(PipBoySettings* s)
{
    int i;
    if (!s)
        return;
    memset(s, 0, sizeof *s);
    s->version = PIPBOY_SETTINGS_VERSION;
    s->theme = PIPBOY_THEME_GREEN;
    s->scanlines = true;
    s->flicker = false;
    s->debug_hud = false;
    s->master_volume = 80;
    s->music_volume = 70;
    s->effects_volume = 80;
    s->sensitivity = 1.0f;
    s->invert_y = false;
    s->default_tab = PIPBOY_TAB_STAT;
    s->map_zoom = 5;
    for (i = 0; i < PIPBOY_ACTION_COUNT; ++i)
        s->bindings[i] = 0;
    s->bindings[PIPBOY_ACTION_SELECT] = KEY_A;
    s->bindings[PIPBOY_ACTION_BACK] = KEY_B;
    s->bindings[PIPBOY_ACTION_FILTER] = KEY_X;
    s->bindings[PIPBOY_ACTION_FAVORITE] = KEY_Y;
    s->bindings[PIPBOY_ACTION_UP] = KEY_DUP;
    s->bindings[PIPBOY_ACTION_DOWN] = KEY_DDOWN;
    s->bindings[PIPBOY_ACTION_LEFT] = KEY_DLEFT;
    s->bindings[PIPBOY_ACTION_RIGHT] = KEY_DRIGHT;
    s->bindings[PIPBOY_ACTION_PREV_TAB] = KEY_L;
    s->bindings[PIPBOY_ACTION_NEXT_TAB] = KEY_R;
    s->bindings[PIPBOY_ACTION_SETTINGS] = KEY_START;
    s->dirty = false;
}

const PipBoySettings* pipboy_settings(void)
{
    return &s_settings;
}

PipBoySettings* pipboy_settings_mutable(void)
{
    return &s_settings;
}

u32* pipboy_settings_bindings(void)
{
    return s_settings.bindings;
}

void pipboy_settings_apply(const PipBoySettings* s)
{
    if (!s)
        return;
    pipboy_theme_set(s->theme);
}

static bool bindings_valid(const u32* bindings)
{
    int i, j;
    for (i = 0; i < PIPBOY_ACTION_COUNT; ++i)
    {
        if (!bindings[i])
            return false;
        for (j = i + 1; j < PIPBOY_ACTION_COUNT; ++j)
            if (bindings[i] == bindings[j])
                return false;
    }
    return true;
}

bool pipboy_settings_load_file(PipBoySettings* s, const char* path)
{
    FILE* f;
    char line[160];
    bool header = false;
    int i;
    if (!s || !path)
        return false;
    pipboy_settings_defaults(s);
    f = fopen(path, "rb");
    if (!f)
        return false;
    if (!fgets(line, sizeof line, f))
    {
        fclose(f);
        return false;
    }
    {
        char* p = trim(line);
        if (strncmp(p, "PIPBOY ", 7) != 0)
        {
            fclose(f);
            return false;
        }
        if (atoi(p + 7) != PIPBOY_SETTINGS_VERSION)
        {
            fclose(f);
            return false;
        }
        header = true;
    }
    while (fgets(line, sizeof line, f))
    {
        char* key;
        char* value;
        char* eq = strchr(line, '=');
        if (!eq)
            continue;
        *eq = 0;
        key = trim(line);
        value = trim(eq + 1);
        if (!strcmp(key, "theme"))
            s->theme = clamp_int(atoi(value), 0, PIPBOY_THEME_COUNT - 1);
        else if (!strcmp(key, "scanlines"))
            s->scanlines = parse_bool(value, s->scanlines) != 0;
        else if (!strcmp(key, "flicker"))
            s->flicker = parse_bool(value, s->flicker) != 0;
        else if (!strcmp(key, "debug"))
            s->debug_hud = parse_bool(value, s->debug_hud) != 0;
        else if (!strcmp(key, "master"))
            s->master_volume = clamp_int(atoi(value), 0, 100);
        else if (!strcmp(key, "music"))
            s->music_volume = clamp_int(atoi(value), 0, 100);
        else if (!strcmp(key, "effects"))
            s->effects_volume = clamp_int(atoi(value), 0, 100);
        else if (!strcmp(key, "sensitivity"))
            s->sensitivity = clamp_float((float)atof(value), 0.25f, 3.0f);
        else if (!strcmp(key, "invert_y"))
            s->invert_y = parse_bool(value, s->invert_y ? 1 : 0) != 0;
        else if (!strcmp(key, "default_tab"))
            s->default_tab = clamp_int(atoi(value), 0, PIPBOY_TAB_COUNT - 1);
        else if (!strcmp(key, "map_zoom"))
            s->map_zoom = clamp_int(atoi(value), 0, 10);
        else if (!strncmp(key, "bind_", 5))
        {
            static const char* const names[PIPBOY_ACTION_COUNT] = {
                "select", "back", "filter", "favorite",
                "up", "down", "left", "right",
                "prev_tab", "next_tab", "settings"
            };
            for (i = 0; i < PIPBOY_ACTION_COUNT; ++i)
            {
                if (!strcmp(key + 5, names[i]))
                {
                    s->bindings[i] = (u32)strtoul(value, NULL, 0);
                    break;
                }
            }
        }
    }
    fclose(f);
    if (!header)
        return false;
    if (!bindings_valid(s->bindings))
    {
        PipBoySettings defaults;
        pipboy_settings_defaults(&defaults);
        memcpy(s->bindings, defaults.bindings, sizeof s->bindings);
    }
    s->dirty = false;
    return true;
}

bool pipboy_settings_save_file(const PipBoySettings* s, const char* path)
{
    FILE* f;
    char tmp[256];
    int i;
    static const char* const names[PIPBOY_ACTION_COUNT] = {
        "select", "back", "filter", "favorite",
        "up", "down", "left", "right",
        "prev_tab", "next_tab", "settings"
    };
    if (!s || !path)
        return false;
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    f = fopen(tmp, "wb");
    if (!f)
        return false;
    fprintf(f, "PIPBOY %d\n", PIPBOY_SETTINGS_VERSION);
    fprintf(f, "theme=%d\n", s->theme);
    fprintf(f, "scanlines=%d\n", s->scanlines ? 1 : 0);
    fprintf(f, "flicker=%d\n", s->flicker ? 1 : 0);
    fprintf(f, "debug=%d\n", s->debug_hud ? 1 : 0);
    fprintf(f, "master=%d\n", s->master_volume);
    fprintf(f, "music=%d\n", s->music_volume);
    fprintf(f, "effects=%d\n", s->effects_volume);
    fprintf(f, "sensitivity=%.2f\n", (double)s->sensitivity);
    fprintf(f, "invert_y=%d\n", s->invert_y ? 1 : 0);
    fprintf(f, "default_tab=%d\n", s->default_tab);
    fprintf(f, "map_zoom=%d\n", s->map_zoom);
    for (i = 0; i < PIPBOY_ACTION_COUNT; ++i)
        fprintf(f, "bind_%s=%u\n", names[i], (unsigned)s->bindings[i]);
    if (fclose(f) != 0)
        return false;
    remove(path);
    if (rename(tmp, path) != 0)
    {
        remove(tmp);
        return false;
    }
    return true;
}

bool pipboy_settings_load(void)
{
    bool ok = pipboy_settings_load_file(&s_settings, PIPBOY_SETTINGS_PATH);
    if (!ok)
        pipboy_settings_defaults(&s_settings);
    pipboy_settings_apply(&s_settings);
    return ok;
}

bool pipboy_settings_save(void)
{
    if (!s_settings.dirty)
        return true;
    if (pipboy_settings_save_file(&s_settings, PIPBOY_SETTINGS_PATH))
    {
        s_settings.dirty = false;
        return true;
    }
    return false;
}

void pipboy_settings_reset(void)
{
    pipboy_settings_defaults(&s_settings);
    pipboy_settings_apply(&s_settings);
    s_settings.dirty = true;
}

const char* pipboy_settings_bind_name(u32 mask)
{
    switch (mask)
    {
    case KEY_A: return "A";
    case KEY_B: return "B";
    case KEY_X: return "X";
    case KEY_Y: return "Y";
    case KEY_DUP: return "UP";
    case KEY_DDOWN: return "DOWN";
    case KEY_DLEFT: return "LEFT";
    case KEY_DRIGHT: return "RIGHT";
    case KEY_L: return "L";
    case KEY_R: return "R";
    case KEY_START: return "START";
    case KEY_SELECT: return "SELECT";
    default: return "?";
    }
}

const char* pipboy_settings_tab_name(int tab)
{
    switch (tab)
    {
    case PIPBOY_TAB_ITEMS: return "ITEMS";
    case PIPBOY_TAB_DATA:  return "DATA";
    case PIPBOY_TAB_MAP:   return "MAP";
    default:               return "STAT";
    }
}

#ifndef PIPBOY_HOST

#include "pipboy.h"
#include "pipboy_draw.h"
#include "pipboy_text.h"
#include "pipboy_assets.h"
#include "pipboy_notify.h"

#define SETTINGS_ROWS 13
#define SETTINGS_VISIBLE 8
#define SETTINGS_ROW_H 20
#define SETTINGS_ROW_Y 42

static const char* const s_row_labels[SETTINGS_ROWS] =
{
    "MASTER VOL", "MUSIC VOL", "EFFECTS VOL", "SENSITIVITY", "INVERT Y",
    "UI THEME", "SCANLINES", "FLICKER", "DEBUG HUD", "DEFAULT TAB",
    "INPUT MAP", "RESTORE DEFAULTS", "RETURN TO GAME"
};

static int s_focus;
static int s_scroll;
static bool s_remap;
static bool s_capture;
static int s_remap_focus;
static int s_remap_scroll;

static const char* const s_action_names[PIPBOY_ACTION_COUNT] =
{
    "SELECT", "BACK", "FILTER", "FAVORITE", "UP", "DOWN", "LEFT", "RIGHT",
    "PREV TAB", "NEXT TAB", "SETTINGS"
};

static int row_at(int y)
{
    int vis;
    if (y < SETTINGS_ROW_Y)
        return -1;
    vis = (y - SETTINGS_ROW_Y) / SETTINGS_ROW_H;
    if (vis < 0 || vis >= SETTINGS_VISIBLE)
        return -1;
    return s_scroll + vis;
}

static int remap_row_at(int y)
{
    int vis;
    if (y < SETTINGS_ROW_Y)
        return -1;
    vis = (y - SETTINGS_ROW_Y) / SETTINGS_ROW_H;
    if (vis < 0 || vis >= SETTINGS_VISIBLE)
        return -1;
    return s_remap_scroll + vis;
}

static void mark_dirty(void)
{
    s_settings.dirty = true;
}

static void adjust(int dir)
{
    if (dir == 0)
        return;
    switch (s_focus)
    {
    case 0:
        s_settings.master_volume = clamp_int(s_settings.master_volume + dir * 5, 0, 100);
        break;
    case 1:
        s_settings.music_volume = clamp_int(s_settings.music_volume + dir * 5, 0, 100);
        break;
    case 2:
        s_settings.effects_volume = clamp_int(s_settings.effects_volume + dir * 5, 0, 100);
        break;
    case 3:
        s_settings.sensitivity = clamp_float(s_settings.sensitivity + (float)dir * 0.05f,
                                             0.25f, 3.0f);
        break;
    case 4:
        s_settings.invert_y = !s_settings.invert_y;
        break;
    case 5:
        s_settings.theme = (s_settings.theme + dir + PIPBOY_THEME_COUNT) %
                           PIPBOY_THEME_COUNT;
        pipboy_theme_set(s_settings.theme);
        break;
    case 6:
        s_settings.scanlines = !s_settings.scanlines;
        break;
    case 7:
        s_settings.flicker = !s_settings.flicker;
        break;
    case 8:
        s_settings.debug_hud = !s_settings.debug_hud;
        break;
    case 9:
        s_settings.default_tab = (s_settings.default_tab + dir + PIPBOY_TAB_COUNT) %
                                 PIPBOY_TAB_COUNT;
        break;
    case 10:
        if (dir > 0)
        {
            s_remap = true;
            s_capture = false;
            s_remap_focus = 0;
            s_remap_scroll = 0;
        }
        break;
    case 11:
        if (dir > 0)
        {
            pipboy_settings_reset();
            pipboy_notify("SETTINGS RESTORED", pipboy_theme_current()->primary,
                          120);
        }
        break;
    case 12:
        if (dir > 0)
        {
            pipboy_settings_save();
            pipboy_state_close();
        }
        break;
    default:
        break;
    }
    mark_dirty();
}

static void activate(void)
{
    adjust(1);
}

static void bind_action(int action, u32 mask)
{
    int i;
    u32 old;
    if (action < 0 || action >= PIPBOY_ACTION_COUNT || !mask)
        return;
    if (mask == KEY_START || mask == KEY_SELECT)
        return;
    old = s_settings.bindings[action];
    for (i = 0; i < PIPBOY_ACTION_COUNT; ++i)
    {
        if (i != action && s_settings.bindings[i] == mask)
        {
            s_settings.bindings[i] = old;
            break;
        }
    }
    s_settings.bindings[action] = mask;
    mark_dirty();
}

void pipboy_settings_ui_reset(void)
{
    s_focus = 0;
    s_scroll = 0;
    s_remap = false;
    s_capture = false;
    s_remap_focus = 0;
    s_remap_scroll = 0;
}

void pipboy_settings_ui_update(const PipBoyInput* in)
{
    bool left, right, up, down;
    if (!in)
        return;
    left = pipboy_input_down(in, PIPBOY_ACTION_LEFT) ||
           pipboy_input_down(in, PIPBOY_ACTION_PREV_TAB);
    right = pipboy_input_down(in, PIPBOY_ACTION_RIGHT) ||
            pipboy_input_down(in, PIPBOY_ACTION_NEXT_TAB);
    up = pipboy_input_down(in, PIPBOY_ACTION_UP);
    down = pipboy_input_down(in, PIPBOY_ACTION_DOWN);

    if (s_remap)
    {
        if (s_capture)
        {
            u32 mask;
            /* B cancels capture; it is not available as a binding. */
            if (pipboy_input_down(in, PIPBOY_ACTION_BACK))
            {
                s_capture = false;
                return;
            }
            mask = in->raw_down & ~(KEY_START | KEY_SELECT);
            if (mask)
            {
                /* Pick the lowest set bit (one button per action). */
                u32 bit = mask & (0u - mask);
                bind_action(s_remap_focus, bit);
                s_capture = false;
                pipboy_notify("BINDING UPDATED", pipboy_theme_current()->primary,
                              90);
            }
            return;
        }
        if (up)
            s_remap_focus = pipboy_focus_move(s_remap_focus, PIPBOY_ACTION_COUNT, 0, -1, 1);
        if (down)
            s_remap_focus = pipboy_focus_move(s_remap_focus, PIPBOY_ACTION_COUNT, 0, 1, 1);
        pipboy_scroll_into_view(s_remap_focus, &s_remap_scroll, SETTINGS_VISIBLE,
                                PIPBOY_ACTION_COUNT);
        if (pipboy_input_down(in, PIPBOY_ACTION_SELECT))
            s_capture = true;
        if (pipboy_input_down(in, PIPBOY_ACTION_BACK))
            s_remap = false;
        if (in->touch_pressed)
        {
            int row = remap_row_at(in->touch_y);
            if (row >= 0 && row < PIPBOY_ACTION_COUNT)
            {
                s_remap_focus = row;
                s_capture = true;
            }
        }
        return;
    }

    if (up)
        s_focus = pipboy_focus_move(s_focus, SETTINGS_ROWS, 0, -1, 1);
    if (down)
        s_focus = pipboy_focus_move(s_focus, SETTINGS_ROWS, 0, 1, 1);
    pipboy_scroll_into_view(s_focus, &s_scroll, SETTINGS_VISIBLE, SETTINGS_ROWS);
    if (left)
        adjust(-1);
    if (right)
        adjust(1);
    if (pipboy_input_down(in, PIPBOY_ACTION_SELECT))
        activate();
    if (pipboy_input_down(in, PIPBOY_ACTION_BACK))
    {
        pipboy_settings_save();
        pipboy_state_close();
        return;
    }

    if (in->touch_pressed)
    {
        PipBoyRect close = pipboy_modal_close_rect();
        int row;
        if (pipboy_hit_test(in->touch_x, in->touch_y, close))
        {
            pipboy_settings_save();
            pipboy_state_close();
            return;
        }
        /* Touch action bar: < > defaults close */
        {
            int i;
            for (i = 0; i < 4; ++i)
            {
                PipBoyRect r = pipboy_modal_action_rect(i, 4);
                if (!pipboy_hit_test(in->touch_x, in->touch_y, r))
                    continue;
                if (i == 0) adjust(-1);
                else if (i == 1) adjust(1);
                else if (i == 2) { s_focus = 11; activate(); }
                else { pipboy_settings_save(); pipboy_state_close(); }
                return;
            }
        }
        row = row_at(in->touch_y);
        if (row >= 0 && row < SETTINGS_ROWS)
        {
            if (row == s_focus && in->touch_x > 200)
                adjust(1);
            else
                s_focus = row;
        }
    }
}

static void draw_value(int row, float x, float y, u32 color)
{
    char buf[32];
    switch (row)
    {
    case 0: snprintf(buf, sizeof buf, "%d%%", s_settings.master_volume); break;
    case 1: snprintf(buf, sizeof buf, "%d%%", s_settings.music_volume); break;
    case 2: snprintf(buf, sizeof buf, "%d%%", s_settings.effects_volume); break;
    case 3: snprintf(buf, sizeof buf, "%.2fX", (double)s_settings.sensitivity); break;
    case 4: snprintf(buf, sizeof buf, "%s", s_settings.invert_y ? "ON" : "OFF"); break;
    case 5: snprintf(buf, sizeof buf, "%s", pipboy_theme_name(s_settings.theme)); break;
    case 6: snprintf(buf, sizeof buf, "%s", s_settings.scanlines ? "ON" : "OFF"); break;
    case 7: snprintf(buf, sizeof buf, "%s", s_settings.flicker ? "ON" : "OFF"); break;
    case 8: snprintf(buf, sizeof buf, "%s", s_settings.debug_hud ? "ON" : "OFF"); break;
    case 9: snprintf(buf, sizeof buf, "%s", pipboy_settings_tab_name(s_settings.default_tab)); break;
    case 10: snprintf(buf, sizeof buf, "EDIT"); break;
    case 11: snprintf(buf, sizeof buf, "A"); break;
    case 12: snprintf(buf, sizeof buf, "B"); break;
    default: buf[0] = 0; break;
    }
    pipboy_text_draw_right(buf, x, y, PIPBOY_TEXT_SCALE, color);
}

void pipboy_settings_ui_draw(void)
{
    const PipBoyTheme* th = pipboy_theme_current();
    int i;
    /* Title bar */
    pipboy_draw_rect(0, PIPBOY_STATUS_H, PIPBOY_SCREEN_W, PIPBOY_MODAL_TITLE_H, th->panel);
    pipboy_draw_hline(0, PIPBOY_STATUS_H + PIPBOY_MODAL_TITLE_H - 1, PIPBOY_SCREEN_W, th->border);
    pipboy_text_draw(s_remap ? "INPUT MAP" : "SETTINGS", 6, PIPBOY_STATUS_H + 4,
                     PIPBOY_TEXT_SCALE, th->primary_bright);
    if (s_remap)
        pipboy_text_draw_right("B BACK", 286, PIPBOY_STATUS_H + 4,
                               PIPBOY_TEXT_SCALE, th->text_dim);
    else
        pipboy_text_draw_right("SYSTEM", 286, PIPBOY_STATUS_H + 4,
                               PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_icon_draw(PIPBOY_ICON_CLOSE, PIPBOY_SCREEN_W - 20, PIPBOY_STATUS_H + 3, 14,
                     th->primary, th->panel);

    if (s_remap)
    {
        for (i = 0; i < SETTINGS_VISIBLE; ++i)
        {
            int row = s_remap_scroll + i;
            float y = (float)(SETTINGS_ROW_Y + i * SETTINGS_ROW_H);
            PipBoyRect r = { 6, (int)y, PIPBOY_SCREEN_W - 12, SETTINGS_ROW_H - 1 };
            u32 color;
            if (row >= PIPBOY_ACTION_COUNT)
                break;
            if (row == s_remap_focus)
            {
                pipboy_draw_rect((float)r.x, y, (float)r.w, (float)r.h, th->selection_bg);
                pipboy_draw_focus((float)r.x, y, (float)r.w, (float)r.h, th->primary_bright);
                color = th->primary_bright;
            }
            else
                color = th->primary;
            pipboy_text_draw(s_action_names[row], 12, y + 5, PIPBOY_TEXT_SCALE, color);
            if (row == s_remap_focus && s_capture)
                pipboy_text_draw_right("PRESS BUTTON", PIPBOY_SCREEN_W - 12, y + 5,
                                       PIPBOY_TEXT_SCALE, th->warning);
            else
                pipboy_text_draw_right(pipboy_settings_bind_name(s_settings.bindings[row]),
                                       PIPBOY_SCREEN_W - 12, y + 5, PIPBOY_TEXT_SCALE, color);
            pipboy_draw_hline(12, y + (float)r.h - 1.0f, (float)(PIPBOY_SCREEN_W - 24),
                              th->secondary);
        }
        pipboy_text_draw("A REBIND   B BACK", 6, PIPBOY_HINT_Y + 4,
                         PIPBOY_TEXT_SCALE, th->text_dim);
        return;
    }

    for (i = 0; i < SETTINGS_VISIBLE; ++i)
    {
        int row = s_scroll + i;
        float y = (float)(SETTINGS_ROW_Y + i * SETTINGS_ROW_H);
        PipBoyRect r = { 6, (int)y, PIPBOY_SCREEN_W - 12, SETTINGS_ROW_H - 1 };
        u32 color;
        if (row >= SETTINGS_ROWS)
            break;
        if (row == s_focus)
        {
            pipboy_draw_rect((float)r.x, y, (float)r.w, (float)r.h, th->selection_bg);
            pipboy_draw_focus((float)r.x, y, (float)r.w, (float)r.h, th->primary_bright);
            color = th->primary_bright;
        }
        else
            color = th->primary;
        pipboy_text_draw(s_row_labels[row], 12, y + 5, PIPBOY_TEXT_SCALE, color);
        draw_value(row, PIPBOY_SCREEN_W - 12, y + 5, color);
        pipboy_draw_hline(12, y + (float)r.h - 1.0f, (float)(PIPBOY_SCREEN_W - 24),
                          th->secondary);
    }

    /* Scrollbar */
    if (SETTINGS_ROWS > SETTINGS_VISIBLE)
    {
        float track_y = (float)SETTINGS_ROW_Y;
        float track_h = (float)(SETTINGS_VISIBLE * SETTINGS_ROW_H);
        float thumb_h = track_h * (float)SETTINGS_VISIBLE / (float)SETTINGS_ROWS;
        float thumb_y = track_y + (track_h - thumb_h) * (float)s_scroll /
                        (float)(SETTINGS_ROWS - SETTINGS_VISIBLE);
        pipboy_draw_rect((float)(PIPBOY_SCREEN_W - 5), track_y, 2.0f, track_h, th->disabled);
        pipboy_draw_rect((float)(PIPBOY_SCREEN_W - 5), thumb_y, 2.0f, thumb_h, th->primary);
    }

    /* Touch action bar */
    {
        static const char* const labels[4] = { "<", ">", "DEFAULTS", "CLOSE" };
        for (i = 0; i < 4; ++i)
        {
            PipBoyRect r = pipboy_modal_action_rect(i, 4);
            pipboy_draw_rect((float)r.x, (float)r.y, (float)r.w, (float)r.h, th->panel);
            pipboy_draw_frame((float)r.x, (float)r.y, (float)r.w, (float)r.h,
                              th->secondary);
            pipboy_text_draw_center(labels[i], (float)r.x + (float)r.w * 0.5f,
                                    (float)r.y + 5, PIPBOY_TEXT_SCALE, th->primary);
        }
    }

    pipboy_text_draw("A CHANGE   B BACK   L/R ADJUST", 6, PIPBOY_HINT_Y + 4,
                     PIPBOY_TEXT_SCALE, th->text_dim);
}

#endif /* !PIPBOY_HOST */
