/* STAT tab: the Pip-Boy 3000 status screen.
 *
 * Flat green-screen layout with separators and the Vault Boy plate, following
 * the STATS page of the original device rather than a boxed desktop panel. */

#include <stdio.h>

#include "pipboy_stat.h"
#include "pipboy_draw.h"
#include "pipboy_text.h"
#include "pipboy_assets.h"
#include "pipboy_theme.h"
#include "ui_assets.h"

static const char* const s_special_names[7] =
{
    "STRENGTH", "PERCEPTION", "ENDURANCE", "CHARISMA",
    "INTELLIGENCE", "AGILITY", "LUCK"
};
static const char s_special_letters[7] = { 'S', 'P', 'E', 'C', 'I', 'A', 'L' };
static const UiIconId s_special_icons[7] =
{
    UI_ICON_PIP_STRENGTH, UI_ICON_PIP_PERCEPTION, UI_ICON_PIP_ENDURANCE,
    UI_ICON_PIP_CHARISMA, UI_ICON_PIP_INTELLIGENCE, UI_ICON_PIP_AGILITY,
    UI_ICON_PIP_LUCK
};

static int s_special;

static float frac(int value, int max)
{
    if (max <= 0)
        return 0.0f;
    if (value < 0)
        value = 0;
    if (value > max)
        value = max;
    return (float)value / (float)max;
}

static u32 health_color(const PipBoyTheme* th, float f)
{
    (void)f;
    return th->primary;
}

static void meter(float x, float y, float w, float f, u32 color, u32 dim)
{
    if (f < 0.0f) f = 0.0f;
    if (f > 1.0f) f = 1.0f;
    pipboy_draw_rect(x, y, w, 3.0f, dim);
    if (f > 0.0f)
        pipboy_draw_rect(x, y, (w - 1.0f) * f + 1.0f, 2.0f, color);
}

static void clock_text(float hours, char* out, size_t size)
{
    int h, m;
    if (hours < 0.0f) hours = 0.0f;
    hours -= (float)((int)(hours / 24.0f)) * 24.0f;
    h = (int)hours;
    m = (int)((hours - (float)h) * 60.0f);
    if (m < 0) m = 0;
    if (m > 59) m = 59;
    snprintf(out, size, "%02d:%02d", h, m);
}

void pipboy_stat_reset(void)
{
    s_special = 0;
}

void pipboy_stat_update(const PipBoyInput* in, const PipBoySnapshot* snap)
{
    int i;
    (void)snap;
    if (!in || !in->touch_pressed)
        return;
    for (i = 0; i < 7; ++i)
    {
        int x = 10 + i * 26;
        if (in->touch_x >= x && in->touch_x < x + 24 &&
            in->touch_y >= 154 && in->touch_y < 188)
        {
            s_special = i;
            return;
        }
    }
}

static void draw_title(const PipBoyTheme* th)
{
    pipboy_text_draw("STATS", 10, 24, 2, th->primary_bright);
    pipboy_draw_hline(10, 44, 300, th->border);
}

static void draw_vitals(const PipBoySnapshot* snap, const PipBoyTheme* th)
{
    float hp_f = frac(snap->hp, snap->max_hp);
    float ap_f = frac(snap->ap, snap->max_ap);
    float xp_f = frac(snap->xp, snap->xp_next);
    float rad_f = frac(snap->radiation, 1000);
    float cond_f = frac(snap->condition, 100);

    pipboy_text_draw("HP", 12, 48, 1, th->text_dim);
    pipboy_text_drawf(34, 48, 1, health_color(th, hp_f), "%d/%d",
                      snap->hp, snap->max_hp);
    meter(12, 59, 180, hp_f, health_color(th, hp_f), th->disabled);

    pipboy_text_draw("AP", 12, 66, 1, th->text_dim);
    pipboy_text_drawf(34, 66, 1, th->primary, "%d/%d", snap->ap, snap->max_ap);
    meter(12, 77, 180, ap_f, th->primary, th->disabled);

    pipboy_text_draw("XP", 12, 84, 1, th->text_dim);
    pipboy_text_drawf(34, 84, 1, th->primary_bright, "%d/%d",
                      snap->xp, snap->xp_next);
    meter(12, 95, 180, xp_f, th->primary_bright, th->disabled);

    pipboy_text_draw("RAD", 12, 102, 1, th->text_dim);
    pipboy_text_drawf(41, 102, 1, th->primary, "%d", snap->radiation);
    meter(12, 113, 180, rad_f, th->primary, th->disabled);

    pipboy_text_draw("CND", 12, 120, 1, th->text_dim);
    pipboy_text_drawf(41, 120, 1, th->primary, "%d%%", snap->condition);
    meter(12, 131, 180, cond_f, th->primary, th->disabled);
}

