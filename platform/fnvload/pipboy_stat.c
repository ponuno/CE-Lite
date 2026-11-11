/* STAT tab: live character status. */

#include <stdio.h>

#include "pipboy_stat.h"
#include "pipboy_draw.h"
#include "pipboy_text.h"
#include "pipboy_assets.h"
#include "pipboy_theme.h"

static const char* const s_special_names[7] =
{
    "STRENGTH", "PERCEPTION", "ENDURANCE", "CHARISMA",
    "INTELLIGENCE", "AGILITY", "LUCK"
};
static const char s_special_letters[7] = { 'S', 'P', 'E', 'C', 'I', 'A', 'L' };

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
    if (f <= 0.25f) return th->critical;
    if (f <= 0.50f) return th->warning;
    return th->primary;
}

static void draw_clock(float hours, float x, float y, u32 color)
{
    int h, m;
    if (hours < 0.0f) hours = 0.0f;
    hours -= (float)((int)(hours / 24.0f)) * 24.0f;
    h = (int)hours;
    m = (int)((hours - (float)h) * 60.0f);
    if (m < 0) m = 0;
    if (m > 59) m = 59;
    pipboy_text_drawf(x, y, PIPBOY_TEXT_SCALE, color, "%02d:%02d", h, m);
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
        int x = 162 + i * 20;
        if (in->touch_x >= x && in->touch_x < x + 18 &&
            in->touch_y >= 144 && in->touch_y < 160)
        {
            s_special = i;
            return;
        }
    }
}

