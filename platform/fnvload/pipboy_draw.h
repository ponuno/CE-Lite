/* 2D drawing primitives for the Pip-Boy lower screen.
 *
 * The UI is rasterised directly into the linear BGR8 bottom framebuffer with
 * solid rectangles and lines.  The renderer needs no GPU state, no texture
 * memory and no VRAM render target. */
#ifndef PIPBOY_DRAW_H
#define PIPBOY_DRAW_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Bind the linear BGR8 bottom framebuffer for one frame. */
void pipboy_draw_begin(u8* framebuffer);
void pipboy_draw_end(void);
/* Fill the whole framebuffer with an opaque colour. */
void pipboy_draw_clear(u32 color);

void pipboy_draw_rect(float x, float y, float w, float h, u32 color);
void pipboy_draw_frame(float x, float y, float w, float h, u32 color);
void pipboy_draw_frame2(float x, float y, float w, float h, u32 color);
void pipboy_draw_hline(float x, float y, float w, u32 color);
void pipboy_draw_vline(float x, float y, float h, u32 color);
void pipboy_draw_corners(float x, float y, float w, float h, u32 color,
                         float len);
void pipboy_draw_bar(float x, float y, float w, float h, float frac,
                     u32 fill, u32 bg);
void pipboy_draw_segbar(float x, float y, float w, float h, int segments,
                        float frac, u32 fill, u32 bg);
void pipboy_draw_scanlines(u32 color);
void pipboy_draw_focus(float x, float y, float w, float h, u32 color);
void pipboy_draw_grid(float x, float y, float w, float h, int step,
                      u32 color);
/* Blit an 8-bit alpha mask (font glyph / UI icon), tinted with color. */
void pipboy_draw_alpha(const u8* src, int sw, int sh, int stride,
                       float x, float y, float dw, float dh, u32 color,
                       u8 alpha);

u32 pipboy_draw_mix(u32 a, u32 b, float t);
u32 pipboy_draw_dim(u32 color, float factor);

u32 pipboy_draw_rect_count(void);
u32 pipboy_draw_glyph_count(void);
void pipboy_draw_note_glyphs(int n);
void pipboy_draw_metrics_reset(void);

#ifdef __cplusplus
}
#endif

#endif
