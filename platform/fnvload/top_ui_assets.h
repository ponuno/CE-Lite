/* Procedural top-screen HUD icons.
 *
 * The converted original atlas is described by top_ui_assets.manifest.  Until
 * that atlas is generated, every icon is drawn from solid rectangles and
 * triangles so the HUD has no texture-memory cost and scales cleanly at the
 * native 400x240 resolution. */
#ifndef TOP_UI_ASSETS_H
#define TOP_UI_ASSETS_H

#include "pipboy_types.h"
#include "top_ui_crosshair.h"
#include "top_ui_theme.h"

#ifdef __cplusplus
extern "C" {
#endif

void top_ui_assets_draw_crosshair(TopCrosshairState state, float cx, float cy,
                                  const TopUiTheme* theme);
void top_ui_assets_draw_button(char label, float x, float y, float size,
                               u32 color, u32 bg);
void top_ui_assets_draw_marker(u32 kind, float x, float y, float size,
                               u32 color);
void top_ui_assets_draw_arrow(int direction, float x, float y, float size,
                              u32 color);
void top_ui_assets_draw_warning(float x, float y, float size, u32 color);
void top_ui_assets_draw_rad(float x, float y, float size, u32 color);
void top_ui_assets_draw_ammo(float x, float y, float size, u32 color);
void top_ui_assets_draw_health(float x, float y, float size, u32 color);
void top_ui_assets_draw_effect(float x, float y, float size, u32 color);

#ifdef __cplusplus
}
#endif

#endif
