/* Screen-space 2D primitives for the top-screen HUD.
 *
 * The 3D pass already owns the top render target.  This module appends quads
 * to the F3M UI batch (render_f3m.c), which reuses the world shader with
 * identity matrices and a constant TEV colour.  Nothing is allocated here. */

#include <math.h>
#include <stddef.h>

#include "top_ui_draw.h"
#include "top_ui_types.h"

#ifdef __3DS__
#include <3ds.h>
#include "render_f3m.h"
#endif

static u32 s_quads;
static u32 s_glyphs;

#ifdef __3DS__
static float ndc_x(float x)
{
    return (x / (float)TOP_UI_SCREEN_W) * 2.0f - 1.0f;
}

static float ndc_y(float y)
{
    return 1.0f - (y / (float)TOP_UI_SCREEN_H) * 2.0f;
}
#endif

void top_ui_draw_begin(void)
{
    s_quads = 0;
    s_glyphs = 0;
#ifdef __3DS__
    f3m_ui_begin();
#endif
}

void top_ui_draw_end(void)
{
#ifdef __3DS__
    f3m_ui_end();
#endif
}

void top_ui_draw_rect(float x, float y, float w, float h, u32 rgba)
{
    float x0 = x, y0 = y, x1 = x + w, y1 = y + h;
    if (w <= 0.0f || h <= 0.0f)
        return;
    if (x1 <= 0.0f || y1 <= 0.0f ||
        x0 >= (float)TOP_UI_SCREEN_W || y0 >= (float)TOP_UI_SCREEN_H)
        return;
    if (x0 < 0.0f) x0 = 0.0f;
    if (y0 < 0.0f) y0 = 0.0f;
    if (x1 > (float)TOP_UI_SCREEN_W) x1 = (float)TOP_UI_SCREEN_W;
    if (y1 > (float)TOP_UI_SCREEN_H) y1 = (float)TOP_UI_SCREEN_H;
    if (x1 <= x0 || y1 <= y0)
        return;
    ++s_quads;
#ifdef __3DS__
    f3m_ui_quad(ndc_x(x0), ndc_y(y0), ndc_x(x1), ndc_y(y1), rgba);
#else
    (void)rgba;
#endif
}

void top_ui_draw_tri(float x0, float y0, float x1, float y1,
                     float x2, float y2, u32 rgba)
{
    /* Small HUD triangles are placed fully on-screen; reject the rest rather
     * than clipping three edges. */
    if ((x0 < 0.0f && x1 < 0.0f && x2 < 0.0f) ||
        (y0 < 0.0f && y1 < 0.0f && y2 < 0.0f) ||
        (x0 > (float)TOP_UI_SCREEN_W && x1 > (float)TOP_UI_SCREEN_W &&
         x2 > (float)TOP_UI_SCREEN_W) ||
        (y0 > (float)TOP_UI_SCREEN_H && y1 > (float)TOP_UI_SCREEN_H &&
         y2 > (float)TOP_UI_SCREEN_H))
        return;
    ++s_quads;
#ifdef __3DS__
    f3m_ui_tri(ndc_x(x0), ndc_y(y0), ndc_x(x1), ndc_y(y1),
               ndc_x(x2), ndc_y(y2), rgba);
#else
    (void)rgba;
#endif
}

void top_ui_draw_line(float x0, float y0, float x1, float y1,
                      float thickness, u32 rgba)
{
    float dx = x1 - x0;
    float dy = y1 - y0;
    float len = dx * dx + dy * dy;
    float nx, ny;
    if (thickness <= 0.0f)
        return;
    if (len < 0.0001f)
    {
        top_ui_draw_rect(x0, y0, thickness, thickness, rgba);
        return;
    }
    len = sqrtf(len);
    nx = -dy / len * thickness * 0.5f;
    ny = dx / len * thickness * 0.5f;
    top_ui_draw_tri(x0 + nx, y0 + ny, x1 + nx, y1 + ny, x1 - nx, y1 - ny,
                    rgba);
    top_ui_draw_tri(x0 + nx, y0 + ny, x1 - nx, y1 - ny, x0 - nx, y0 - ny,
                    rgba);
}

