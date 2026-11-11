/* Original New Vegas HUD artwork.
 *
 * The atlases come from tools/ui/build_ui_assets.py: white shapes on an alpha
 * channel, tinted with the active HUD colour, exactly like the original HUD
 * movie.  A few crosshair variants are composed from texture rectangles so
 * every interaction state stays readable at 400x240.
 */

#include <math.h>

#include "top_ui_assets.h"
#include "top_ui_draw.h"
#include "top_ui_text.h"
#include "ui_assets.h"

#ifdef __3DS__
#include "ui_textures.h"
#endif

void top_ui_assets_draw_icon(UiIconId id, float x, float y, float w, float h,
                             u32 color)
{
    const UiIconRect* r;
    float left = 0.0f, top = 0.0f, right = 1.0f, bottom = 1.0f;
    if (id < 0 || id >= UI_ICON_COUNT)
        return;
    r = &ui_icon_rects[id];
    if (!r->w || !r->h)
        return;
#ifdef __3DS__
    ui_textures_bind_icons();
    ui_textures_icon_uv(&left, &top, &right, &bottom);
#elif defined(TOP_UI_PREVIEW)
    top_ui_draw_set_atlas(ui_icon_pixels, UI_ICON_ATLAS_W, UI_ICON_ATLAS_H);
#endif
    top_ui_draw_textured_quad(
        x, y, w, h,
        left + (right - left) * ((float)r->x / UI_ICON_ATLAS_W),
        top + (bottom - top) * ((float)r->y / UI_ICON_ATLAS_H),
        left + (right - left) * ((float)(r->x + r->w) / UI_ICON_ATLAS_W),
        top + (bottom - top) * ((float)(r->y + r->h) / UI_ICON_ATLAS_H),
        color);
}

void top_ui_assets_draw_crosshair(TopCrosshairState state, float cx, float cy,
                                  const TopUiTheme* theme)
{
    u32 color;
    float s = 14.0f;
    UiIconId id = UI_ICON_CROSSHAIR;
    if (!theme)
        theme = top_ui_theme_current();
    color = theme->primary;
    switch (state)
    {
    case TOP_CROSS_INTERACTABLE:
    case TOP_CROSS_DOOR:
    case TOP_CROSS_ITEM:
    case TOP_CROSS_TERMINAL:
        id = UI_ICON_CROSSHAIR_FILLED;
        color = theme->primary_bright;
        s = 12.0f;
        break;
    case TOP_CROSS_ACTOR:
        id = UI_ICON_CROSSHAIR_FILLED;
        color = theme->friendly;
        break;
    case TOP_CROSS_HOSTILE:
        id = UI_ICON_CROSSHAIR_FILLED;
        color = theme->hostile;
        break;
    case TOP_CROSS_LOCKED:
        id = UI_ICON_CROSSHAIR_FILLED;
        color = theme->warning;
        break;
    case TOP_CROSS_NEUTRAL:
    default:
        break;
    }
    top_ui_assets_draw_icon(id, cx - s * 0.5f, cy - s * 0.5f, s, s, color);
}

void top_ui_assets_draw_button(char label, float x, float y, float size,
                               u32 color, u32 bg)
{
    /* New Vegas writes prompts as a small bracketed key, not a filled box. */
    char text[4];
    (void)bg;
    text[0] = '[';
    text[1] = label;
    text[2] = ']';
    text[3] = 0;
    top_ui_text_draw(text, x, y, (int)(size / 12.0f > 1 ? 1 : 1), color);
}

void top_ui_assets_draw_marker(u32 kind, float x, float y, float size,
                               u32 color)
{
    switch (kind)
    {
    case TOP_MARKER_DOOR:
        top_ui_assets_draw_icon(UI_ICON_KEY, x - size * 0.5f, y - size * 0.5f,
                                size, size, color);
        break;
    case TOP_MARKER_LOCATION:
        top_ui_assets_draw_icon(UI_ICON_LOCATION_DISCOVERED,
                                x - size * 0.5f, y - size * 0.5f,
                                size, size, color);
        break;
    case TOP_MARKER_NPC:
        top_ui_assets_draw_icon(UI_ICON_COMPASS_ICON,
                                x - size * 0.25f, y - size * 0.5f,
                                size * 0.5f, size, color);
        break;
    case TOP_MARKER_LOOT:
        top_ui_assets_draw_icon(UI_ICON_PIP_MISC, x - size * 0.5f,
                                y - size * 0.5f, size, size, color);
        break;
    case TOP_MARKER_TRANSITION:
        top_ui_draw_frame(x - size * 0.5f, y - size * 0.5f, size, size, color);
        top_ui_draw_line(x - size * 0.3f, y, x + size * 0.3f, y, 1.0f, color);
        break;
    case TOP_MARKER_QUEST:
    default:
        top_ui_assets_draw_icon(UI_ICON_OBJECTIVE_MARKER,
                                x - size * 0.5f, y - size * 0.5f,
                                size, size, color);
        break;
    }
}

