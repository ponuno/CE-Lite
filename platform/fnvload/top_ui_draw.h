/* Screen-space 2D primitives for the top-screen HUD.
 *
 * On the 3DS the primitives are batched into the existing F3M shader pass
 * (identity projection, constant TEV colour), so no citro2d render target or
 * extra VRAM is required.  On the host build every call is a no-op that still
 * counts quads, which keeps the layout modules testable. */
#ifndef TOP_UI_DRAW_H
#define TOP_UI_DRAW_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

void top_ui_draw_begin(void);
void top_ui_draw_end(void);

void top_ui_draw_rect(float x, float y, float w, float h, u32 rgba);
void top_ui_draw_textured_quad(float x, float y, float w, float h,
                               float u0, float v0, float u1, float v1,
                               u32 rgba);
/* Host preview: select the alpha atlas sampled by textured quads.  The 3DS
 * build ignores this and uses the GPU texture instead. */
void top_ui_draw_set_atlas(const u8* pixels, int width, int height);
#ifdef TOP_UI_PREVIEW
const u32* top_ui_draw_pixels(void);
#endif
void top_ui_draw_tri(float x0, float y0, float x1, float y1,
                     float x2, float y2, u32 rgba);
void top_ui_draw_line(float x0, float y0, float x1, float y1,
                      float thickness, u32 rgba);
void top_ui_draw_frame(float x, float y, float w, float h, u32 rgba);
void top_ui_draw_frame2(float x, float y, float w, float h, u32 rgba);
void top_ui_draw_hline(float x, float y, float w, u32 rgba);
void top_ui_draw_vline(float x, float y, float h, u32 rgba);
void top_ui_draw_corners(float x, float y, float w, float h, u32 rgba,
                         float len);
void top_ui_draw_bar(float x, float y, float w, float h, float frac,
                     u32 fill, u32 bg);
void top_ui_draw_segbar(float x, float y, float w, float h, int segments,
                        float frac, u32 fill, u32 bg);

void top_ui_draw_metrics_reset(void);
u32 top_ui_draw_quads(void);
u32 top_ui_draw_glyphs(void);
void top_ui_draw_note_text(int glyphs);

#ifdef __cplusplus
}
#endif

#endif
