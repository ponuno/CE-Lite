/* Small status icons for the Pip-Boy.
 *
 * The original Pip-Boy glyphs (hit points, AP, radiation, item categories)
 * come from the generated alpha atlas; arrows and a few utility marks stay
 * procedural because the game draws those as SWF vectors. */

#include "pipboy_assets.h"
#include "pipboy_draw.h"
#include "ui_assets.h"

void pipboy_icon_draw_atlas(UiIconId id, float x, float y, float size,
                            u32 color)
{
    const UiIconRect* r;
    if (id < 0 || id >= UI_ICON_COUNT)
        return;
    r = &ui_icon_rects[id];
    pipboy_draw_alpha(ui_icon_pixels + (size_t)r->y * UI_ICON_ATLAS_W + r->x,
                      r->w, r->h, UI_ICON_ATLAS_W, x, y, size, size, color,
                      255);
}




static void icon_gear(float x, float y, float s, u32 c, u32 bg)
{
    float t = s * 0.16f;
    pipboy_draw_rect(x + s * 0.22f, y + s * 0.22f, s * 0.56f, s * 0.56f, c);
    pipboy_draw_rect(x + s * 0.5f - t * 0.5f, y + s * 0.04f, t, s * 0.16f, c);
    pipboy_draw_rect(x + s * 0.5f - t * 0.5f, y + s * 0.80f, t, s * 0.16f, c);
    pipboy_draw_rect(x + s * 0.04f, y + s * 0.5f - t * 0.5f, s * 0.16f, t, c);
    pipboy_draw_rect(x + s * 0.80f, y + s * 0.5f - t * 0.5f, s * 0.16f, t, c);
    pipboy_draw_rect(x + s * 0.38f, y + s * 0.38f, s * 0.24f, s * 0.24f, bg);
}

static void icon_arrow(int dir, float x, float y, float s, u32 c)
{
    float t = s * 0.22f;
    int i;
    for (i = 0; i < 4; ++i)
    {
        float len = s * (0.5f - 0.1f * (float)i);
        float off = (s - len) * 0.5f;
        if (dir == 0) /* up */
            pipboy_draw_rect(x + off, y + s * 0.16f + (float)i * t, len, t, c);
        else if (dir == 1) /* down */
            pipboy_draw_rect(x + off, y + s * 0.84f - (float)i * t - t, len, t, c);
        else if (dir == 2) /* left */
            pipboy_draw_rect(x + s * 0.16f + (float)i * t, y + off, t, len, c);
        else /* right */
            pipboy_draw_rect(x + s * 0.84f - (float)i * t - t, y + off, t, len, c);
    }
}

static void icon_check(float x, float y, float s, u32 c)
{
    float t = s * 0.16f;
    pipboy_draw_rect(x + s * 0.18f, y + s * 0.50f, s * 0.22f, t, c);
    pipboy_draw_rect(x + s * 0.34f, y + s * 0.62f, s * 0.22f, t, c);
    pipboy_draw_rect(x + s * 0.50f, y + s * 0.44f, s * 0.22f, t, c);
    pipboy_draw_rect(x + s * 0.64f, y + s * 0.26f, s * 0.22f, t, c);
}


static void icon_warning(float x, float y, float s, u32 c)
{
    int i;
    for (i = 0; i < 5; ++i)
    {
        float w = s * (0.12f + 0.14f * (float)i);
        pipboy_draw_rect(x + s * 0.5f - w * 0.5f, y + s * 0.12f + (float)i * s * 0.14f,
                         w, s * 0.10f, c);
    }
    pipboy_draw_rect(x + s * 0.44f, y + s * 0.30f, s * 0.12f, s * 0.28f, c);
    pipboy_draw_rect(x + s * 0.44f, y + s * 0.64f, s * 0.12f, s * 0.12f, c);
}

