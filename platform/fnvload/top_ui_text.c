/* Bitmap text for the top-screen HUD.
 *
 * Uses the original Monofonto Large atlas (pre-scaled to the 3DS screen) with
 * an 8-bit alpha texture.  Each glyph is one textured quad; the TEV stage
 * keeps the current HUD colour and takes coverage from the atlas.  The host
 * unit tests link the same metrics but do not touch the GPU. */

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "top_ui_text.h"
#include "top_ui_draw.h"
#include "top_ui_types.h"
#include "ui_assets.h"

#ifdef __3DS__
#include "ui_textures.h"
#endif

int top_ui_text_width(const char* text, int scale)
{
    int w;
    if (!text || scale <= 0)
        return 0;
    w = ui_font_text_width(&ui_font_monofonto, text);
    return w * scale;
}

int top_ui_text_line_height(int scale)
{
    if (scale <= 0)
        scale = 1;
    return (int)ui_font_monofonto.line_height * scale;
}

static void glyph_uv(const UiGlyph* glyph, float* u0, float* v0,
                     float* u1, float* v1)
{
    const UiFont* font = &ui_font_monofonto;
    float left = 0.0f, top = 0.0f, right = 1.0f, bottom = 1.0f;
    float fw = (float)font->width;
    float fh = (float)font->height;
#ifdef __3DS__
    ui_textures_font_uv(&left, &top, &right, &bottom);
#endif
    *u0 = left + (right - left) * ((float)glyph->x / fw);
    *v0 = top + (bottom - top) * ((float)glyph->y / fh);
    *u1 = left + (right - left) * ((float)(glyph->x + glyph->w) / fw);
    *v1 = top + (bottom - top) * ((float)(glyph->y + glyph->h) / fh);
}

static int draw_text(const char* text, float x, float y, int scale, u32 color)
{
    const UiFont* font = &ui_font_monofonto;
    int glyphs = 0;
    float pen = x;
    if (!text || scale <= 0)
        return 0;
#ifdef __3DS__
    ui_textures_bind_font(font);
#elif defined(TOP_UI_PREVIEW)
    top_ui_draw_set_atlas(font->pixels, font->width, font->height);
#endif
    while (*text)
    {
        const UiGlyph* g = ui_font_glyph(font, *text);
        if (g && g->w)
        {
            float u0, v0, u1, v1;
            glyph_uv(g, &u0, &v0, &u1, &v1);
            top_ui_draw_textured_quad(pen,
                                      y + (float)(ui_font_monofonto.baseline +
                                                  g->bearing) * scale,
                                      (float)g->w * scale,
                                      (float)g->h * scale,
                                      u0, v0, u1, v1, color);
            ++glyphs;
        }
        pen += (float)(g ? g->advance : 0) * scale;
        ++text;
    }
    top_ui_draw_note_text(glyphs);
    return (int)(pen - x);
}

int top_ui_text_draw(const char* text, float x, float y, int scale, u32 color)
{
    return draw_text(text, x, y, scale, color);
}

int top_ui_text_draw_right(const char* text, float x_right, float y, int scale,
                           u32 color)
{
    int w = top_ui_text_width(text, scale);
    if (w > 0)
        w -= scale;
    return draw_text(text, x_right - (float)w, y, scale, color);
}

int top_ui_text_draw_center(const char* text, float cx, float y, int scale,
                            u32 color)
{
    int w = top_ui_text_width(text, scale);
    if (w > 0)
        w -= scale;
    return draw_text(text, cx - (float)w * 0.5f, y, scale, color);
}