void pipboy_stat_draw(const PipBoySnapshot* snap)
{
    const PipBoyTheme* th = pipboy_theme_current();
    float hp_f, ap_f, xp_f, rad_f, cond_f;
    int i;
    char buf[48];
    if (!snap)
        return;

    hp_f = frac(snap->hp, snap->max_hp);
    ap_f = frac(snap->ap, snap->max_ap);
    xp_f = frac(snap->xp, snap->xp_next);
    rad_f = frac(snap->radiation, 1000);
    cond_f = frac(snap->condition, 100);

    pipboy_draw_rect(6, 26, 308, 168, th->panel);
    pipboy_draw_frame(6, 26, 308, 168, th->border);
    pipboy_draw_corners(6, 26, 308, 168, th->primary, 10.0f);

    /* Left column: vitals. */
    pipboy_icon_draw(PIPBOY_ICON_HEALTH, 10, 30, 12, th->primary, th->panel);
    pipboy_text_drawf(26, 31, PIPBOY_TEXT_SCALE, th->primary_bright, "LEVEL %d",
                      snap->level);

    pipboy_text_draw("HP", 10, 46, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_text_drawf(60, 46, PIPBOY_TEXT_SCALE, health_color(th, hp_f),
                      "%d/%d", snap->hp, snap->max_hp);
    pipboy_draw_segbar(10, 58, 130, 7, 10, hp_f, health_color(th, hp_f),
                       th->disabled);

    pipboy_text_draw("AP", 10, 70, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_text_drawf(60, 70, PIPBOY_TEXT_SCALE, th->primary,
                      "%d/%d", snap->ap, snap->max_ap);
    pipboy_draw_segbar(10, 82, 130, 7, 10, ap_f, th->primary, th->disabled);

    pipboy_text_draw("XP", 10, 94, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_text_drawf(60, 94, PIPBOY_TEXT_SCALE, th->primary_bright,
                      "%d/%d", snap->xp, snap->xp_next);
    pipboy_draw_bar(10, 106, 130, 6, xp_f, th->primary_bright, th->disabled);

    pipboy_icon_draw(PIPBOY_ICON_RAD, 10, 118, 10, th->warning, th->panel);
    pipboy_text_drawf(26, 119, PIPBOY_TEXT_SCALE, th->warning, "RAD %d",
                      snap->radiation);
    pipboy_draw_bar(10, 130, 130, 6, rad_f, th->warning, th->disabled);

    pipboy_text_draw("COND", 10, 142, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_text_drawf(60, 142, PIPBOY_TEXT_SCALE, th->primary, "%d%%",
                      snap->condition);
    pipboy_draw_bar(10, 154, 130, 6, cond_f, th->primary, th->disabled);

    pipboy_draw_hline(10, 166, 130, th->secondary);
    pipboy_icon_draw(PIPBOY_ICON_AMMO, 10, 170, 10, th->primary, th->panel);
    pipboy_text_draw_clip(snap->weapon_name ? snap->weapon_name : "UNARMED",
                          26, 171, PIPBOY_TEXT_SCALE, th->primary_bright, 78.0f);
    pipboy_text_drawf(108, 171, PIPBOY_TEXT_SCALE, th->primary, "%d/%d",
                      snap->ammo_current, snap->ammo_reserve);
    pipboy_text_drawf(10, 184, PIPBOY_TEXT_SCALE, th->text_dim, "CAPS %d",
                      snap->caps);

    /* Right column: effects, location, time, SPECIAL. */
    pipboy_text_draw("EFFECTS", 162, 30, PIPBOY_TEXT_SCALE, th->primary_bright);
    if (snap->effect_count <= 0 || !snap->effects)
        pipboy_text_draw("NONE", 162, 44, PIPBOY_TEXT_SCALE, th->text_dim);
    else
    {
        int n = snap->effect_count;
        if (n > 4) n = 4;
        for (i = 0; i < n; ++i)
        {
            const PipBoyEffect* e = &snap->effects[i];
            float y = (float)(44 + i * 13);
            if (!e->active)
                continue;
            pipboy_draw_rect(162, y + 3, 4, 4, th->primary);
            pipboy_text_draw_clip(e->name ? e->name : "EFFECT", 170, y,
                                  PIPBOY_TEXT_SCALE, th->primary, 100.0f);
            pipboy_text_drawf(276, y, PIPBOY_TEXT_SCALE, th->primary_bright,
                              "+%d", e->magnitude);
        }
    }

    pipboy_draw_hline(162, 100, 148, th->secondary);
    pipboy_text_draw("LOC", 162, 104, PIPBOY_TEXT_SCALE, th->text_dim);
    pipboy_text_draw_clip(snap->location ? snap->location : "UNKNOWN", 190, 104,
                          PIPBOY_TEXT_SCALE, th->primary, 120.0f);
    pipboy_text_draw("TIME", 162, 118, PIPBOY_TEXT_SCALE, th->text_dim);
    draw_clock(snap->game_hours, 198, 118, th->primary);
    pipboy_text_drawf(240, 118, PIPBOY_TEXT_SCALE, th->text_dim, "L%d",
                      snap->level);

    pipboy_text_draw("SPECIAL", 162, 132, PIPBOY_TEXT_SCALE, th->primary_bright);
    for (i = 0; i < 7; ++i)
    {
        float x = (float)(162 + i * 20);
        u32 color = i == s_special ? th->background : th->primary;
        if (i == s_special)
        {
            pipboy_draw_rect(x, 144, 18, 16, th->primary);
            pipboy_draw_frame(x, 144, 18, 16, th->primary_bright);
        }
        else
        {
            pipboy_draw_rect(x, 144, 18, 16, th->panel);
            pipboy_draw_frame(x, 144, 18, 16, th->secondary);
        }
        snprintf(buf, sizeof buf, "%c", s_special_letters[i]);
        pipboy_text_draw_center(buf, x + 9.0f, 148, PIPBOY_TEXT_SCALE, color);
    }
    pipboy_text_drawf(162, 166, PIPBOY_TEXT_SCALE, th->primary, "%s %d",
                      s_special_names[s_special], snap->special[s_special]);

    if (snap->placeholder)
        pipboy_text_draw("SIM", 286, 166, PIPBOY_TEXT_SCALE, th->warning);
}
