/* Procedural top-screen HUD icons.
 *
 * These are fallbacks for the converted original atlas.  The manifest in
 * top_ui_assets.manifest names the source assets and the atlas slots; when the
 * conversion pipeline emits the atlas, only this file changes. */

#include "top_ui_assets.h"
#include "top_ui_draw.h"
#include "top_ui_text.h"

static void cross_ticks(float cx, float cy, float gap, float len, u32 color)
{
    top_ui_draw_rect(cx - gap - len, cy - 0.5f, len, 1.0f, color);
    top_ui_draw_rect(cx + gap, cy - 0.5f, len, 1.0f, color);
    top_ui_draw_rect(cx - 0.5f, cy - gap - len, 1.0f, len, color);
    top_ui_draw_rect(cx - 0.5f, cy + gap, 1.0f, len, color);
}

static void draw_door_icon(float x, float y, float s, u32 color)
{
    top_ui_draw_frame(x, y, s, s * 1.25f, color);
    top_ui_draw_rect(x + s - 3.0f, y + s * 0.55f, 2.0f, 2.0f, color);
}

static void draw_actor_icon(float x, float y, float s, u32 color)
{
    float head = s * 0.35f;
    top_ui_draw_rect(x + (s - head) * 0.5f, y, head, head, color);
    top_ui_draw_rect(x, y + head + 1.0f, s, s * 0.55f, color);
}

static void draw_item_icon(float x, float y, float s, u32 color)
{
    top_ui_draw_frame(x, y, s, s, color);
    top_ui_draw_rect(x + 2.0f, y + 2.0f, s - 4.0f, 2.0f, color);
}

static void draw_terminal_icon(float x, float y, float s, u32 color)
{
    top_ui_draw_frame(x, y, s, s * 0.8f, color);
    top_ui_draw_rect(x + 2.0f, y + s * 0.8f, s, 2.0f, color);
    top_ui_draw_rect(x + 3.0f, y + 3.0f, s - 6.0f, 1.0f, color);
    top_ui_draw_rect(x + 3.0f, y + 5.0f, s - 8.0f, 1.0f, color);
}

static void draw_lock_icon(float x, float y, float s, u32 color)
{
    top_ui_draw_frame(x + s * 0.2f, y + s * 0.45f, s * 0.6f, s * 0.45f, color);
    top_ui_draw_rect(x + s * 0.3f, y + s * 0.15f, s * 0.4f, 2.0f, color);
    top_ui_draw_rect(x + s * 0.3f, y + s * 0.15f, 2.0f, s * 0.3f, color);
    top_ui_draw_rect(x + s * 0.7f, y + s * 0.15f, 2.0f, s * 0.3f, color);
}

void top_ui_assets_draw_crosshair(TopCrosshairState state, float cx, float cy,
                                  const TopUiTheme* theme)
{
    u32 color;
    if (!theme)
        theme = top_ui_theme_current();
    color = theme->primary;
    switch (state)
    {
    case TOP_CROSS_INTERACTABLE:
        top_ui_draw_corners(cx - 9.0f, cy - 9.0f, 18.0f, 18.0f,
                            theme->primary, 4.0f);
        break;
    case TOP_CROSS_DOOR:
        draw_door_icon(cx - 5.0f, cy - 8.0f, 10.0f, theme->primary_bright);
        break;
    case TOP_CROSS_ACTOR:
        draw_actor_icon(cx - 6.0f, cy - 8.0f, 12.0f, theme->friendly);
        break;
    case TOP_CROSS_HOSTILE:
        top_ui_draw_line(cx - 7.0f, cy - 7.0f, cx + 7.0f, cy + 7.0f, 2.0f,
                         theme->hostile);
        top_ui_draw_line(cx + 7.0f, cy - 7.0f, cx - 7.0f, cy + 7.0f, 2.0f,
                         theme->hostile);
        break;
    case TOP_CROSS_ITEM:
        draw_item_icon(cx - 6.0f, cy - 6.0f, 12.0f, theme->primary_bright);
        break;
    case TOP_CROSS_TERMINAL:
        draw_terminal_icon(cx - 7.0f, cy - 6.0f, 14.0f, theme->primary_bright);
        break;
    case TOP_CROSS_LOCKED:
        draw_lock_icon(cx - 7.0f, cy - 7.0f, 14.0f, theme->warning);
        break;
    case TOP_CROSS_NEUTRAL:
    default:
        cross_ticks(cx, cy, 5.0f, 5.0f, color);
        top_ui_draw_rect(cx - 1.0f, cy - 1.0f, 2.0f, 2.0f, color);
        break;
    }
}

