#ifndef FNVLOAD_STREAM_H
#define FNVLOAD_STREAM_H

#include <3ds.h>
#include <citro3d.h>
#include <stdbool.h>

#include "render_f3m.h"

#ifdef __cplusplus
extern "C" {
#endif

/* Streaming ring for F3M2 scenes: keeps a (2r+1)^2 ring of cell_<gx>_<gy>
 * entries around the camera and one 'lod' entry resident. */
void stream_init(void);
void stream_free(void);
void stream_update(const float eye[3]);
int stream_resident_count(void);
F3mCell* stream_resident(int index);
/* True when the cell with this grid coordinate is currently resident. */
bool stream_cell_resident(int gx, int gy);
void stream_draw(C3D_RenderTarget* target, const float eye[3],
                 float yaw_deg, float pitch_deg);

#ifdef __cplusplus
}
#endif

#endif