void top_ui_draw_frame(float x, float y, float w, float h, u32 rgba)
{
    top_ui_draw_rect(x, y, w, 1.0f, rgba);
    top_ui_draw_rect(x, y + h - 1.0f, w, 1.0f, rgba);
    top_ui_draw_rect(x, y + 1.0f, 1.0f, h - 2.0f, rgba);
    top_ui_draw_rect(x + w - 1.0f, y + 1.0f, 1.0f, h - 2.0f, rgba);
}

void top_ui_draw_frame2(float x, float y, float w, float h, u32 rgba)
{
    top_ui_draw_rect(x, y, w, 2.0f, rgba);
    top_ui_draw_rect(x, y + h - 2.0f, w, 2.0f, rgba);
    top_ui_draw_rect(x, y + 2.0f, 2.0f, h - 4.0f, rgba);
    top_ui_draw_rect(x + w - 2.0f, y + 2.0f, 2.0f, h - 4.0f, rgba);
}

void top_ui_draw_hline(float x, float y, float w, u32 rgba)
{
    top_ui_draw_rect(x, y, w, 1.0f, rgba);
}

void top_ui_draw_vline(float x, float y, float h, u32 rgba)
{
    top_ui_draw_rect(x, y, 1.0f, h, rgba);
}

void top_ui_draw_corners(float x, float y, float w, float h, u32 rgba,
                         float len)
{
    if (len <= 0.0f)
        return;
    if (len > w * 0.5f) len = w * 0.5f;
    if (len > h * 0.5f) len = h * 0.5f;
    top_ui_draw_rect(x, y, len, 1.0f, rgba);
    top_ui_draw_rect(x, y, 1.0f, len, rgba);
    top_ui_draw_rect(x + w - len, y, len, 1.0f, rgba);
    top_ui_draw_rect(x + w - 1.0f, y, 1.0f, len, rgba);
    top_ui_draw_rect(x, y + h - 1.0f, len, 1.0f, rgba);
    top_ui_draw_rect(x, y + h - len, 1.0f, len, rgba);
    top_ui_draw_rect(x + w - len, y + h - 1.0f, len, 1.0f, rgba);
    top_ui_draw_rect(x + w - 1.0f, y + h - len, 1.0f, len, rgba);
}

void top_ui_draw_bar(float x, float y, float w, float h, float frac,
                     u32 fill, u32 bg)
{
    float fw;
    if (frac < 0.0f) frac = 0.0f;
    if (frac > 1.0f) frac = 1.0f;
    top_ui_draw_rect(x, y, w, h, bg);
    fw = (w - 2.0f) * frac;
    if (fw > 0.0f)
        top_ui_draw_rect(x + 1.0f, y + 1.0f, fw, h - 2.0f, fill);
}

void top_ui_draw_segbar(float x, float y, float w, float h, int segments,
                        float frac, u32 fill, u32 bg)
{
    int i, lit;
    float seg_w, gap = 1.0f;
    if (segments <= 0)
        return;
    if (frac < 0.0f) frac = 0.0f;
    if (frac > 1.0f) frac = 1.0f;
    seg_w = (w - gap * (float)(segments - 1)) / (float)segments;
    if (seg_w < 1.0f)
        seg_w = 1.0f;
    lit = (int)(frac * (float)segments + 0.5f);
    for (i = 0; i < segments; ++i)
    {
        float sx = x + (seg_w + gap) * (float)i;
        top_ui_draw_rect(sx, y, seg_w, h, i < lit ? fill : bg);
    }
}

void top_ui_draw_metrics_reset(void)
{
    s_quads = 0;
    s_glyphs = 0;
}

u32 top_ui_draw_quads(void)
{
    return s_quads;
}

void top_ui_draw_note_text(int glyphs)
{
    if (glyphs > 0)
        s_glyphs += (u32)glyphs;
}

u32 top_ui_draw_glyphs(void)
{
    return s_glyphs;
}
