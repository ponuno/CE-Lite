/* 3DS texture objects for the UI atlases.
 *
 * On the host these functions are not linked; the software Pip-Boy renderer
 * samples the same alpha bytes directly. */
#ifndef UI_TEXTURES_H
#define UI_TEXTURES_H

#include "ui_assets.h"

#ifdef __cplusplus
extern "C" {
#endif

#ifdef __3DS__
bool ui_textures_init(void);
void ui_textures_shutdown(void);
void ui_textures_bind_font(const UiFont* font);
void ui_textures_bind_icons(void);
void ui_textures_bind_compass(void);
/* Full-image UV rectangle of the bound atlas, used by the 2D batch. */
void ui_textures_font_uv(float* left, float* top, float* right,
                         float* bottom);
void ui_textures_icon_uv(float* left, float* top, float* right,
                         float* bottom);
void ui_textures_compass_uv(float* left, float* top, float* right,
                            float* bottom);
#endif

#ifdef __cplusplus
}
#endif

#endif
