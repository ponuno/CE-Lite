/* Top-left frame-rate readout. */

#include <stdio.h>

#include "top_ui_fps.h"
#include "top_ui_text.h"

/* Weight of a new sample.  At 30 fps this settles in about a third of a
 * second: fast enough to show a real drop, slow enough not to flicker. */
#define TOP_UI_FPS_WEIGHT 0.1f
/* A stall longer than this is a load hitch, not a frame rate.  Feeding it in
 * would pin the readout at 2 for a second after every cell transition. */
#define TOP_UI_FPS_MAX_DT 0.5f

static float s_fps;
static bool s_primed;

void top_ui_fps_reset(void)
{
    s_fps = 0.0f;
    s_primed = false;
}

void top_ui_fps_sample(float dt)
{
    float inst;
    if (!(dt > 0.0f) || dt > TOP_UI_FPS_MAX_DT)
        return;
    inst = 1.0f / dt;
    if (!s_primed)
    {
        s_fps = inst;
        s_primed = true;
        return;
    }
    s_fps += (inst - s_fps) * TOP_UI_FPS_WEIGHT;
}

float top_ui_fps(void)
{
    return s_fps;
}

int top_ui_fps_value(void)
{
    if (!s_primed)
        return 0;
    return (int)(s_fps + 0.5f);
}

void top_ui_fps_draw(const TopUiTheme* theme)
{
    char buf[8];
    int value;
    if (!theme)
        theme = top_ui_theme_current();
    value = top_ui_fps_value();
    if (value <= 0)
        return;
    if (value > 999)
        value = 999;
    snprintf(buf, sizeof buf, "%d", value);
    /* Drop shadow only: the readout sits over the sky and has to stay legible
     * without a panel behind it. */
    top_ui_text_draw(buf, TOP_UI_FPS_X + 1.0f, TOP_UI_FPS_Y + 1.0f, 1,
                     0x000000C0);
    top_ui_text_draw(buf, TOP_UI_FPS_X, TOP_UI_FPS_Y, 1, theme->primary_bright);
}
