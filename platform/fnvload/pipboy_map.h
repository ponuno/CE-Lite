/* MAP tab: world-to-screen conversion, pan/zoom and marker picking.
 *
 * The coordinate math is platform-neutral and unit tested; only the draw
 * function needs the software draw layer.  Pinch gestures are deliberately
 * not used. */
#ifndef PIPBOY_MAP_H_INCLUDED
#define PIPBOY_MAP_H_INCLUDED

#include "pipboy.h"
#include "pipboy_input.h"

#ifdef __cplusplus
extern "C" {
#endif

#define PIPBOY_MAP_X 6
#define PIPBOY_MAP_Y 42
#define PIPBOY_MAP_PANEL_W 308
#define PIPBOY_MAP_PANEL_H 152
#define PIPBOY_MAP_CELL 4096.0f
#define PIPBOY_MAP_MIN_SCALE 0.01f
#define PIPBOY_MAP_MAX_SCALE 0.50f

typedef struct PipBoyMapView
{
    float center_x, center_y;
    float scale;        /* pixels per world unit */
    bool follow;        /* recenter on the player each frame */
} PipBoyMapView;

void pipboy_map_reset(PipBoyMapView* v);
void pipboy_map_center_on(PipBoyMapView* v, float x, float y);
void pipboy_map_pan(PipBoyMapView* v, float dx_pixels, float dy_pixels);
void pipboy_map_zoom(PipBoyMapView* v, int dir);
void pipboy_map_world_to_screen(const PipBoyMapView* v, float wx, float wy,
                                float* sx, float* sy);
void pipboy_map_screen_to_world(const PipBoyMapView* v, float sx, float sy,
                                float* wx, float* wy);
int pipboy_map_pick(const PipBoyMapView* v, const PipBoySnapshot* snap,
                    int sx, int sy);
/* Index of the marker selected by the last touch, or -1. */
int pipboy_map_selected(void);

PipBoyRect pipboy_map_zoom_in_rect(void);
PipBoyRect pipboy_map_zoom_out_rect(void);
PipBoyRect pipboy_map_center_rect(void);

void pipboy_map_update(PipBoyMapView* v, const PipBoyInput* in,
                       const PipBoySnapshot* snap);
/* Follow the player when the user has not panned away. */
void pipboy_map_frame(PipBoyMapView* v, const PipBoySnapshot* snap);

#ifndef PIPBOY_HOST
void pipboy_map_draw(const PipBoyMapView* v, const PipBoySnapshot* snap);
#endif

#ifdef __cplusplus
}
#endif

#endif
