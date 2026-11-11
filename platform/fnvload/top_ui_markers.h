/* Optional world-space markers on the top screen.
 *
 * Markers are projected with the active camera (yaw/pitch, 55 degree vertical
 * FOV, 400x240 aspect).  Off-screen markers are clamped to an edge arrow;
 * markers behind the camera are hidden.  The list is bounded and copied. */
#ifndef TOP_UI_MARKERS_H
#define TOP_UI_MARKERS_H

#include "top_ui_types.h"
#include "top_ui_theme.h"

#ifdef __cplusplus
extern "C" {
#endif

#define TOP_UI_MARKER_MAX_DISTANCE 6000.0f

typedef struct TopMarkerProjection
{
    float x;
    float y;
    float distance;
    bool visible;     /* in front of the camera and within the distance limit */
    bool on_screen;
} TopMarkerProjection;

void top_markers_reset(void);
bool top_markers_add(const WorldMarker* marker);
void top_markers_clear(void);
int top_markers_count(void);
const WorldMarker* top_markers_at(int index);

bool top_markers_project(const WorldMarker* marker, const float eye[3],
                         float yaw, float pitch, float max_distance,
                         TopMarkerProjection* out);
void top_markers_clamp(float x, float y, float* out_x, float* out_y);
/* Draw the current marker list.  Returns the number skipped as behind/too far. */
int top_markers_draw(const TopUiTheme* theme, const float eye[3], float yaw,
                     float pitch);

#ifdef __cplusplus
}
#endif

#endif
