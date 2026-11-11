/* Bitmap text for the top-screen HUD. */

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "top_ui_text.h"
#include "top_ui_draw.h"
#include "top_ui_types.h"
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
            top_ui_draw_rect(x + (float)(start * scale),
                             y + (float)(row * scale),
                             (float)((col - start) * scale),
                             (float)scale, color);
            ++drawn;
        }
    }
    return drawn;
}

int top_ui_text_width(const char* text, int scale)
{
    int n;
    if (!text || scale <= 0)
        return 0;
    n = (int)strlen(text);
    return n * TOP_UI_TEXT_ADVANCE * scale;
}

int top_ui_text_line_height(int scale)
{
    if (scale <= 0)
        scale = 1;
    return (PIPBOY_FONT_GLYPH_H + 1) * scale;
}

int top_ui_text_draw(const char* text, float x, float y, int scale, u32 color)
{
    int i, glyphs = 0;
    float cx = x;
    if (!text || scale <= 0)
        return 0;
    for (i = 0; text[i]; ++i)
    {
        glyphs += draw_glyph(text[i], cx, y, scale, color);
        cx += (float)(TOP_UI_TEXT_ADVANCE * scale);
    }
    top_ui_draw_note_text(glyphs);
    return (int)(cx - x);
}

int top_ui_text_draw_right(const char* text, float x_right, float y, int scale,
                           u32 color)
{
    int w = top_ui_text_width(text, scale);
    if (w > 0)
        w -= scale;
    return top_ui_text_draw(text, x_right - (float)w, y, scale, color);
}

int top_ui_text_draw_center(const char* text, float cx, float y, int scale,
                            u32 color)
{
    int w = top_ui_text_width(text, scale);
    if (w > 0)
        w -= scale;
    return top_ui_text_draw(text, cx - (float)w * 0.5f, y, scale, color);
}

int top_ui_text_draw_clip(const char* text, float x, float y, int scale,
                          u32 color, float max_w)
{
    int i, glyphs = 0, fit, draw_n;
    float cx = x;
    bool truncated;
    if (!text || scale <= 0 || max_w <= 0.0f)
        return 0;
    fit = (int)(max_w / (float)(TOP_UI_TEXT_ADVANCE * scale));
    if (fit <= 0)
        return 0;
    truncated = text[fit] != 0;
    draw_n = truncated && fit >= 3 ? fit - 2 : fit;
    for (i = 0; text[i] && i < draw_n; ++i)
    {
        glyphs += draw_glyph(text[i], cx, y, scale, color);
        cx += (float)(TOP_UI_TEXT_ADVANCE * scale);
    }
    if (truncated && fit >= 3)
    {
        glyphs += draw_glyph('.', cx, y, scale, color);
        glyphs += draw_glyph('.', cx + (float)(TOP_UI_TEXT_ADVANCE * scale),
                             y, scale, color);
        cx += (float)(TOP_UI_TEXT_ADVANCE * scale) * 2.0f;
    }
    top_ui_draw_note_text(glyphs);
    return (int)(cx - x);
}

int top_ui_text_drawf(float x, float y, int scale, u32 color,
                      const char* fmt, ...)
{
    char buf[128];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(buf, sizeof buf, fmt, ap);
    va_end(ap);
    return top_ui_text_draw(buf, x, y, scale, color);
}

int top_ui_text_wrap(const char* text, float max_w, int scale, char* out,
                     size_t out_size, int max_lines)
{
    int chars_per_line;
    int line = 0;
    size_t used = 0;
    int i = 0;
    if (!text || !out || out_size == 0 || max_lines <= 0 || scale <= 0)
        return 0;
    out[0] = 0;
    chars_per_line = (int)(max_w / (float)(TOP_UI_TEXT_ADVANCE * scale));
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
        /* A word longer than the line is hard-broken. */
        if (text[i] && text[i] != ' ' && line_len >= chars_per_line)
        {
            ++line;
            continue;
        }
        /* Pull in as many following words as fit. */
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
    char lines[TOP_UI_DIALOGUE_LINES * 2][128];
    char packed[512];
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
