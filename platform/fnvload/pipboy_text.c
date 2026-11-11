/* Procedural 3x5 pixel font for the Pip-Boy. */

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "pipboy_text.h"
#include "pipboy_draw.h"
#include "pipboy_font_data.h"

static char glyph_char(char c)
{
    if (c >= 'a' && c <= 'z')
        c = (char)(c - 'a' + 'A');
    if (c < PIPBOY_FONT_FIRST || c > PIPBOY_FONT_LAST)
        c = '?';
    return c;
}

static const char* glyph_rows(char c)
{
    int index = (int)glyph_char(c) - PIPBOY_FONT_FIRST;
    return pipboy_font_3x5 + index * PIPBOY_FONT_GLYPH_CHARS;
}

static int draw_glyph(char c, float x, float y, int scale, u32 color)
{
    const char* rows = glyph_rows(c);
    int row, col, drawn = 0;
    if (c == ' ')
        return 0;
    for (row = 0; row < PIPBOY_FONT_GLYPH_H; ++row)
    {
        const char* line = rows + row * PIPBOY_FONT_GLYPH_W;
        col = 0;
        while (col < PIPBOY_FONT_GLYPH_W)
        {
            int start;
            if (line[col] != '#')
            {
                ++col;
                continue;
            }
            start = col;
            while (col < PIPBOY_FONT_GLYPH_W && line[col] == '#')
                ++col;
            pipboy_draw_rect(x + (float)(start * scale),
                             y + (float)(row * scale),
                             (float)((col - start) * scale),
                             (float)scale, color);
            ++drawn;
        }
    }
    return drawn;
}

int pipboy_text_width(const char* text, int scale)
{
    int n;
    if (!text || scale <= 0)
        return 0;
    n = (int)strlen(text);
    return n * PIPBOY_TEXT_ADVANCE * scale;
}

int pipboy_text_line_height(int scale)
{
    if (scale <= 0)
        scale = 1;
    return (PIPBOY_FONT_GLYPH_H + 1) * scale;
}

int pipboy_text_draw(const char* text, float x, float y, int scale, u32 color)
{
    int i, glyphs = 0;
    float cx = x;
    if (!text || scale <= 0)
        return 0;
    for (i = 0; text[i]; ++i)
    {
        glyphs += draw_glyph(text[i], cx, y, scale, color);
        cx += (float)(PIPBOY_TEXT_ADVANCE * scale);
    }
    pipboy_draw_note_glyphs(glyphs);
    return (int)(cx - x);
}

int pipboy_text_draw_right(const char* text, float x_right, float y, int scale,
                           u32 color)
{
    int w = pipboy_text_width(text, scale);
    if (w > 0)
        w -= scale; /* drop the trailing inter-glyph gap */
    return pipboy_text_draw(text, x_right - (float)w, y, scale, color);
}

int pipboy_text_draw_center(const char* text, float cx, float y, int scale,
                            u32 color)
{
    int w = pipboy_text_width(text, scale);
    if (w > 0)
        w -= scale;
    return pipboy_text_draw(text, cx - (float)w * 0.5f, y, scale, color);
}

int pipboy_text_draw_clip(const char* text, float x, float y, int scale,
                          u32 color, float max_w)
{
    int i, glyphs = 0, fit, draw_n;
    float cx = x;
    bool truncated;
    if (!text || scale <= 0 || max_w <= 0.0f)
        return 0;
    fit = (int)(max_w / (float)(PIPBOY_TEXT_ADVANCE * scale));
    if (fit <= 0)
        return 0;
    truncated = text[fit] != 0;
    draw_n = truncated && fit >= 3 ? fit - 2 : fit;
    for (i = 0; text[i] && i < draw_n; ++i)
    {
        glyphs += draw_glyph(text[i], cx, y, scale, color);
        cx += (float)(PIPBOY_TEXT_ADVANCE * scale);
    }
    /* Indicate truncation with two dots when there is room. */
    if (truncated && fit >= 3)
    {
        glyphs += draw_glyph('.', cx, y, scale, color);
        glyphs += draw_glyph('.', cx + (float)(PIPBOY_TEXT_ADVANCE * scale),
                             y, scale, color);
        cx += (float)(PIPBOY_TEXT_ADVANCE * scale) * 2.0f;
    }
    pipboy_draw_note_glyphs(glyphs);
    return (int)(cx - x);
}

int pipboy_text_drawf(float x, float y, int scale, u32 color,
                      const char* fmt, ...)
{
    char buf[128];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    return pipboy_text_draw(buf, x, y, scale, color);
}

int pipboy_text_draw_wrapped(const char* text, float x, float y, float max_w,
                             int max_lines, int scale, u32 color)
{
    char line[96];
    int line_len = 0, lines = 0;
    int i = 0;
    if (!text || scale <= 0 || max_lines <= 0)
        return 0;
    while (text[i] && lines < max_lines)
    {
        int word_start, word_len;
        while (text[i] == ' ')
            ++i;
        if (!text[i])
            break;
        word_start = i;
        while (text[i] && text[i] != ' ')
            ++i;
        word_len = i - word_start;
        if (line_len > 0 &&
            (line_len + 1 + word_len) * PIPBOY_TEXT_ADVANCE * scale > (int)max_w)
        {
            line[line_len] = 0;
            pipboy_text_draw(line, x, y + (float)(lines * pipboy_text_line_height(scale)),
                             scale, color);
            ++lines;
            line_len = 0;
        }
        if (line_len > 0)
            line[line_len++] = ' ';
        if (word_len > (int)sizeof(line) - 2 - line_len)
            word_len = (int)sizeof(line) - 2 - line_len;
        if (word_len > 0)
        {
            memcpy(line + line_len, text + word_start, (size_t)word_len);
            line_len += word_len;
        }
    }
    if (line_len > 0 && lines < max_lines)
    {
        line[line_len] = 0;
        pipboy_text_draw(line, x, y + (float)(lines * pipboy_text_line_height(scale)),
                         scale, color);
        ++lines;
    }
    return lines;
}