void top_ui_assets_draw_arrow(int direction, float x, float y, float size,
                              u32 color)
{
    float h = size * 0.5f;
    switch (direction)
    {
    case 0: /* up */
        top_ui_draw_tri(x, y - h, x + h, y + h, x - h, y + h, color);
        break;
    case 1: /* right */
        top_ui_draw_tri(x + h, y, x - h, y + h, x - h, y - h, color);
        break;
    case 2: /* down */
        top_ui_draw_tri(x, y + h, x + h, y - h, x - h, y - h, color);
        break;
    default: /* left */
        top_ui_draw_tri(x - h, y, x + h, y + h, x + h, y - h, color);
        break;
    }
}

void top_ui_assets_draw_warning(float x, float y, float size, u32 color)
{
    top_ui_assets_draw_icon(UI_ICON_LOCK, x, y, size, size, color);
}

void top_ui_assets_draw_rad(float x, float y, float size, u32 color)
{
    top_ui_assets_draw_icon(UI_ICON_PIP_RAD, x, y, size, size, color);
}

void top_ui_assets_draw_ammo(float x, float y, float size, u32 color)
{
    top_ui_assets_draw_icon(UI_ICON_PIP_AMMO, x, y, size, size, color);
}

void top_ui_assets_draw_health(float x, float y, float size, u32 color)
{
    top_ui_assets_draw_icon(UI_ICON_PIP_HP, x, y, size, size, color);
}

void top_ui_assets_draw_effect(float x, float y, float size, u32 color)
{
    top_ui_draw_frame(x, y, size, size, color);
    top_ui_draw_rect(x + size * 0.35f, y + size * 0.35f, size * 0.3f,
                     size * 0.3f, color);
}

void top_ui_assets_draw_compass(float cx, float y, float w, float h,
                                float heading)
{
    float left = 0.0f, top = 0.0f, right = 1.0f, bottom = 1.0f;
    float period = 1024.0f;         /* one revolution in the atlas */
    float centre = 1003.5f;         /* N label, just before the wrap */
    float atlas_w = 1024.0f;
    float tex_span = 256.0f;        /* 90 degrees of the strip */
    float u0, u1, span;
    if (heading < 0.0f)
        heading -= floorf(heading);
    heading -= floorf(heading);
#ifdef __3DS__
    ui_textures_bind_compass();
    ui_textures_compass_uv(&left, &top, &right, &bottom);
#elif defined(TOP_UI_PREVIEW)
    top_ui_draw_set_atlas(ui_compass_pixels, UI_COMPASS_ATLAS_W,
                          UI_COMPASS_ATLAS_H);
#endif
    u0 = (centre + heading * period - tex_span * 0.5f) / atlas_w;
    u1 = (centre + heading * period + tex_span * 0.5f) / atlas_w;
    span = u1 - u0;
    u0 -= floorf(u0);
    u1 = u0 + span;
    if (u1 <= 1.0f)
    {
        top_ui_draw_textured_quad(cx - w * 0.5f, y, w, h,
                                  left + (right - left) * u0,
                                  top, left + (right - left) * u1, bottom,
                                  top_ui_theme_current()->primary);
    }
    else
    {
        float split = 1.0f - u0;
        float wx = w * split / span;
        top_ui_draw_textured_quad(cx - w * 0.5f, y, wx, h,
                                  left + (right - left) * u0, top,
                                  right, bottom,
                                  top_ui_theme_current()->primary);
        top_ui_draw_textured_quad(cx - w * 0.5f + wx, y, w - wx, h,
                                  left, top,
                                  left + (right - left) * (u1 - 1.0f), bottom,
                                  top_ui_theme_current()->primary);
    }
    /* Centre marker above the strip. */
    top_ui_assets_draw_icon(UI_ICON_COMPASS_MARK, cx - 3.0f, y - 6.0f,
                            6.0f, 10.0f, top_ui_theme_current()->primary);
}
