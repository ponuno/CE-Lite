/* 2D drawing primitives for the Pip-Boy lower screen.
 *
 * The lower screen is rendered directly into the 3DS BGR8 framebuffer in
 * linear memory.  citro2d's C2D_CreateScreenTarget() would allocate a
 * 240x320 RGBA8 colour buffer plus a depth buffer in VRAM (~450 KiB), which
 * the stage-5 world does not have left.  The UI only needs solid rectangles,
 * so a tiny software rasteriser is both cheaper and deterministic.
 *
 * The framebuffer is stored rotated: logical (x,y) is at
 *   fb[(x * 240 + (239 - y)) * 3]
 * with bytes B,G,R.  All UI colours are 0xRRGGBBAA; alpha < 255 blends with
 * the destination (used by scanlines and the flicker overlay).
 *
 * No allocation happens here. */
#include <stddef.h>
#include <stdint.h>

#include "pipboy_draw.h"

#define PB_FB_W 240
#define PB_FB_H 320
#define PB_FB_BPP 3
#define PB_SCREEN_W 320
#define PB_SCREEN_H 240

static u8* s_fb;
static u32 s_rects;
static u32 s_glyphs;

/* Fill ``n`` consecutive BGR8 pixels with one colour.
 *
 * The framebuffer is 3 bytes per pixel, so a naive fill issues three byte
 * stores per pixel.  Four pixels are exactly twelve bytes, which is three
 * aligned words, so the bulk of a run can be written with three word stores
 * per four pixels -- a quarter of the stores.  The leading pixels up to a
 * 4-byte boundary and the trailing remainder are written byte-wise.
 *
 * The word pattern for four pixels (B,G,R repeated) is:
 *   w0 = B G R B   w1 = G R B G   w2 = R B G R
 */
static void fill_run(u8* p, int n, u8 b, u8 g, u8 r)
{
    u32 w0, w1, w2;
    if (n <= 0)
        return;
    while (n > 0 && ((uintptr_t)p & 3u) != 0u)
    {
        p[0] = b;
        p[1] = g;
        p[2] = r;
        p += 3;
        --n;
    }
    w0 = (u32)b | ((u32)g << 8) | ((u32)r << 16) | ((u32)b << 24);
    w1 = (u32)g | ((u32)r << 8) | ((u32)b << 16) | ((u32)g << 24);
    w2 = (u32)r | ((u32)b << 8) | ((u32)g << 16) | ((u32)r << 24);
    while (n >= 4)
    {
        ((u32*)p)[0] = w0;
        ((u32*)p)[1] = w1;
        ((u32*)p)[2] = w2;
        p += 12;
        n -= 4;
    }
    while (n > 0)
    {
        p[0] = b;
        p[1] = g;
        p[2] = r;
        p += 3;
        --n;
    }
}

void pipboy_draw_begin(u8* framebuffer)
{
    s_fb = framebuffer;
}

void pipboy_draw_end(void)
{
    s_fb = NULL;
}

void pipboy_draw_clear(u32 color)
{
    u8 r, g, b;
    if (!s_fb)
        return;
    r = (u8)((color >> 24) & 0xFF);
    g = (u8)((color >> 16) & 0xFF);
    b = (u8)((color >> 8) & 0xFF);
    fill_run(s_fb, PB_FB_W * PB_FB_H, b, g, r);
}

void pipboy_draw_rect(float x, float y, float w, float h, u32 color)
{
    int x0, y0, x1, y1, lx, c, c0, c1;
    u8 r, g, b, a;
    if (!s_fb || w <= 0.0f || h <= 0.0f)
        return;
    x0 = (int)x;
    y0 = (int)y;
    x1 = (int)(x + w);
    y1 = (int)(y + h);
    if (x0 < 0) x0 = 0;
    if (y0 < 0) y0 = 0;
    if (x1 > PB_SCREEN_W) x1 = PB_SCREEN_W;
    if (y1 > PB_SCREEN_H) y1 = PB_SCREEN_H;
    if (x0 >= x1 || y0 >= y1)
        return;
    r = (u8)((color >> 24) & 0xFF);
    g = (u8)((color >> 16) & 0xFF);
    b = (u8)((color >> 8) & 0xFF);
    a = (u8)(color & 0xFF);
    c0 = PB_FB_W - y1;
    c1 = PB_FB_W - y0;
    if (a == 255)
    {
        /* Opaque: the alpha test is loop-invariant, so hoist it out and let
         * fill_run use word stores.  This is the common case -- panels,
         * frames, bars and scanlines are all fully opaque. */
        for (lx = x0; lx < x1; ++lx)
            fill_run(s_fb + (size_t)lx * PB_FB_W * PB_FB_BPP +
                         (size_t)c0 * PB_FB_BPP,
                     c1 - c0, b, g, r);
    }
    else if (a != 0)
    {
        u32 ia = 255u - a;
        for (lx = x0; lx < x1; ++lx)
        {
            u8* base = s_fb + (size_t)lx * PB_FB_W * PB_FB_BPP;
            for (c = c0; c < c1; ++c)
            {
                u8* p = base + (size_t)c * PB_FB_BPP;
                p[0] = (u8)((b * a + p[0] * ia) / 255u);
                p[1] = (u8)((g * a + p[1] * ia) / 255u);
                p[2] = (u8)((r * a + p[2] * ia) / 255u);
            }
        }
    }
    ++s_rects;
}

