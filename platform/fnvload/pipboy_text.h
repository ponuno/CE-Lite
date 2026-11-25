/* Pip-Boy text.
 *
 * Uses the original Fixedsys bitmap face converted from the game
 * (ui_font_data.c) and blitted as an alpha mask into the software
 * framebuffer.  Text is uppercased; characters outside 32..126 become '?'. */
#ifndef PIPBOY_TEXT_H
#define PIPBOY_TEXT_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PIPBOY_TEXT_SCALE 1
#define PIPBOY_TEXT_ADVANCE 7

int pipboy_text_width(const char* text, int scale);
int pipboy_text_line_height(int scale);
int pipboy_text_draw(const char* text, float x, float y, int scale, u32 color);
int pipboy_text_draw_right(const char* text, float x_right, float y, int scale,
                           u32 color);
int pipboy_text_draw_center(const char* text, float cx, float y, int scale,
                            u32 color);
int pipboy_text_draw_clip(const char* text, float x, float y, int scale,
                          u32 color, float max_w);
int pipboy_text_drawf(float x, float y, int scale, u32 color,
                      const char* fmt, ...);
/* Word-wrap into at most max_lines lines of max_w pixels.  Returns the number
 * of lines drawn.  It stops at max_lines; for a document that must stay
 * readable, use pipboy_text_wrap() instead, which reports every line. */
int pipboy_text_draw_wrapped(const char* text, float x, float y, float max_w,
                             int max_lines, int scale, u32 color);

/* One wrapped line as a span of the original string.  The original bytes are
 * never copied, so a caller can page a long line without losing its tail. */
typedef struct PipboyTextLine
{
    int start;
    int length;
} PipboyTextLine;

/* Wrap `text` to `max_w` pixels and store up to `capacity` line spans in
 * `out`.  Returns the total number of lines, which may be larger than
 * `capacity`; the caller then knows the text did not fit and can say so
 * instead of drawing a silently clipped page.  Explicit '\n' is a hard break.
 * A word wider than `max_w` is split between glyphs, never dropped. */
int pipboy_text_wrap(const char* text, float max_w, int scale,
                     PipboyTextLine* out, int capacity);
/* Draw one span produced by pipboy_text_wrap(). */
int pipboy_text_draw_span(const char* text, int start, int length, float x,
                          float y, int scale, u32 color);

#ifdef __cplusplus
}
#endif

#endif
