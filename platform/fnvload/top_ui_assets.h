/* Original New Vegas HUD artwork (see ui_assets.h). */
#ifndef TOP_UI_ASSETS_H
#define TOP_UI_ASSETS_H

#include "pipboy_types.h"
#include "top_ui_crosshair.h"
#include "top_ui_theme.h"
#include "ui_assets.h"

#ifdef __cplusplus
extern "C" {
#endif

void top_ui_assets_draw_icon(UiIconId id, float x, float y, float w, float h,
                             u32 color);
void top_ui_assets_draw_compass(float cx, float y, float w, float h,
                                float heading);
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