void pipboy_draw_frame(float x, float y, float w, float h, u32 color)
{
    pipboy_draw_rect(x, y, w, 1.0f, color);
    pipboy_draw_rect(x, y + h - 1.0f, w, 1.0f, color);
    pipboy_draw_rect(x, y + 1.0f, 1.0f, h - 2.0f, color);
    pipboy_draw_rect(x + w - 1.0f, y + 1.0f, 1.0f, h - 2.0f, color);
}

void pipboy_draw_frame2(float x, float y, float w, float h, u32 color)
{
    pipboy_draw_rect(x, y, w, 2.0f, color);
    pipboy_draw_rect(x, y + h - 2.0f, w, 2.0f, color);
    pipboy_draw_rect(x, y + 2.0f, 2.0f, h - 4.0f, color);
    pipboy_draw_rect(x + w - 2.0f, y + 2.0f, 2.0f, h - 4.0f, color);
}

void pipboy_draw_hline(float x, float y, float w, u32 color)
{
    pipboy_draw_rect(x, y, w, 1.0f, color);
}

void pipboy_draw_vline(float x, float y, float h, u32 color)
{
    pipboy_draw_rect(x, y, 1.0f, h, color);
}

void pipboy_draw_corners(float x, float y, float w, float h, u32 color,
                         float len)
{
    if (len <= 0.0f)
        return;
    if (len > w * 0.5f) len = w * 0.5f;
    if (len > h * 0.5f) len = h * 0.5f;
    pipboy_draw_rect(x, y, len, 1.0f, color);
    pipboy_draw_rect(x, y, 1.0f, len, color);
    pipboy_draw_rect(x + w - len, y, len, 1.0f, color);
    pipboy_draw_rect(x + w - 1.0f, y, 1.0f, len, color);
    pipboy_draw_rect(x, y + h - 1.0f, len, 1.0f, color);
    pipboy_draw_rect(x, y + h - len, 1.0f, len, color);
    pipboy_draw_rect(x + w - len, y + h - 1.0f, len, 1.0f, color);
    pipboy_draw_rect(x + w - 1.0f, y + h - len, 1.0f, len, color);
}

void pipboy_draw_bar(float x, float y, float w, float h, float frac,
                     u32 fill, u32 bg)
{
    float fw;
    if (frac < 0.0f) frac = 0.0f;
    if (frac > 1.0f) frac = 1.0f;
    pipboy_draw_rect(x, y, w, h, bg);
    fw = (w - 2.0f) * frac;
    if (fw > 0.0f)
        pipboy_draw_rect(x + 1.0f, y + 1.0f, fw, h - 2.0f, fill);
}

void pipboy_draw_segbar(float x, float y, float w, float h, int segments,
                        float frac, u32 fill, u32 bg)
{
    int i, lit;
    float seg_w, gap = 1.0f;
    if (segments <= 0)
        return;
    if (frac < 0.0f) frac = 0.0f;
    if (frac > 1.0f) frac = 1.0f;
    seg_w = (w - gap * (segments - 1)) / (float)segments;
    if (seg_w < 1.0f)
        seg_w = 1.0f;
    lit = (int)(frac * (float)segments + 0.5f);
    for (i = 0; i < segments; ++i)
    {
        float sx = x + (seg_w + gap) * (float)i;
        pipboy_draw_rect(sx, y, seg_w, h, i < lit ? fill : bg);
    }
}

void pipboy_draw_scanlines(u32 color)
{
    int y;
    for (y = 0; y < PB_SCREEN_H; y += 2)
        pipboy_draw_rect(0.0f, (float)y, (float)PB_SCREEN_W, 1.0f, color);
}

void pipboy_draw_focus(float x, float y, float w, float h, u32 color)
{
    float len = 6.0f;
    pipboy_draw_rect(x - 2.0f, y - 2.0f, len, 2.0f, color);
    pipboy_draw_rect(x - 2.0f, y - 2.0f, 2.0f, len, color);
    pipboy_draw_rect(x + w - len + 2.0f, y - 2.0f, len, 2.0f, color);
    pipboy_draw_rect(x + w, y - 2.0f, 2.0f, len, color);
    pipboy_draw_rect(x - 2.0f, y + h, len, 2.0f, color);
    pipboy_draw_rect(x - 2.0f, y + h - len + 2.0f, 2.0f, len, color);
    pipboy_draw_rect(x + w - len + 2.0f, y + h, len, 2.0f, color);
    pipboy_draw_rect(x + w, y + h - len + 2.0f, 2.0f, len, color);
}

