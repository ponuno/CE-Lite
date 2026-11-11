/* Status icons for the Pip-Boy.
 *
 * Most glyphs come from the original game atlases (ui_icon_data.c); a few
 * utility marks remain procedural because they were SWF vectors. */
#ifndef PIPBOY_ASSETS_H
#define PIPBOY_ASSETS_H

#include "pipboy_types.h"
#include "ui_assets.h"

#ifdef __cplusplus
extern "C" {
#endif

enum
{
    PIPBOY_ICON_HEALTH = 0,
    PIPBOY_ICON_AMMO,
    PIPBOY_ICON_RAD,
    PIPBOY_ICON_GEAR,
    PIPBOY_ICON_ARROW_UP,
    PIPBOY_ICON_ARROW_DOWN,
    PIPBOY_ICON_ARROW_LEFT,
    PIPBOY_ICON_ARROW_RIGHT,
    PIPBOY_ICON_CHECK,
    PIPBOY_ICON_STAR,
    PIPBOY_ICON_WARNING,
    PIPBOY_ICON_DOOR,
    PIPBOY_ICON_PLAYER,
    PIPBOY_ICON_MAP,
    PIPBOY_ICON_QUEST,
    PIPBOY_ICON_ITEM,
    PIPBOY_ICON_CLOSE,
    PIPBOY_ICON_COUNT
};

/* bg is used for cut-outs (gear centre, door knob). */
void pipboy_icon_draw(int icon, float x, float y, float size, u32 color,
                      u32 bg);
/* Draw a specific original icon (Pip-Boy stat/category/marker). */
void pipboy_icon_draw_atlas(UiIconId id, float x, float y, float size,
                            u32 color);

#ifdef __cplusplus
}
#endif

#endif