static void icon_door(float x, float y, float s, u32 c, u32 bg)
{
    pipboy_draw_rect(x + s * 0.20f, y + s * 0.12f, s * 0.60f, s * 0.76f, c);
    pipboy_draw_rect(x + s * 0.28f, y + s * 0.20f, s * 0.44f, s * 0.60f, bg);
    pipboy_draw_rect(x + s * 0.62f, y + s * 0.48f, s * 0.10f, s * 0.10f, c);
}


static void icon_map(float x, float y, float s, u32 c)
{
    float t = s * 0.10f;
    pipboy_draw_rect(x + s * 0.14f, y + s * 0.14f, s * 0.30f, s * 0.30f, c);
    pipboy_draw_rect(x + s * 0.56f, y + s * 0.14f, s * 0.30f, s * 0.30f, c);
    pipboy_draw_rect(x + s * 0.14f, y + s * 0.56f, s * 0.30f, s * 0.30f, c);
    pipboy_draw_rect(x + s * 0.56f, y + s * 0.56f, s * 0.30f, s * 0.30f, c);
    pipboy_draw_rect(x + s * 0.44f, y + s * 0.14f, t, s * 0.72f, c);
    pipboy_draw_rect(x + s * 0.14f, y + s * 0.44f, s * 0.72f, t, c);
}



static void icon_close(float x, float y, float s, u32 c)
{
    int i;
    for (i = 0; i < 6; ++i)
    {
        pipboy_draw_rect(x + s * 0.18f + (float)i * s * 0.11f,
                         y + s * 0.18f + (float)i * s * 0.11f,
                         s * 0.10f, s * 0.10f, c);
        pipboy_draw_rect(x + s * 0.72f - (float)i * s * 0.11f,
                         y + s * 0.18f + (float)i * s * 0.11f,
                         s * 0.10f, s * 0.10f, c);
    }
}

void pipboy_icon_draw(int icon, float x, float y, float size, u32 color,
                      u32 bg)
{
    switch (icon)
    {
    case PIPBOY_ICON_HEALTH:      pipboy_icon_draw_atlas(UI_ICON_PIP_HP, x, y, size, color); break;
    case PIPBOY_ICON_AMMO:        pipboy_icon_draw_atlas(UI_ICON_PIP_AMMO, x, y, size, color); break;
    case PIPBOY_ICON_RAD:         pipboy_icon_draw_atlas(UI_ICON_PIP_RAD, x, y, size, color); break;
    case PIPBOY_ICON_GEAR:        icon_gear(x, y, size, color, bg); break;
    case PIPBOY_ICON_ARROW_UP:    icon_arrow(0, x, y, size, color); break;
    case PIPBOY_ICON_ARROW_DOWN:  icon_arrow(1, x, y, size, color); break;
    case PIPBOY_ICON_ARROW_LEFT:  icon_arrow(2, x, y, size, color); break;
    case PIPBOY_ICON_ARROW_RIGHT: icon_arrow(3, x, y, size, color); break;
    case PIPBOY_ICON_CHECK:       icon_check(x, y, size, color); break;
    case PIPBOY_ICON_STAR:        pipboy_icon_draw_atlas(UI_ICON_LOCATION_DISCOVERED, x, y, size, color); break;
    case PIPBOY_ICON_WARNING:     icon_warning(x, y, size, color); break;
    case PIPBOY_ICON_DOOR:        icon_door(x, y, size, color, bg); break;
    case PIPBOY_ICON_PLAYER:      pipboy_icon_draw_atlas(UI_ICON_PC_MARKER, x, y, size, color); break;
    case PIPBOY_ICON_MAP:         icon_map(x, y, size, color); break;
    case PIPBOY_ICON_QUEST:       pipboy_icon_draw_atlas(UI_ICON_OBJECTIVE_MARKER, x, y, size, color); break;
    case PIPBOY_ICON_ITEM:        pipboy_icon_draw_atlas(UI_ICON_PIP_MISC, x, y, size, color); break;
    case PIPBOY_ICON_CLOSE:       icon_close(x, y, size, color); break;
    default: break;
    }
}