void pipboy_draw_grid(float x, float y, float w, float h, int step,
                      u32 color)
{
    int i;
    if (step <= 0)
        return;
    for (i = step; i < (int)w; i += step)
        pipboy_draw_rect(x + (float)i, y, 1.0f, h, color);
    for (i = step; i < (int)h; i += step)
        pipboy_draw_rect(x, y + (float)i, w, 1.0f, color);
}

void pipboy_draw_alpha(const u8* src, int sw, int sh, int stride,
                       float x, float y, float dw, float dh, u32 color,
                       u8 alpha)
{
    int dx0, dy0, dx1, dy1, px, py;
    u8 cr, cg, cb;
    if (!s_fb || !src || sw <= 0 || sh <= 0 || dw <= 0.0f || dh <= 0.0f)
        return;
    dx0 = (int)(x + 0.5f);
    dy0 = (int)(y + 0.5f);
    dx1 = (int)(x + dw + 0.5f);
    dy1 = (int)(y + dh + 0.5f);
    if (dx0 < 0) dx0 = 0;
    if (dy0 < 0) dy0 = 0;
    if (dx1 > PB_SCREEN_W) dx1 = PB_SCREEN_W;
    if (dy1 > PB_SCREEN_H) dy1 = PB_SCREEN_H;
    if (dx0 >= dx1 || dy0 >= dy1)
        return;
    cr = (u8)((color >> 24) & 0xFF);
    cg = (u8)((color >> 16) & 0xFF);
    cb = (u8)((color >> 8) & 0xFF);
    {
        int dw = dx1 - dx0;
        int dh = dy1 - dy0;
        /* Unscaled glyphs are the common case: the source and destination
         * widths match, so the per-pixel source index is just an offset and
         * the integer division can be skipped entirely.  ARMv6K has no
         * hardware divide, so this was the dominant cost of a glyph. */
        int unscaled = (dw == sw);
        for (py = dy0; py < dy1; ++py)
        {
            int sy = (py - dy0) * sh / dh;
            int row = PB_FB_W - 1 - py;
            const u8* srow;
            u8* p;
            if (sy < 0) sy = 0;
            if (sy >= sh) sy = sh - 1;
            srow = src + (size_t)sy * (size_t)stride;
            p = s_fb + ((size_t)dx0 * PB_FB_W + (size_t)row) * PB_FB_BPP;
            for (px = dx0; px < dx1; ++px)
            {
                int sx = unscaled ? (px - dx0) : (px - dx0) * sw / dw;
                u32 a;
                if (sx >= sw) sx = sw - 1;
                a = (u32)srow[sx] * alpha / 255u;
                if (a != 0)
                {
                    if (a >= 255)
                    {
                        p[0] = cb; p[1] = cg; p[2] = cr;
                    }
                    else
                    {
                        u32 ia = 255u - a;
                        p[0] = (u8)((cb * a + p[0] * ia) / 255u);
                        p[1] = (u8)((cg * a + p[1] * ia) / 255u);
                        p[2] = (u8)((cr * a + p[2] * ia) / 255u);
                    }
                }
                p += PB_FB_W * PB_FB_BPP;
            }
        }
    }
    ++s_rects;
}

u32 pipboy_draw_mix(u32 a, u32 b, float t)
{
    u32 ar = (a >> 24) & 0xFF, ag = (a >> 16) & 0xFF;
    u32 ab = (a >> 8) & 0xFF, aa = a & 0xFF;
    u32 br = (b >> 24) & 0xFF, bg = (b >> 16) & 0xFF;
    u32 bb = (b >> 8) & 0xFF, ba = b & 0xFF;
    u32 r, g, bl, al;
    if (t < 0.0f) t = 0.0f;
    if (t > 1.0f) t = 1.0f;
    r = (u32)((float)ar + ((float)br - (float)ar) * t);
    g = (u32)((float)ag + ((float)bg - (float)ag) * t);
    bl = (u32)((float)ab + ((float)bb - (float)ab) * t);
    al = (u32)((float)aa + ((float)ba - (float)aa) * t);
    return (r << 24) | (g << 16) | (bl << 8) | al;
}

u32 pipboy_draw_dim(u32 color, float factor)
{
    u32 r = (color >> 24) & 0xFF;
    u32 g = (color >> 16) & 0xFF;
    u32 b = (color >> 8) & 0xFF;
    u32 a = color & 0xFF;
    if (factor < 0.0f) factor = 0.0f;
    if (factor > 1.0f) factor = 1.0f;
    r = (u32)((float)r * factor);
    g = (u32)((float)g * factor);
    b = (u32)((float)b * factor);
    return (r << 24) | (g << 16) | (b << 8) | a;
}

u32 pipboy_draw_rect_count(void)
{
    return s_rects;
}

u32 pipboy_draw_glyph_count(void)
{
    return s_glyphs;
}

void pipboy_draw_note_glyphs(int n)
{
    if (n > 0)
        s_glyphs += (u32)n;
}

void pipboy_draw_metrics_reset(void)
{
    s_rects = 0;
    s_glyphs = 0;
}
