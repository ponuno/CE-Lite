/* Procedural 3x5 pixel font for the Pip-Boy.
 *
 * Glyphs are stored as ASCII art (see pipboy_font_data.h) and rendered as
 * merged horizontal runs of solid rectangles.  This avoids a texture atlas,
 * VRAM use and UV-orientation bugs, and the software renderer fills each run
 * as one contiguous span.  Text is uppercased; characters outside 32..95
 * become '?'. */
#ifndef PIPBOY_TEXT_H
#define PIPBOY_TEXT_H

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PIPBOY_TEXT_SCALE 2
#define PIPBOY_TEXT_ADVANCE 4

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
 * of lines drawn. */
int pipboy_text_draw_wrapped(const char* text, float x, float y, float max_w,
                             int max_lines, int scale, u32 color);

#ifdef __cplusplus
}
#endif

#endif
