/* Top-screen status in the New Vegas HUD layout.
 *
 * The compass strip runs along the top edge; HP and AP sit in the two bottom
 * corners and ammo and the equipped weapon live above the AP bar.  Location
 * names only appear as a short "DISCOVERED" banner, as in the original HUD. */

#include <stdio.h>
#include <string.h>
#include <math.h>

#include "top_ui_status.h"
#include "top_ui_fps.h"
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

static void draw_meter(float x, float y, float w, float frac, u32 fill,
                       u32 dim)
{
    float fw;
    if (frac < 0.0f) frac = 0.0f;
    if (frac > 1.0f) frac = 1.0f;
    top_ui_draw_rect(x, y, w, 2.0f, dim);
    fw = (w - 2.0f) * frac;
    if (fw > 0.0f)
        top_ui_draw_rect(x + 1.0f, y + 0.5f, fw, 1.0f, fill);
    /* Bracket ends, like the thin vanilla meters. */
    top_ui_draw_rect(x - 1.0f, y - 2.0f, 1.0f, 6.0f, dim);
    top_ui_draw_rect(x + w, y - 2.0f, 1.0f, 6.0f, dim);
}

static void draw_vitals(const TopUiSnapshot* snap, const TopUiTheme* th)
{
    char buf[32];
    u32 hp_color = top_status_hp_color(snap->hp, snap->max_hp, th);
    float hp_f = snap->max_hp > 0 ? (float)snap->hp / (float)snap->max_hp : 0.0f;
    float ap_f = snap->max_ap > 0 ? (float)snap->ap / (float)snap->max_ap : 0.0f;

    top_ui_text_draw("HP", 12.0f, 205.0f, 1, th->primary);
    snprintf(buf, sizeof buf, "%d/%d", snap->hp, snap->max_hp);
    top_ui_text_draw_right(buf, 143.0f, 205.0f, 1, hp_color);
    draw_meter(14.0f, 220.0f, 128.0f, hp_f, hp_color, th->secondary);

    top_ui_text_draw_right("AP", 388.0f, 205.0f, 1, th->primary);
    snprintf(buf, sizeof buf, "%d/%d", snap->ap, snap->max_ap);
    top_ui_text_draw(buf, 260.0f, 205.0f, 1, th->primary);
    draw_meter(258.0f, 220.0f, 128.0f, ap_f, th->primary, th->secondary);

    if (snap->radiation > 0)
    {
        snprintf(buf, sizeof buf, "RAD %d", snap->radiation);
        top_ui_assets_draw_icon(UI_ICON_PIP_RAD, 12.0f, 189.0f, 10.0f, 10.0f,
                                th->warning);
        top_ui_text_draw(buf, 25.0f, 188.0f, 1, th->warning);
    }
    else if (snap->has_effect && snap->effect_name)
    {
        top_ui_text_draw_clip(snap->effect_name, 12.0f, 188.0f, 1,
                              th->text_dim, 150.0f);
    }

    if (top_status_critical(snap->hp, snap->max_hp))
        top_ui_text_draw("CRITICAL", 12.0f, 176.0f, 1, th->critical);
}

static void draw_ammo(const TopUiSnapshot* snap, const TopUiTheme* th)
{
    char buf[32];
    u32 ammo_color = top_status_ammo_low(snap->ammo_current,
                                         snap->ammo_reserve)
                   ? th->warning : th->primary;

    if (snap->weapon_name && snap->weapon_name[0])
        top_ui_text_draw_right(snap->weapon_name, 388.0f, 156.0f, 1,
                               th->text_dim);

    snprintf(buf, sizeof buf, "%d", snap->ammo_current);
    top_ui_text_draw_right(buf, 366.0f, 170.0f, 2, ammo_color);
    snprintf(buf, sizeof buf, "/%d", snap->ammo_reserve);
    top_ui_text_draw_right(buf, 388.0f, 180.0f, 1, th->text_dim);
    top_ui_assets_draw_icon(UI_ICON_PIP_AMMO, 370.0f, 172.0f, 14.0f, 14.0f,
                            th->text_dim);
    if (snap->weapon_condition >= 0 && snap->weapon_condition < 25)
        top_ui_text_draw_right("LOW CND", 388.0f, 146.0f, 1, th->warning);
}

static void draw_discovery(const TopUiSnapshot* snap, const TopUiTheme* th,
                           u32 frame)
{
    static char last[48];
    static u32 changed;
    u32 age;

    if (snap->location && snap->location[0])
    {
        if (strncmp(last, snap->location, sizeof last - 1) != 0)
        {
            snprintf(last, sizeof last, "%s", snap->location);
            changed = frame;
        }
    }
    else if (last[0])
        last[0] = 0;

    if (!last[0])
        return;
    age = frame - changed;
    if (age > 300u)
        return;
    if (age > 270u && ((frame / 8u) & 1u) == 0u)
        return;

    top_ui_text_draw("DISCOVERED", 12.0f, 88.0f, 1, th->text_dim);
    top_ui_text_draw(last, 12.0f, 100.0f, 1, th->primary_bright);
    top_ui_draw_hline(12.0f, 116.0f, 132.0f, th->secondary);
    top_ui_assets_draw_icon(UI_ICON_XP_POINTER, 12.0f, 120.0f, 10.0f, 10.0f,
                            th->primary);
}

void top_status_draw(const TopUiSnapshot* snap, const TopUiTheme* th,
                     u32 frame)
{
    float heading;
    if (!snap)
        return;
    if (!th)
        th = top_ui_theme_current();

    draw_ammo(snap, th);
    draw_vitals(snap, th);

    heading = snap->camera_yaw / (float)(2.0 * 3.14159265358979323846);
    top_ui_assets_draw_compass(200.0f, 4.0f, 112.0f, 16.0f, heading);

    if (snap->crouched)
    {
        /* Step past the frame-rate readout in the corner. */
        float x = TOP_UI_FPS_X + TOP_UI_FPS_W;
        top_ui_assets_draw_icon(UI_ICON_STEALTH_EYE, x, 6.0f, 12.0f,
                                12.0f, th->text_dim);
        top_ui_text_draw("HIDDEN", x + 16.0f, 7.0f, 1, th->text_dim);
    }

    draw_discovery(snap, th, frame);
}