int top_ui_text_draw_clip(const char* text, float x, float y, int scale,
                          u32 color, float max_w)
{
    int i, glyphs = 0, fit, draw_n;
    float cx = x;
    bool truncated;
    if (!text || scale <= 0 || max_w <= 0.0f)
        return 0;
    fit = 0;
    {
        float w = 0.0f;
        while (text[fit] && w + (float)ui_font_advance(&ui_font_monofonto,
                                                       text[fit]) * scale <= max_w)
        {
            w += (float)ui_font_advance(&ui_font_monofonto, text[fit]) * scale;
            ++fit;
        }
    }
    if (fit <= 0)
        return 0;
    truncated = text[fit] != 0;
    draw_n = truncated && fit >= 3 ? fit - 2 : fit;
#ifdef __3DS__
    ui_textures_bind_font(&ui_font_monofonto);
#elif defined(TOP_UI_PREVIEW)
    top_ui_draw_set_atlas(ui_font_monofonto.pixels, ui_font_monofonto.width,
                          ui_font_monofonto.height);
#endif
    for (i = 0; text[i] && i < draw_n; ++i)
    {
        const UiGlyph* g = ui_font_glyph(&ui_font_monofonto, text[i]);
        if (g && g->w)
        {
            float u0, v0, u1, v1;
            glyph_uv(g, &u0, &v0, &u1, &v1);
            top_ui_draw_textured_quad(cx,
                                      y + (float)(ui_font_monofonto.baseline +
                                                  g->bearing) * scale,
                                      (float)g->w * scale,
                                      (float)g->h * scale,
                                      u0, v0, u1, v1, color);
            ++glyphs;
        }
        cx += (float)(g ? g->advance : 0) * scale;
    }
    if (truncated && fit >= 3)
    {
        const UiGlyph* dot = ui_font_glyph(&ui_font_monofonto, '.');
        int k;
        for (k = 0; k < 2 && dot && dot->w; ++k)
        {
            float u0, v0, u1, v1;
            glyph_uv(dot, &u0, &v0, &u1, &v1);
            top_ui_draw_textured_quad(cx,
                                      y + (float)(ui_font_monofonto.baseline +
                                                  dot->bearing) * scale,
                                      (float)dot->w * scale,
                                      (float)dot->h * scale,
                                      u0, v0, u1, v1, color);
            cx += (float)dot->advance * scale;
            ++glyphs;
        }
    }
    top_ui_draw_note_text(glyphs);
    return (int)(cx - x);
}

int top_ui_text_drawf(float x, float y, int scale, u32 color,
                      const char* fmt, ...)
{
    char buf[160];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    return draw_text(buf, x, y, scale, color);
}

int top_ui_text_wrap(const char* text, float max_w, int scale, char* out,
                     size_t out_size, int max_lines)
{
    int line = 0;
    size_t used = 0;
    int i = 0;
    int chars_per_line;
    if (!text || !out || out_size == 0 || max_lines <= 0 || scale <= 0)
        return 0;
    out[0] = 0;
    chars_per_line = (int)(max_w / (float)(ui_font_advance(
        &ui_font_monofonto, 'A') * scale));
    if (chars_per_line < 1)
        chars_per_line = 1;
    while (text[i] && line < max_lines)
    {
        int line_len = 0;
        while (text[i] == ' ')
            ++i;
        if (!text[i])
            break;
        if (line > 0)
        {
            if (used + 1 >= out_size)
                break;
            out[used++] = '\n';
        }
        while (text[i] && text[i] != ' ' && line_len < chars_per_line)
        {
            if (used + 1 >= out_size)
                break;
            out[used++] = text[i++];
            ++line_len;
        }
        if (text[i] && text[i] != ' ' && line_len >= chars_per_line)
        {
            ++line;
            continue;
        }
        while (text[i] && line_len < chars_per_line)
        {
            int word_start = i;
            int word_len = 0;
            int j;
            while (text[word_start] == ' ')
                ++word_start;
            j = word_start;
            while (text[j] && text[j] != ' ')
            {
                ++word_len;
                ++j;
            }
            if (word_len == 0)
                break;
            if (line_len + 1 + word_len > chars_per_line)
                break;
            if (used + 2 >= out_size)
                break;
            out[used++] = ' ';
            ++line_len;
            for (j = 0; j < word_len && used + 1 < out_size; ++j)
                out[used++] = text[word_start + j];
            line_len += word_len;
            i = word_start + word_len;
        }
        ++line;
    }
    out[used] = 0;
    return line;
}

int top_ui_text_draw_wrapped(const char* text, float x, float y, float max_w,
                             int max_lines, int scale, u32 color)
{
    char lines[TOP_UI_DIALOGUE_LINES * 2][160];
    char packed[640];
    int n, i;
    const char* p;
    if (max_lines <= 0)
        return 0;
    if (max_lines > (int)(sizeof lines / sizeof lines[0]))
        max_lines = (int)(sizeof lines / sizeof lines[0]);
    n = top_ui_text_wrap(text, max_w, scale, packed, sizeof packed, max_lines);
    if (n <= 0)
        return 0;
    p = packed;
    for (i = 0; i < n; ++i)
    {
        const char* nl = strchr(p, '\n');
        size_t len = nl ? (size_t)(nl - p) : strlen(p);
        if (len >= sizeof lines[0])
            len = sizeof lines[0] - 1;
        memcpy(lines[i], p, len);
        lines[i][len] = 0;
        top_ui_text_draw(lines[i], x, y + (float)(i * top_ui_text_line_height(scale)),
                         scale, color);
        if (!nl)
            break;
        p = nl + 1;
    }
    return i + 1;
}
