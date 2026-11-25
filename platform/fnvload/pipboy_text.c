/* Pip-Boy text using the original Fixedsys bitmap face.
 *
 * The alpha atlas is pre-scaled for the 320x240 lower screen, so scale 1 is
 * the normal UI size (~10 px caps) and scale 2 is used for titles. */

#include <stdarg.h>
#include <stdio.h>
#include <string.h>

#include "pipboy_text.h"
#include "pipboy_draw.h"
#include "ui_assets.h"

static void draw_glyph(const UiFont* font, const UiGlyph* g, float x, float y,
                       int scale, u32 color)
{
    if (!g || !g->w || !g->h)
        return;
    pipboy_draw_alpha(font->pixels + (size_t)g->y * font->width + g->x,
                      g->w, g->h, (int)font->width,
                      x, y + (float)(font->baseline + g->bearing) * scale,
                      (float)g->w * scale, (float)g->h * scale, color, 255);
}

int pipboy_text_width(const char* text, int scale)
{
    int w;
    if (!text || scale <= 0)
        return 0;
    w = ui_font_text_width(&ui_font_fixedsys, text);
    return w * scale;
}

int pipboy_text_line_height(int scale)
{
    if (scale <= 0)
        scale = 1;
    return (int)ui_font_fixedsys.line_height * scale;
}

int pipboy_text_draw(const char* text, float x, float y, int scale, u32 color)
{
    const UiFont* font = &ui_font_fixedsys;
    int glyphs = 0;
    float cx = x;
    if (!text || scale <= 0)
        return 0;
    while (*text)
    {
        const UiGlyph* g = ui_font_glyph(font, *text);
        if (g && g->w)
        {
            draw_glyph(font, g, cx, y, scale, color);
            ++glyphs;
        }
        cx += (float)(g ? g->advance : 0) * scale;
        ++text;
    }
    pipboy_draw_note_glyphs(glyphs);
    return (int)(cx - x);
}

int pipboy_text_draw_right(const char* text, float x_right, float y, int scale,
                           u32 color)
{
    int w = pipboy_text_width(text, scale);
    if (w > 0)
        w -= scale;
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
    const UiFont* font = &ui_font_fixedsys;
    int glyphs = 0;
    float cx = x;
    bool truncated = false;
    if (!text || scale <= 0 || max_w <= 0.0f)
        return 0;
    while (*text)
    {
        const UiGlyph* g = ui_font_glyph(font, *text);
        int adv = g ? g->advance * scale : 0;
        if (cx - x + (float)adv > max_w)
        {
            truncated = true;
            break;
        }
        if (g && g->w)
        {
            draw_glyph(font, g, cx, y, scale, color);
            ++glyphs;
        }
        cx += (float)adv;
        ++text;
    }
    if (truncated)
    {
        const UiGlyph* dot = ui_font_glyph(font, '.');
        int k;
        for (k = 0; k < 2 && dot && dot->w; ++k)
        {
            if (cx - x + (float)(dot->advance * scale) > max_w + 4.0f)
                break;
            draw_glyph(font, dot, cx, y, scale, color);
            cx += (float)dot->advance * scale;
            ++glyphs;
        }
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

static void wrap_store(PipboyTextLine* out, int capacity, int* lines,
                       int start, int length)
{
    if (*lines < capacity && out)
    {
        out[*lines].start = start;
        out[*lines].length = length;
    }
    ++*lines;
}

int pipboy_text_wrap(const char* text, float max_w, int scale,
                     PipboyTextLine* out, int capacity)
{
    int lines = 0;
    int pos = 0;
    int limit;
    int len;
    if (!text || scale <= 0 || max_w <= 0.0f)
        return 0;
    limit = (int)max_w;
    len = (int)strlen(text);
    while (pos < len)
    {
        int para_end = pos;
        while (para_end < len && text[para_end] != '\n')
            ++para_end;
        if (para_end == pos)
        {
            /* Empty paragraph between two hard breaks. */
            wrap_store(out, capacity, &lines, pos, 0);
        }
        else
        {
            int p = pos;
            while (p < para_end)
            {
                int line_start = p;
                int j, w = 0, last_space = -1;
                while (line_start < para_end && text[line_start] == ' ')
                    ++line_start;
                if (line_start >= para_end)
                    break;
                j = line_start;
                while (j < para_end)
                {
                    int adv = ui_font_advance(&ui_font_fixedsys, text[j]) * scale;
                    if (w + adv > limit && j > line_start)
                        break;
                    if (text[j] == ' ')
                        last_space = j;
                    w += adv;
                    ++j;
                    if (w >= limit)
                        break;
                }
                /* Prefer the last word boundary; a single word longer than the
                 * field is split between glyphs instead of being dropped. */
                if (j < para_end && text[j] != ' ' && last_space >= line_start)
                    j = last_space;
                if (j == line_start)
                    j = line_start + 1;
                {
                    int line_end = j;
                    while (line_end > line_start && text[line_end - 1] == ' ')
                        --line_end;
                    wrap_store(out, capacity, &lines, line_start,
                               line_end - line_start);
                }
                p = j;
                while (p < para_end && text[p] == ' ')
                    ++p;
            }
        }
        if (para_end >= len)
            break;
        pos = para_end + 1;
    }
    return lines;
}

int pipboy_text_draw_span(const char* text, int start, int length, float x,
                          float y, int scale, u32 color)
{
    const UiFont* font = &ui_font_fixedsys;
    int glyphs = 0;
    float cx = x;
    if (!text || start < 0 || length <= 0 || scale <= 0)
        return 0;
    for (int i = 0; i < length; ++i)
    {
        unsigned char ch = (unsigned char)text[start + i];
        if (!ch)
            break;
        const UiGlyph* g = ui_font_glyph(font, ch);
        if (g && g->w)
        {
            draw_glyph(font, g, cx, y, scale, color);
            ++glyphs;
        }
        cx += (float)(g ? g->advance : 0) * scale;
    }
    pipboy_draw_note_glyphs(glyphs);
    return (int)(cx - x);
}

int pipboy_text_draw_wrapped(const char* text, float x, float y, float max_w,
                             int max_lines, int scale, u32 color)
{
    char line[160];
    int line_len = 0, lines = 0;
    int i = 0;
    if (!text || scale <= 0 || max_lines <= 0)
        return 0;
    while (text[i] && lines < max_lines)
    {
        int word_start, word_len;
        int word_w;
        while (text[i] == ' ')
            ++i;
        if (!text[i])
            break;
        word_start = i;
        while (text[i] && text[i] != ' ')
            ++i;
        word_len = i - word_start;
        word_w = 0;
        for (int k = 0; k < word_len; ++k)
            word_w += ui_font_advance(&ui_font_fixedsys, text[word_start + k]) * scale;
        line[line_len] = 0;
        if (line_len > 0 &&
            (pipboy_text_width(line, scale) + 6 + word_w) > (int)max_w)
        {
            pipboy_text_draw(line, x,
                             y + (float)(lines * pipboy_text_line_height(scale)),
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
        pipboy_text_draw(line, x,
                         y + (float)(lines * pipboy_text_line_height(scale)),
                         scale, color);
        ++lines;
    }
    return lines;
}