static void draw_vaultboy(const PipBoySnapshot* snap, const PipBoyTheme* th)
{
    char clock[8];
    pipboy_icon_draw_atlas(UI_ICON_VAULTBOY, 232, 48, 64, th->primary);
    pipboy_text_draw("LEVEL", 216, 118, 1, th->text_dim);
    pipboy_text_drawf(268, 118, 1, th->primary_bright, "%d", snap->level);
    pipboy_text_draw("CAPS", 216, 130, 1, th->text_dim);
    pipboy_text_drawf(268, 130, 1, th->primary, "%d", snap->caps);
    clock_text(snap->game_hours, clock, sizeof clock);
    pipboy_text_draw("TIME", 216, 148, 1, th->text_dim);
    pipboy_text_draw(clock, 268, 148, 1, th->primary);
}

static void draw_special(const PipBoySnapshot* snap, const PipBoyTheme* th)
{
    int i;
    pipboy_draw_hline(10, 142, 300, th->border);
    pipboy_text_draw("SPECIAL", 10, 146, 1, th->primary_bright);
    for (i = 0; i < 7; ++i)
    {
        float x = 10.0f + (float)i * 26.0f;
        bool selected = i == s_special;
        if (selected)
        {
            pipboy_draw_rect(x - 2.0f, 156.0f, 25.0f, 29.0f, th->selection_bg);
            pipboy_draw_frame(x - 2.0f, 156.0f, 25.0f, 29.0f, th->primary);
        }
        pipboy_icon_draw_atlas(s_special_icons[i], x + 5.0f, 157.0f, 12.0f,
                               selected ? th->primary_bright : th->text_dim);
        pipboy_text_drawf(x + 3.0f, 171.0f, 1,
                          selected ? th->primary_bright : th->primary,
                          "%c%d", s_special_letters[i],
                          snap->special[i]);
    }
    pipboy_text_draw(s_special_names[s_special], 200, 158, 1, th->primary);
    pipboy_text_drawf(200, 172, 1, th->primary_bright, "VALUE %d",
                      snap->special[s_special]);
}

static void draw_effects(const PipBoySnapshot* snap, const PipBoyTheme* th)
{
    int i, n = snap->effect_count;
    float x = 10.0f;
    pipboy_text_draw("EFFECTS", 10, 190, 1, th->text_dim);
    if (n <= 0 || !snap->effects)
    {
        pipboy_text_draw("NONE", 76, 190, 1, th->primary);
        return;
    }
    if (n > 4) n = 4;
    x = 76.0f;
    for (i = 0; i < n; ++i)
    {
        const PipBoyEffect* e = &snap->effects[i];
        if (!e->active)
            continue;
        pipboy_text_draw_clip(e->name ? e->name : "EFFECT", x, 190, 1,
                              th->primary, 68.0f);
        x += 72.0f;
    }
}

void pipboy_stat_draw(const PipBoySnapshot* snap)
{
    const PipBoyTheme* th = pipboy_theme_current();
    if (!snap)
        return;
    draw_title(th);
    draw_vitals(snap, th);
    draw_vaultboy(snap, th);
    draw_special(snap, th);
    draw_effects(snap, th);
    if (snap->placeholder)
        pipboy_text_draw("SIM", 288, 190, 1, th->text_dim);
}
