/* Top-left frame-rate readout.
 *
 * A single small number in the corner of the top screen.  The value is an
 * exponential moving average of the real frame delta, so it settles instead of
 * flickering between adjacent integers.  The module owns nothing but the
 * smoothed value; the caller decides when to sample and when to draw. */
#ifndef TOP_UI_FPS_H
#define TOP_UI_FPS_H

#include "pipboy_types.h"
#include "top_ui_theme.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Corner position and the width the readout reserves, so the crouch
 * indicator can step aside instead of drawing underneath it. */
#define TOP_UI_FPS_X 6.0f
#define TOP_UI_FPS_Y 4.0f
#define TOP_UI_FPS_W 26.0f

void top_ui_fps_reset(void);
/* Feed the real frame delta in seconds.  Non-positive values are ignored so a
 * paused frame does not drag the average towards zero. */
void top_ui_fps_sample(float dt);
float top_ui_fps(void);
/* Rounded value that is actually drawn; 0 until the first sample. */
int top_ui_fps_value(void);
void top_ui_fps_draw(const TopUiTheme* theme);

#ifdef __cplusplus
}
#endif

#endif
