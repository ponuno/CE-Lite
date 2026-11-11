/* Compact top-screen status. */

#include <stdio.h>

#include "top_ui_status.h"
#include "top_ui_text.h"
#include "top_ui_draw.h"
#include "top_ui_assets.h"

u32 top_status_hp_color(int hp, int max_hp, const TopUiTheme* theme)
{
    float f;
    if (!theme)
        theme = top_ui_theme_current();
    if (max_hp <= 0)
        return theme->critical;
    f = (float)hp / (float)max_hp;
    if (f <= 0.25f)
        return theme->critical;
    if (f <= 0.5f)
        return theme->warning;
    return theme->primary;
}

bool top_status_ammo_low(int current, int reserve)
{
    return current <= 0 || (current <= 2 && reserve <= 0);
}

bool top_status_critical(int hp, int max_hp)
{
    return max_hp > 0 && hp * 4 <= max_hp;
}

static void draw_left_panel(const TopUiSnapshot* snap, const TopUiTheme* th)
{
    u32 panel = top_ui_theme_panel(th);
    u32 hp_color = top_status_hp_color(snap->hp, snap->max_hp, th);
    float hp_f = snap->max_hp > 0 ? (float)snap->hp / (float)snap->max_hp : 0.0f;
    float ap_f = snap->max_ap > 0 ? (float)snap->ap / (float)snap->max_ap : 0.0f;
    char buf[32];

    top_ui_draw_rect(6, 6, 152, 44, panel);
    top_ui_draw_frame(6, 6, 152, 44, th->secondary);

    top_ui_text_draw("HP", 12, 11, 1, th->text_dim);
    snprintf(buf, sizeof buf, "%d", snap->hp);
    top_ui_text_draw(buf, 28, 8, 2, hp_color);
    snprintf(buf, sizeof buf, "/%d", snap->max_hp);
    top_ui_text_draw(buf, 28 + top_ui_text_width("000", 2), 11, 1, th->text_dim);
    top_ui_draw_bar(12, 21, 140, 4, hp_f, hp_color, th->secondary);

    top_ui_text_draw("AP", 12, 29, 1, th->text_dim);
    top_ui_draw_bar(28, 30, 124, 3, ap_f, th->primary, th->secondary);

    if (snap->radiation > 0)
    {
        u32 rad_color = snap->radiation > 500 ? th->warning : th->primary;
        top_ui_assets_draw_rad(12, 38, 8, rad_color);
        snprintf(buf, sizeof buf, "RAD %d", snap->radiation);
        top_ui_text_draw(buf, 24, 39, 1, rad_color);
    }
    else if (snap->has_effect && snap->effect_name)
    {
        top_ui_assets_draw_effect(12, 38, 8, th->friendly);
        top_ui_text_draw_clip(snap->effect_name, 24, 39, 1, th->friendly, 126.0f);
    }

    if (snap->crouched)
        top_ui_text_draw("CROUCH", 12, 46, 1, th->text_dim);
    else if (snap->running)
        top_ui_text_draw("RUN", 12, 46, 1, th->text_dim);
}

static void draw_right_panel(const TopUiSnapshot* snap, const TopUiTheme* th)
{
    u32 panel = top_ui_theme_panel(th);
    u32 ammo_color = top_status_ammo_low(snap->ammo_current, snap->ammo_reserve)
                   ? th->warning : th->primary;
    char buf[48];

    top_ui_draw_rect(242, 6, 152, 44, panel);
    top_ui_draw_frame(242, 6, 152, 44, th->secondary);

    if (snap->weapon_name && snap->weapon_name[0])
        top_ui_text_draw_clip(snap->weapon_name, 248, 10, 1, th->text_dim, 140.0f);

    snprintf(buf, sizeof buf, "%d", snap->ammo_current);
    top_ui_text_draw_right(buf, 388, 18, 2, ammo_color);
    snprintf(buf, sizeof buf, "/%d", snap->ammo_reserve);
    top_ui_text_draw_right(buf, 388, 32, 1, th->text_dim);

    if (snap->weapon_condition >= 0)
    {
        snprintf(buf, sizeof buf, "CND %d", snap->weapon_condition);
        top_ui_text_draw_right(buf, 388, 42, 1,
                               snap->weapon_condition < 25 ? th->warning
                                                           : th->text_dim);
    }
}

void top_status_draw(const TopUiSnapshot* snap, const TopUiTheme* th,
                     u32 frame)
{
    char buf[48];
    if (!snap)
        return;
    if (!th)
        th = top_ui_theme_current();

    draw_left_panel(snap, th);
    draw_right_panel(snap, th);

    if (snap->location && snap->location[0])
    {
        int lw = top_ui_text_width(snap->location, 1);
        if (lw <= 82)
            top_ui_text_draw_center(snap->location, 200.0f, 10, 1,
                                    th->text_dim);
        else
            top_ui_text_draw_clip(snap->location, 159.0f, 10, 1,
                                  th->text_dim, 82.0f);
    }

    if (top_status_critical(snap->hp, snap->max_hp) && ((frame / 15u) & 1u) == 0u)
    {
        top_ui_text_draw_center("CRITICAL", 200, 54, 1, th->critical);
    }

    if (snap->game_hours >= 0.0f)
    {
        int h = (int)snap->game_hours % 24;
        int m = (int)((snap->game_hours - (float)(int)snap->game_hours) * 60.0f);
        if (m < 0) m = 0;
        if (m > 59) m = 59;
        snprintf(buf, sizeof buf, "%02d:%02d", h, m);
        top_ui_text_draw_center(buf, 200, 62, 1, th->text_dim);
    }
}