void top_ui_assets_draw_button(char label, float x, float y, float size,
                               u32 color, u32 bg)
{
    char text[2];
    top_ui_draw_rect(x, y, size, size, bg);
    top_ui_draw_frame(x, y, size, size, color);
    text[0] = label;
    text[1] = 0;
    top_ui_text_draw_center(text, x + size * 0.5f, y + (size - 5.0f) * 0.5f,
                            1, color);
}

void top_ui_assets_draw_marker(u32 kind, float x, float y, float size,
                               u32 color)
{
    switch (kind)
    {
    case TOP_MARKER_DOOR:
        draw_door_icon(x - size * 0.5f, y - size * 0.5f, size, color);
        break;
    case TOP_MARKER_LOCATION:
        top_ui_draw_tri(x, y - size * 0.5f, x + size * 0.5f, y,
                        x, y + size * 0.5f, color);
        top_ui_draw_tri(x, y - size * 0.5f, x - size * 0.5f, y,
                        x, y + size * 0.5f, color);
        break;
    case TOP_MARKER_NPC:
        draw_actor_icon(x - size * 0.5f, y - size * 0.5f, size, color);
        break;
    case TOP_MARKER_LOOT:
        draw_item_icon(x - size * 0.5f, y - size * 0.5f, size, color);
        break;
    case TOP_MARKER_TRANSITION:
        top_ui_draw_frame(x - size * 0.5f, y - size * 0.5f, size, size, color);
        top_ui_draw_line(x - size * 0.3f, y, x + size * 0.3f, y, 1.0f, color);
        break;
    case TOP_MARKER_QUEST:
    default:
        top_ui_draw_line(x, y - size * 0.5f, x + size * 0.5f, y, 1.0f, color);
        top_ui_draw_line(x + size * 0.5f, y, x, y + size * 0.5f, 1.0f, color);
        top_ui_draw_line(x, y + size * 0.5f, x - size * 0.5f, y, 1.0f, color);
        top_ui_draw_line(x - size * 0.5f, y, x, y - size * 0.5f, 1.0f, color);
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
    top_ui_draw_tri(x + size * 0.5f, y, x + size, y + size,
                    x, y + size, color);
    top_ui_draw_rect(x + size * 0.5f - 1.0f, y + size * 0.35f, 2.0f,
                     size * 0.35f, 0x000000FF);
    top_ui_draw_rect(x + size * 0.5f - 1.0f, y + size * 0.78f, 2.0f, 2.0f,
                     0x000000FF);
}

void top_ui_assets_draw_rad(float x, float y, float size, u32 color)
{
    float cx = x + size * 0.5f;
    float cy = y + size * 0.5f;
    top_ui_draw_rect(cx - 1.0f, cy - 1.0f, 2.0f, 2.0f, color);
    top_ui_draw_tri(cx, cy - 1.0f, cx + size * 0.45f, cy - size * 0.2f,
                    cx + size * 0.2f, cy + size * 0.35f, color);
    top_ui_draw_tri(cx, cy - 1.0f, cx - size * 0.45f, cy - size * 0.2f,
                    cx - size * 0.2f, cy + size * 0.35f, color);
}

void top_ui_assets_draw_ammo(float x, float y, float size, u32 color)
{
    top_ui_draw_rect(x, y + size * 0.2f, size * 0.45f, size * 0.8f, color);
    top_ui_draw_tri(x + size * 0.45f, y + size * 0.2f,
                    x + size * 0.9f, y + size * 0.2f,
                    x + size * 0.45f, y, color);
}

void top_ui_assets_draw_health(float x, float y, float size, u32 color)
{
    top_ui_draw_rect(x + size * 0.15f, y + size * 0.25f, size * 0.3f,
                     size * 0.3f, color);
    top_ui_draw_rect(x + size * 0.55f, y + size * 0.25f, size * 0.3f,
                     size * 0.3f, color);
    top_ui_draw_tri(x, y + size * 0.45f, x + size, y + size * 0.45f,
                    x + size * 0.5f, y + size, color);
}

void top_ui_assets_draw_effect(float x, float y, float size, u32 color)
{
    top_ui_draw_frame(x, y, size, size, color);
    top_ui_draw_rect(x + size * 0.35f, y + size * 0.35f, size * 0.3f,
                     size * 0.3f, color);
}
