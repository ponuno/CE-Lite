/* Bitmap text for the top-screen HUD.
 *
 * Draws the original Monofonto Large glyphs from the generated alpha atlas
 * as textured quads.  Scale 1 is the runtime size (about 12 px caps), scale 2
 * doubles it for headings. */
#ifndef TOP_UI_TEXT_H
#define TOP_UI_TEXT_H

#include <stddef.h>

#include "pipboy_types.h"

#ifdef __cplusplus
extern "C" {
#endif

#define TOP_UI_TEXT_SCALE 1
#define TOP_UI_TEXT_ADVANCE 7

int top_ui_text_width(const char* text, int scale);
int top_ui_text_line_height(int scale);
int top_ui_text_draw(const char* text, float x, float y, int scale, u32 color);
int top_ui_text_draw_right(const char* text, float x_right, float y, int scale,
                           u32 color);
int top_ui_text_draw_center(const char* text, float cx, float y, int scale,
                            u32 color);
int top_ui_text_draw_clip(const char* text, float x, float y, int scale,
                          u32 color, float max_w);
int top_ui_text_drawf(float x, float y, int scale, u32 color,
                      const char* fmt, ...);
int top_ui_text_draw_wrapped(const char* text, float x, float y, float max_w,
                             int max_lines, int scale, u32 color);

/* Word-wrap into at most max_lines lines of max_w pixels.  Lines are written
 * to out separated by '\n' and the string is NUL-terminated.  Returns the
 * number of lines.  Long words are hard-broken. */
int top_ui_text_wrap(const char* text, float max_w, int scale, char* out,
                     size_t out_size, int max_lines);

#ifdef __cplusplus
}
#endif

#endif
