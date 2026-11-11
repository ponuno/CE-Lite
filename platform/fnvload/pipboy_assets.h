/* Small procedural status icons for the Pip-Boy.
 *
 * No atlas or image files: each icon is a handful of solid rectangles, so the
 * whole set costs no texture memory and scales cleanly at native resolution. */
#ifndef PIPBOY_ASSETS_H
#define PIPBOY_ASSETS_H

#include "pipboy_types.h"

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

#ifdef __cplusplus
}
#endif

#endif
